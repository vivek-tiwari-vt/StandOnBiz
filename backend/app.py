import asyncio
import contextlib
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import anthropic
import httpx
import tavily.errors
from anthropic import Anthropic
from dotenv import find_dotenv, load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from tavily import TavilyClient

load_dotenv(find_dotenv(usecwd=True))
if not os.getenv("TAVILY_API_KEY"):
    raise RuntimeError("Missing env var: TAVILY_API_KEY. Put it in .env.")

MODEL = "claude-sonnet-5-5"
DISCLAIMER = "Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement."
STAGES = ["scanning_competitors", "mining_reviews", "finding_platforms"]

app = FastAPI()
tav = TavilyClient()
_claude: Anthropic | None = None
SESSIONS: dict[str, dict] = {}


def sb_key() -> str | None:
    return os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY")


def supa() -> bool:  # Supabase on Vercel (many instances, no background work) or when forced; local dev and tests keep the in-memory dict
    on = os.getenv("VERCEL") == "1" or os.getenv("SESSION_STORE") == "supabase"
    return bool(on and os.getenv("SUPABASE_URL") and sb_key())


async def _sb(method: str, params: dict | None = None, body: dict | None = None, prefer: str | None = None):
    key = sb_key()
    headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json", **({"Prefer": prefer} if prefer else {})}
    r = await asyncio.to_thread(httpx.request, method, os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/sessions", params=params,
                                content=None if body is None else json.dumps(body), headers=headers, timeout=15)  # dumps here, on the loop thread, so a concurrent worker write can't tear it
    r.raise_for_status()
    return r.json() if r.content else None


def stored(s: dict, **over) -> dict:
    return {"data": {**{k: v for k, v in s.items() if k != "task"}, **over}, "updated_at": datetime.now(timezone.utc).isoformat()}


async def persist(s: dict) -> None:
    if supa():
        await _sb("POST", body={"id": s["sessionId"], **stored(s)}, prefer="resolution=merge-duplicates")


async def claim(s: dict, from_stage: str, to_stage: str) -> bool:  # only the request whose PATCH matches the old stage proceeds
    rows = await _sb("PATCH", {"id": f"eq.{s['sessionId']}", "data->>workerStage": f"eq.{from_stage}"},
                     stored(s, workerStage=to_stage), prefer="return=representation")
    if rows:
        s["workerStage"] = to_stage
    return bool(rows)


async def run_saving(s: dict, coro) -> None:  # saves s every 0.5s while coro runs so polls on other instances see progress
    if not supa():
        return await coro
    task = asyncio.ensure_future(coro)
    try:
        while not (await asyncio.wait({task}, timeout=0.5))[0]:
            with contextlib.suppress(httpx.HTTPError):  # a missed interim save is fine; the final one below is not
                await persist(s)
    finally:
        await persist(s)
    return task.result()


def cited_https(url: str | None) -> bool:
    if not url:
        return False
    cleaned = str(url).strip()
    if not cleaned.startswith("https://"):
        return False
    lowered = cleaned.lower()
    return "google.com/search" not in lowered and "google.com/maps/search" not in lowered


def claude_client() -> Anthropic:
    global _claude
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise RuntimeError("Missing ANTHROPIC_API_KEY. Put it in .env before building the lane.")
    if _claude is None:
        _claude = Anthropic()
    return _claude


def explain(exc: Exception) -> str:
    if isinstance(exc, anthropic.AuthenticationError):
        return "Claude rejected ANTHROPIC_API_KEY."
    if isinstance(exc, anthropic.NotFoundError):
        return "Claude does not know that model ID."
    if isinstance(exc, anthropic.APIStatusError) and "credit balance" in str(exc).lower():
        return "This Claude API account has no credits."
    if isinstance(exc, (tavily.errors.InvalidAPIKeyError, tavily.errors.MissingAPIKeyError)):
        return "Tavily rejected TAVILY_API_KEY."
    if isinstance(exc, tavily.errors.UsageLimitExceededError):
        return "This Tavily key is out of credits."
    return f"{type(exc).__name__}: {exc}"


class Location(BaseModel):
    area: str
    zip: str | None = None

    @field_validator("area")
    @classmethod
    def clean_area(cls, value: str) -> str:
        cleaned = value.strip()
        if not 2 <= len(cleaned) <= 80:
            raise ValueError("Location must be 2 to 80 characters")
        return cleaned

    @field_validator("zip")
    @classmethod
    def clean_zip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not re.fullmatch(r"\d{5}", cleaned):
            raise ValueError("ZIP must be 5 digits")
        return cleaned


class IntakeV2(BaseModel):
    businessName: str
    websiteUrl: str | None = None
    location: Location
    radiusMiles: int = Field(ge=1, le=3)
    trade: str
    services: list[str]
    specialty: str

    @field_validator("businessName")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not 1 <= len(cleaned) <= 80:
            raise ValueError("Business name must be 1 to 80 characters")
        return cleaned

    @field_validator("websiteUrl")
    @classmethod
    def clean_website(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > 200 or not cleaned.startswith(("http://", "https://")):
            raise ValueError("Website must start with http:// or https://")
        return cleaned

    @field_validator("trade")
    @classmethod
    def clean_trade(cls, value: str) -> str:
        cleaned = value.strip()
        if not 2 <= len(cleaned) <= 60:
            raise ValueError("Main business must be 2 to 60 characters")
        return cleaned

    @field_validator("specialty")
    @classmethod
    def clean_specialty(cls, value: str) -> str:
        cleaned = value.strip()
        if not 2 <= len(cleaned) <= 120:
            raise ValueError("Specialty must be 2 to 120 characters")
        return cleaned

    @field_validator("services")
    @classmethod
    def clean_services(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            text = " ".join(str(item).split())
            if not text:
                continue
            if not 2 <= len(text) <= 60:
                raise ValueError("Each service must be 2 to 60 characters")
            key = text.lower()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(text)
        if not 1 <= len(cleaned) <= 12:
            raise ValueError("Add 1 to 12 services")
        return cleaned


class Complete(BaseModel):
    answers: dict[str, str]


PRESETS = [
    {
        "id": "boat",
        "label": "Chicago boat generalist → hull holes & gelcoat",
        "intake": {
            "businessName": "Lakefront Captain & Fiberglass",
            "websiteUrl": None,
            "location": {"area": "Burnham Harbor, South Loop, Chicago", "zip": "60605"},
            "radiusMiles": 3,
            "trade": "Boat repair and marine services",
            "services": ["Captaining", "Charters", "Fiberglass repair", "Gelcoat repair", "Detailing"],
            "specialty": "Fixing hull holes and gelcoat damage",
        },
    },
    {
        "id": "dental",
        "label": "Lincoln Park dentist → TMJ / jaw pain",
        "intake": {
            "businessName": "Lincoln Park Family Dental",
            "websiteUrl": None,
            "location": {"area": "Lincoln Park, Chicago", "zip": "60614"},
            "radiusMiles": 2,
            "trade": "General dentistry",
            "services": ["Cleanings", "Fillings", "Whitening", "Crowns", "TMJ treatment"],
            "specialty": "TMJ and jaw pain relief",
        },
    },
]


def specialty_match(service: str, specialty: str) -> bool:
    left, right = service.lower(), specialty.lower()
    if left in right or right in left:
        return True
    tokens = [token for token in re.findall(r"[a-z0-9]+", right) if len(token) >= 3 and token != "and"]
    if any(token in left for token in tokens):
        return True
    if re.search(r"hull|gelcoat|hole", right) and re.search(r"fiberglass|hull|gelcoat|hole", left):
        return True
    if re.search(r"tmj|jaw", right) and re.search(r"tmj|jaw|tmd", left):
        return True
    return False


def make_questions(intake: IntakeV2) -> list[dict]:
    kind = lane(f"{intake.trade} {intake.specialty}")
    drop_chips = [service for service in intake.services if not specialty_match(service, intake.specialty)]
    if kind == "boat":
        q2_chips = ["Before/after photos", "Same-day photo triage", "Written scope before work", "Years / licenses / insurance"]
    elif kind == "dental":
        q2_chips = ["Before/after case results", "45-minute root-cause consult", "Upfront flat-rate pricing", "Years / credentials / training"]
    else:
        q2_chips = ["Before/after photos", "Same-day triage", "Upfront flat-rate scope", "Years / licenses / insurance"]
    return [
        {
            "id": "q1",
            "text": "Which of your services will you stop leading with on your homepage and ads?",
            "chips": drop_chips,
        },
        {
            "id": "q2",
            "text": "What proof can you show that nearby shops can't?",
            "chips": q2_chips,
        },
    ]


BOAT = r"boat|marine|hull|marina|yacht|fiberglass"
DENTAL = r"dent|tmj|orthodon|jaw"
SITES = {  # lane -> (review/forum domains, platform domains)
    "boat": (["yelp.com", "reddit.com", "thehulltruth.com", "boatdesign.net"],
             ["boatplanet.com", "marinas.com", "boatus.com", "chicagoharbors.info", "discoverboating.com", "yelp.com"]),
    "dental": (["reddit.com", "yelp.com", "ratemds.com", "realself.com"], ["zocdoc.com", "healthgrades.com", "ada.org", "yelp.com"]),
    "generic": (["yelp.com", "reddit.com"], ["yelp.com", "angi.com", "thumbtack.com", "bbb.org"]),
}
NOT_COMPETITORS = {d for pair in SITES.values() for ds in pair for d in ds} | {"support.google.com"}
EDITORIAL = {"goodoldboat.com", "boatgenesis.com", "betterboat.com"}


def lane(text: str) -> str:
    return "boat" if re.search(BOAT, text.lower()) else "dental" if re.search(DENTAL, text.lower()) else "generic"


def domain(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.").removeprefix("m.")


def is_competitor(r: dict) -> bool:
    d = domain(r["url"])
    blob = f"{r['url']} {r.get('title', '')}".lower()
    blocked = NOT_COMPETITORS | EDITORIAL
    return not any(d == x or d.endswith("." + x) for x in blocked) \
        and not re.search(r"how[- ]to|how much|/blogs?/|/news/|repair tips|\bdiy\b|steps|illustrated|forum", blob)


def chicago_platform(r: dict) -> bool:
    blob = f"{r.get('url', '')} {r.get('title', '')}".lower()
    if "boatplanet.com" in blob and "/il/" not in blob and "chicago" not in blob and "illinois" not in blob:
        return False
    return True


def evidence_by_kind(evidence: list[dict]) -> dict[str, int]:
    counts = {"competitor": 0, "review": 0, "platform": 0}
    for item in evidence:
        kind = item.get("kind")
        if kind in counts:
            counts[kind] += 1
    return counts


def review_domain(url: str, review_sites: list[str]) -> bool:
    host = domain(url)
    return any(host == site or host.endswith("." + site) for site in review_sites)


async def worker(s: dict) -> None:
    b = s["business"]
    specialty, trade = b["specialty"], b["trade"]
    area = b["location"]["area"]
    zip_code = b["location"].get("zip") or ""
    review_sites, platform_sites = SITES[lane(f"{trade} {specialty}")]
    done = 0
    searches_used = 0

    async def search(query: str, max_results: int = 5, **kw) -> list[dict]:
        nonlocal searches_used
        if searches_used >= 6:
            return []
        searches_used += 1
        res = await asyncio.to_thread(tav.search, query=query, search_depth="basic", max_results=max_results, **kw)
        return [r for r in res.get("results", []) if cited_https(r.get("url")) and r.get("content")]

    async def run(kind: str, query: str, **kw) -> list[dict]:
        nonlocal done
        items = await search(query, **kw)
        if kind == "competitor":
            items = [r for r in items if is_competitor(r)]
        if kind == "review":
            items = [r for r in items if review_domain(r["url"], review_sites) and "/search" not in r["url"].lower()]
            if len({domain(r["url"]) for r in items}) < 2:
                extra = await search(f"{specialty} {area} reviews complaints", include_domains=review_sites)
                items += [r for r in extra if review_domain(r["url"], review_sites) and "/search" not in r["url"].lower()]
            if len({domain(r["url"]) for r in items}) < 2:
                forums = [site for site in review_sites if site != "yelp.com"] or review_sites
                extra = await search(f"{area} {trade} review complaint forum", include_domains=forums)
                items += [r for r in extra if review_domain(r["url"], forums) and "/search" not in r["url"].lower()]
        if kind == "platform":
            items = [r for r in items if chicago_platform(r)]
            if lane(f"{trade} {specialty}") == "dental":
                have = {domain(r["url"]) for r in items}
                needed = {"zocdoc.com", "healthgrades.com", "ada.org"}
                if len({d for d in have if any(d == n or d.endswith("." + n) for n in needed)}) < 2:
                    extra = await search(
                        f"{specialty} {area} Chicago",
                        include_domains=["zocdoc.com", "healthgrades.com", "ada.org"],
                    )
                    items += extra
        seen_urls = {item["sourceUrl"] for item in s["liveTicker"]}
        gbp_hits = sum(1 for item in s["liveTicker"] if "support.google.com" in item["sourceUrl"])
        fresh = []
        for r in items:
            if r["url"] in seen_urls:
                continue
            if "support.google.com" in r["url"]:
                if gbp_hits >= 2:
                    continue
                gbp_hits += 1
            seen_urls.add(r["url"])
            fresh.append(r)
            s["liveTicker"].append({
                "label": r.get("title") or r["url"],
                "sourceUrl": r["url"],
                "kind": kind,
                "domain": domain(r["url"]),
            })
        items = fresh
        s["evidenceCount"] = len(s["liveTicker"])
        s["evidenceByKind"] = evidence_by_kind([{"kind": item["kind"]} for item in s["liveTicker"]])
        done += 1
        s["workerStage"] = STAGES[min(done, len(STAGES) - 1)]
        if kind == "competitor" and items:
            nearby = "; ".join((r.get("title") or r["url"])[:60] for r in items[:2])
            s["dynamicQ2Hint"] = f"{specialty} nearby: {nearby}"
        return items

    # shortcut: no geocoding, so distance isn't enforced; upgrade with a geocoder plus a distance filter
    zip_bit = f" {zip_code}" if zip_code else ""
    plan = [
        ("competitor", run("competitor", f"{specialty} {trade} near {area}{zip_bit}", max_results=8)),
        ("review", run("review", f"{specialty} {area}", include_domains=review_sites)),
        ("platform", run("platform", f"{specialty} {trade} {area}", include_domains=platform_sites)),
        ("platform", run("platform", "Google Business Profile choose primary business category", include_domains=["support.google.com"])),
    ]
    try:
        results = await asyncio.gather(*(c for _, c in plan))
        evidence, seen = [], set()
        for (kind, _), items in zip(plan, results):
            for r in items:
                if domain(r["url"]) in seen:
                    continue
                seen.add(domain(r["url"]))
                evidence.append({"id": f"E{len(evidence) + 1}", "kind": kind, "url": r["url"],
                                 "title": r.get("title") or r["url"], "content": r["content"]})
        s["evidence"] = evidence
        s["evidenceCount"] = len(evidence)
        s["evidenceByKind"] = evidence_by_kind(evidence)
        top = [e for e in evidence if e["kind"] == "competitor"][:3]
        if top:
            try:
                ex = await asyncio.wait_for(asyncio.to_thread(tav.extract, urls=[e["url"] for e in top]), 20)
                by_url = {r["url"]: r.get("raw_content", "") for r in ex.get("results", [])}
                for e in top:
                    e["extract"] = by_url.get(e["url"], "")[:800]
            except Exception:
                pass  # extract only enriches the prompt; search snippets are enough to proceed
        s["workerStage"] = "worker_done"
    except Exception as exc:
        s["workerStage"], s["error"] = "error", explain(exc)


@app.get("/api/presets")
async def list_presets() -> list[dict]:
    return PRESETS


@app.post("/api/sessions")
async def create_session(body: IntakeV2):
    sid = uuid.uuid4().hex[:12]
    s = {"sessionId": sid, "business": body.model_dump(), "workerStage": "queued" if supa() else STAGES[0], "evidenceCount": 0,
         "evidenceByKind": {"competitor": 0, "review": 0, "platform": 0},
         "liveTicker": [], "evidence": [], "report": None}
    if supa():
        await persist(s)  # the first GET claims "queued" and runs the worker inside that request
    else:
        SESSIONS[sid] = s
        s["task"] = asyncio.create_task(worker(s))
    return {"sessionId": sid, "workerStage": STAGES[0], "questions": make_questions(body)}


async def get_session(sid: str) -> dict:
    if supa():
        rows = await _sb("GET", {"id": f"eq.{sid}", "select": "data"})
        s = rows[0]["data"] if rows else None
    else:
        s = SESSIONS.get(sid)
    if s is None:
        raise HTTPException(404, "unknown session")
    return s


def session_payload(s: dict) -> dict:
    out = {k: s[k] for k in ("sessionId", "workerStage", "evidenceCount", "evidenceByKind", "liveTicker", "evidence")}
    if out["workerStage"] == "queued":
        out["workerStage"] = STAGES[0]
    for k in ("dynamicQ2Hint", "error"):
        if k in s:
            out[k] = s[k]
    out["report"], out["sectionErrors"] = s["report"], s.get("sectionErrors", {})
    return out


@app.get("/api/sessions/{sid}")
async def read_session(sid: str):
    s = await get_session(sid)
    if s["workerStage"] == "queued" and await claim(s, "queued", STAGES[0]):
        await run_saving(s, worker(s))
    return session_payload(s)


STR = {"type": "string"}


def arr(item: dict, n: int | None = None) -> dict:
    return {"type": "array", "items": item, **({"minItems": n, "maxItems": n} if n else {})}


def obj(**props) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


REPORT_TOOL = {
    "name": "submit_report",
    "description": "Submit the final Pick a Lane report.",
    "input_schema": obj(
        differentiation=obj(
            beforeOffer=STR, recommendedLane=STR, whyThisWins=STR, stopLeadingWith=arr(STR),
            standOutOperationally=obj(competitorGap=STR, yourOperationalEdge=STR, proofToShow=STR)),
        competitors=arr(obj(
            name=STR, area=STR, leadsWith=STR, gapOrReviewSignal=STR,
            tag={"type": "string", "enum": ["Generalist Blur", "Review Friction", "Direct Peer"]},
            evidenceId=STR)),
        platforms=arr(obj(name=STR, whyItMatters=STR, whatToPublish=STR, evidenceId=STR)),
        handout=obj(
            oneLinePositioning=STR, whoItIsFor=STR, searchPhrases=arr(STR, 5), gbpAndHomepageBlurb=STR,
            faqs=arr(obj(q=STR, a=STR), 3),
            jsonLdSchema={"type": "string", "description": "Pretty-printed JSON string of a schema.org LocalBusiness"},
            sevenDayActionList=arr(STR, 7)),
    ),
}

WEDGE = """3-step wedge formula:
1. Match stressed-buyer language: trade vague category nouns for urgent problem searches a panicked customer would type.
2. Exploit generalist blur and review friction: pick the lane where nearby competitors mix unrelated offers on one homepage, or draw complaints (slow callbacks, long waits, surprise bills).
3. Lead with an operational contrast guarantee: turn the competitors' top friction point into the owner's concrete operational standard (e.g. same-day photo triage, written scope before work, upfront flat-rate pricing)."""


def cite(items: list[dict], evidence: list[dict], kinds: set[str]) -> list[dict]:
    by_id, out = {e["id"]: e for e in evidence}, []
    for it in items:
        e = by_id.get(it.pop("evidenceId", None))
        if not e or e["kind"] not in kinds:
            continue
        c = e["content"]
        end = min(len(c), 280)
        if end < len(c):
            cut = max(c.rfind(". ", 0, end), c.rfind(" ", 0, end))
            end = cut + 1 if cut > 80 else end
        out.append({**it, "sourceUrl": e["url"], "sourceTitle": e["title"], "verbatimSnippet": c[:end].strip()})
    return out


CTAS = ["Send Message", "Call Now", "Learn More", "Get Quote"]

WEBSITE_TOOL = {
    "name": "submit_website_blueprint",
    "description": "Submit the best-case homepage blueprint.",
    "input_schema": obj(
        hero=obj(headline=STR, subhead=STR, primaryCta=STR, secondaryCta=STR),
        sections=arr(obj(id=STR, title=STR, purpose=STR, copy=STR)),
        servicePages=arr(obj(slug=STR, title=STR, targetPhrase=STR, outline=arr(STR))),
        trustSignals=arr(STR), removeFromHomepage=arr(STR), navigation=arr(STR)),
}

ADS_TOOL = {
    "name": "submit_ads_and_visibility",
    "description": "Submit the ads blueprint and the Google + AI search visibility plan.",
    "input_schema": obj(
        adsBlueprint=obj(
            googleSearch=obj(
                campaignName=STR, geoTarget=STR,
                keywords=arr(obj(phrase=STR, match={"type": "string", "enum": ["phrase", "exact"]})),
                negativeKeywords=arr(STR), headlines=arr(STR), descriptions=arr(STR), landingPage=STR),
            meta=obj(audience=STR, geoRadiusMiles={"type": "integer"}, primaryText=STR, headline=STR, creativeIdea=STR,
                     cta={"type": "string", "enum": CTAS}),
            testPlan=arr(STR)),
        searchVisibility=obj(
            googleBusinessProfile=obj(primaryCategory=STR, secondaryCategories=arr(STR), description=STR,
                                      services=arr(STR), postIdeas=arr(STR)),
            aiSearchAnswers=arr(obj(question=STR, answer=STR)),
            reviewAsk=STR,
            citationsToEarn=arr(obj(name=STR, why=STR, evidenceId=STR)))),
}

COPY_RULES = ("Copy rules: advice rests on what nearby competitors, public reviews and trade directories show; never write "
              "'based on other clients' experience'. No prices, dollar budgets, ranking promises or invented statistics. "
              "Never mention evidence ids and never write URLs. Copy speaks to the specialty only and never lists the stop-leading-with services as offers.")


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in {"and", "the", "for"}}


def clip(text: str, n: int) -> str:
    text = text.strip()
    if len(text) <= n:
        return text
    cut = text.rfind(" ", 0, n + 1)
    return text[:cut].rstrip(" ,;:-") if cut > 0 else ""


def fit(items: list, n: int, keep: int) -> list[str]:
    return [x.strip() for x in items if isinstance(x, str) and 0 < len(x.strip()) <= n][:keep]


def evidence_block(s: dict) -> str:
    return "\n\n".join(
        f"[{e['id']}] ({e['kind']}) {e['title']} — {e['url']}\n{e['content'][:1200]}"
        + (f"\nPAGE EXTRACT: {e['extract']}" if e.get("extract") else "")
        for e in s["evidence"])


def strict_schema(x):  # strict tools reject minItems/maxItems other than 0/1; counts stay in the prompt and enforce_* trims
    if isinstance(x, dict):
        return {k: strict_schema(v) for k, v in x.items() if not (k in ("minItems", "maxItems") and v not in (0, 1))}
    return [strict_schema(v) for v in x] if isinstance(x, list) else x


def call(tool: dict, prompt: str, label: str) -> dict:
    t0 = time.time()
    r = claude_client().messages.create(model=MODEL, max_tokens=16000, thinking={"type": "between_tools"}, tools=[{**strict_schema(tool), "strict": True}],  # strict: without it Claude sometimes omitted a required field (handout) -> 502
                               messages=[{"role": "user", "content": prompt}])
    print(f"{label}: stop_reason={r.stop_reason} output_tokens={r.usage.output_tokens} seconds={time.time() - t0:.1f}", flush=True)
    if r.stop_reason == "max_tokens":
        raise RuntimeError(f"Claude ran out of output tokens before finishing {label}")
    out = next((b.input for b in r.content if b.type == "tool_use"), None)
    if out is None:
        raise RuntimeError(f"Claude returned no {label}; click Build my lane again")
    return json.loads(re.sub(r" ?\(E\d+(?:, ?E\d+)*\)", "", json.dumps(out)))  # evidence ids are for citing, not for owner-facing prose


def jsonld_ok(text: object) -> bool:
    try:
        return isinstance(json.loads(text), dict)
    except (TypeError, ValueError):
        return False


def area_zip(biz: dict) -> tuple[str, str]:  # works for the v1 intake (chicagoArea) and the v2 one (location)
    loc = biz.get("location") or {}
    return loc.get("area") or biz.get("chicagoArea") or "Chicago", loc.get("zip") or ""


def fallback_jsonld(biz: dict) -> str:
    area, zip_ = area_zip(biz)
    ld = {"@context": "https://schema.org", "@type": "LocalBusiness", "name": biz.get("businessName", ""),
          "description": biz.get("specialty") or biz.get("suspectedSpecialty", ""), "areaServed": area}
    if zip_:
        ld["address"] = {"@type": "PostalAddress", "postalCode": zip_}
    if biz.get("websiteUrl"):
        ld["url"] = biz["websiteUrl"]
    return json.dumps(ld, indent=2)


def lane_report(s: dict, answers: dict) -> dict:
    prompt = (f"You are a Chicago local-business positioning strategist.\n\n{WEDGE}\n\n"
              f"BUSINESS INPUTS:\n{json.dumps(s['business'], indent=1)}\n\nOWNER ANSWERS (q1 = services they will stop leading with, q2 = proof they can show):\n{json.dumps(answers, indent=1)}\n\n"
              f"LIVE WEB EVIDENCE (cite only by evidenceId):\n{evidence_block(s)}\n\n"
              "Respond only by calling the submit_report tool. 3-6 competitors and 3-5 platforms, each citing the evidenceId "
              "of the evidence item that supports it; competitors may cite only (competitor) or (review) evidence, platforms only (platform) evidence; competitors must be real nearby businesses named in the evidence. "
              "stopLeadingWith lists the services from the owner's q1 answer, phrased as short service names. "
              f"Do not invent URLs, prices or statistics. {COPY_RULES} The handout must be ready to paste into a Google Business Profile and homepage.")
    rep = call(REPORT_TOOL, prompt, "call A (lane)")
    if "handout" not in rep:
        raise RuntimeError("Claude returned no complete report; click Build my lane again")
    rep["competitors"] = cite(rep.get("competitors", []), s["evidence"], {"competitor", "review"})
    rep["platforms"] = cite(rep.get("platforms", []), s["evidence"], {"platform"})
    if not jsonld_ok(rep["handout"].get("jsonLdSchema")):
        rep["handout"]["jsonLdSchema"] = fallback_jsonld(s["business"])
    rep["handout"]["disclaimer"] = DISCLAIMER
    return rep


def enforce_website(w: dict, phrases: list[str]) -> dict:
    h = w["hero"]
    for k, n in (("headline", 70), ("subhead", 160), ("primaryCta", 25), ("secondaryCta", 25)):
        h[k] = clip(h.get(k, ""), n)
    w["sections"] = [x for x in w["sections"] if len(x["title"]) <= 60 and len(x["copy"]) <= 600][:6]
    w["servicePages"] = w["servicePages"][:4]
    for p in w["servicePages"]:
        if phrases and p["targetPhrase"] not in phrases:
            p["targetPhrase"] = max(phrases, key=lambda ph: len(words(ph) & words(p["targetPhrase"])))
    return w


def enforce_ads(a: dict, biz: dict, stop: list[str]) -> dict:
    g, m = a["googleSearch"], a["meta"]
    g["headlines"], g["descriptions"] = fit(g["headlines"], 30, 10), fit(g["descriptions"], 90, 4)
    g["keywords"] = [k for k in g["keywords"] if k.get("match") in ("phrase", "exact") and k.get("phrase")]
    have = {x.lower() for x in g["negativeKeywords"]}
    g["negativeKeywords"] += [x.lower() for x in stop if x.lower() not in have]
    radius, (area, zip_) = biz.get("radiusMiles", 3), area_zip(biz)
    g["geoTarget"] = f"{radius}-mile radius around {zip_ or area}"
    m["primaryText"], m["headline"] = clip(m["primaryText"], 125), clip(m["headline"], 40)
    m["cta"] = m["cta"] if m["cta"] in CTAS else "Learn More"
    m["geoRadiusMiles"] = radius
    return a


def enforce_visibility(v: dict, evidence: list[dict], faqs: list[dict]) -> dict:
    v["googleBusinessProfile"]["description"] = clip(v["googleBusinessProfile"]["description"], 750)
    ans = [x for x in v["aiSearchAnswers"] if len(x["answer"]) <= 320][:5]
    ans += [{"question": f["q"], "answer": f["a"]} for f in faqs if len(f["a"]) <= 320][:max(0, 3 - len(ans))]
    v["aiSearchAnswers"] = ans
    v["citationsToEarn"] = cite(v["citationsToEarn"], evidence, {"platform"})
    return v


def _selfcheck() -> None:
    ev = [{"id": "E1", "kind": "competitor", "url": "https://a.com", "title": "A", "content": "Hull repair. " * 40},
          {"id": "E2", "kind": "platform", "url": "https://b.com", "title": "B", "content": "Boat directory listing."}]
    got = cite([{"name": "x", "evidenceId": "E1"}, {"name": "y", "evidenceId": "E9"}, {"name": "z"}], ev, {"competitor", "review"})
    assert [g["name"] for g in got] == ["x"]
    assert got[0]["verbatimSnippet"] in ev[0]["content"] and len(got[0]["verbatimSnippet"]) <= 280
    assert got[0]["sourceUrl"].startswith("https://")
    assert cite([{"name": "p", "evidenceId": "E1"}], ev, {"platform"}) == []
    assert lane("Marine services / boat repair") == "boat" and lane("General dentist") == "dental" and lane("plumber") == "generic"
    v1 = {"businessName": "Lakefront", "chicagoArea": "Burnham Harbor", "suspectedSpecialty": "hull holes"}
    v2 = {"businessName": "Lakefront", "location": {"area": "Burnham Harbor", "zip": "60605"}, "radiusMiles": 2, "specialty": "hull holes"}
    for biz, geo, rad in ((v1, "3-mile radius around Burnham Harbor", 3), (v2, "2-mile radius around 60605", 2)):
        o = enforce_ads({"googleSearch": {"headlines": [], "descriptions": [], "keywords": [], "negativeKeywords": []},
                         "meta": {"primaryText": "", "headline": "", "cta": "Call Now"}}, biz, [])
        assert o["googleSearch"]["geoTarget"] == geo and o["meta"]["geoRadiusMiles"] == rad
        assert json.loads(fallback_jsonld(biz))["areaServed"] == "Burnham Harbor"
    intake = v2
    ads = {"googleSearch": {"headlines": ["x" * 30, "y" * 31] + ["h%d" % i for i in range(12)], "descriptions": ["d" * 90, "e" * 91],
                            "keywords": [{"phrase": "a", "match": "phrase"}, {"phrase": "b", "match": "broad"}],
                            "negativeKeywords": ["jobs", "charter"], "geoTarget": "x"},
           "meta": {"primaryText": "word " * 40, "headline": "h", "cta": "Buy Now", "geoRadiusMiles": 9}}
    out = enforce_ads(ads, intake, ["Charters", "Captaining"])
    g = out["googleSearch"]
    assert "y" * 31 not in g["headlines"] and len(g["headlines"]) == 10 and all(len(h) <= 30 for h in g["headlines"])
    assert g["descriptions"] == ["d" * 90] and [k["phrase"] for k in g["keywords"]] == ["a"]
    assert g["negativeKeywords"] == ["jobs", "charter", "charters", "captaining"] and g["geoTarget"] == "2-mile radius around 60605"
    assert out["meta"]["geoRadiusMiles"] == 2 and out["meta"]["cta"] == "Learn More" and len(out["meta"]["primaryText"]) <= 125

    vis = {"googleBusinessProfile": {"description": "word " * 200}, "aiSearchAnswers": [{"question": "q", "answer": "a" * 321}],
           "citationsToEarn": [{"name": "dir", "why": "w", "evidenceId": "E2"}, {"name": "comp", "why": "w", "evidenceId": "E1"}]}
    v = enforce_visibility(vis, ev, [{"q": "f1", "a": "ans1"}, {"q": "f2", "a": "ans2"}, {"q": "f3", "a": "ans3"}])
    assert [c["name"] for c in v["citationsToEarn"]] == ["dir"] and v["citationsToEarn"][0]["sourceUrl"] == "https://b.com"
    assert len(v["googleBusinessProfile"]["description"]) <= 750 and [a["question"] for a in v["aiSearchAnswers"]] == ["f1", "f2", "f3"]

    site = {"hero": {"headline": "word " * 20, "subhead": "s", "primaryCta": "c" * 30, "secondaryCta": "ok"},
            "sections": [{"title": "t", "copy": "c" * 601}, {"title": "t", "copy": "c"}], "servicePages": [{"targetPhrase": "hull repair chicago"}]}
    site = enforce_website(site, ["gelcoat fix", "fiberglass hull repair near me"])
    assert len(site["hero"]["headline"]) <= 70 and site["hero"]["primaryCta"] == "" and len(site["sections"]) == 1
    assert site["servicePages"][0]["targetPhrase"] == "fiberglass hull repair near me"

    assert jsonld_ok('{"@type": "LocalBusiness"}') and not jsonld_ok("{oops") and not jsonld_ok(None)
    assert json.loads(fallback_jsonld(v2))["@type"] == "LocalBusiness"

    from fastapi.testclient import TestClient

    client = TestClient(app)
    boat = PRESETS[0]["intake"]
    bad_radius = {**boat, "radiusMiles": 4}
    empty_services = {**boat, "services": []}
    assert client.post("/api/sessions", json=bad_radius).status_code == 422
    assert client.post("/api/sessions", json=empty_services).status_code == 422
    chips = make_questions(IntakeV2.model_validate(boat))[0]["chips"]
    assert all(not specialty_match(chip, boat["specialty"]) for chip in chips)
    dental = PRESETS[1]["intake"]
    dental_chips = make_questions(IntakeV2.model_validate(dental))[0]["chips"]
    assert "TMJ treatment" not in dental_chips
    assert "Cleanings" in dental_chips
    assert chips == ["Captaining", "Charters", "Detailing"]
    queued = {"sessionId": "x", "workerStage": "queued", "evidenceCount": 0, "evidenceByKind": {}, "liveTicker": [], "evidence": [],
              "report": None, "task": object()}
    assert session_payload(queued)["workerStage"] == "scanning_competitors" and queued["workerStage"] == "queued"
    saved = stored(queued, workerStage="scanning_competitors")["data"]
    assert "task" not in saved and saved["workerStage"] == "scanning_competitors" and json.dumps(saved)


async def run_blueprints(s: dict, answers: dict) -> None:
    rep, intake = s["report"], s["business"]
    stop = rep["differentiation"]["stopLeadingWith"]
    d, hd = rep["differentiation"], rep["handout"]

    def build(tool: dict, label: str, extra: str) -> dict:
        ctx = (f"BUSINESS INPUTS:\n{json.dumps(intake, indent=1)}\n\nOWNER ANSWERS:\n{json.dumps(answers, indent=1)}\n\n"
               f"CHOSEN LANE: {d['recommendedLane']}\nSTOP LEADING WITH: {json.dumps(stop)}\n"
               f"SEARCH PHRASES: {json.dumps(hd['searchPhrases'])}\n\nLIVE WEB EVIDENCE:\n{evidence_block(s)}\n\n{COPY_RULES}\n")
        return call(tool, ctx + extra, label)

    def site() -> dict:
        return build(WEBSITE_TOOL, "call B (website)",
                     "You design best-case local-service homepages. Respond only by calling the submit_website_blueprint tool. "
                     "Limits: hero headline at most 70 characters, subhead at most 160, each CTA at most 25; 3-6 sections with title at most 60 and "
                     "copy at most 600 characters; 2-4 service pages whose targetPhrase is copied exactly from SEARCH PHRASES; 4-5 short navigation labels.")

    def ads() -> dict:
        return build(ADS_TOOL, "call C (ads+visibility)",
                     "You write local Google Search ads, a Meta ad and a Google + AI search visibility plan. Respond only by calling the submit_ads_and_visibility tool. "
                     f"Limits, count characters: 6-10 Google headlines at most 30 characters each, 2-4 descriptions at most 90, Meta primaryText at most 125, "
                     f"Meta headline at most 40, geoRadiusMiles {intake.get('radiusMiles', 3)}; negativeKeywords include every STOP LEADING WITH service; "
                     "GBP description at most 700 characters, specialty first, area named; 3-5 aiSearchAnswers, each answer at most 300 characters in plain "
                     "sentences naming the business, the specialty and the area first, no superlatives; 3-5 citationsToEarn, each citing the evidenceId of a "
                     "(platform) evidence item. Use the support.google.com evidence for a real GBP category name.")

    b, c = await asyncio.gather(asyncio.to_thread(site), asyncio.to_thread(ads), return_exceptions=True)
    try:
        if isinstance(b, Exception):
            raise b
        rep["websiteBlueprint"] = enforce_website(b, hd["searchPhrases"])
    except Exception as exc:
        s["sectionErrors"]["websiteBlueprint"] = explain(exc)
    try:
        if isinstance(c, Exception):
            raise c
        rep["adsBlueprint"] = enforce_ads(c["adsBlueprint"], intake, stop)
        rep["searchVisibility"] = enforce_visibility(c["searchVisibility"], s["evidence"], hd.get("faqs", []))
    except Exception as exc:
        s["sectionErrors"]["adsBlueprint"] = s["sectionErrors"]["searchVisibility"] = explain(exc)


@app.post("/api/sessions/{sid}/complete")
async def complete(sid: str, body: Complete):
    s = await get_session(sid)
    if s["workerStage"] == "report_ready":
        return {"report": s["report"]}
    if s["workerStage"].startswith("synthesizing"):
        raise HTTPException(409, "The report is already being built")
    if supa():
        if s["workerStage"] == "queued" and await claim(s, "queued", STAGES[0]):
            await run_saving(s, worker(s))
        for _ in range(31):  # another request is scanning: wait up to 30s for it
            if s["workerStage"] not in ("queued", *STAGES):
                break
            await asyncio.sleep(1)
            s = await get_session(sid)
        else:
            raise HTTPException(503, "research still running, try again")
    else:
        await s["task"]
    if s["workerStage"] == "error" and not s.get("evidence"):  # only a worker failure is final; a failed synthesis can be retried
        raise HTTPException(502, s["error"])
    s["error"], s["sectionErrors"], s["report"] = None, {}, None
    if supa() and not await claim(s, s["workerStage"], "synthesizing_lane"):  # two completes must not both synthesize
        raise HTTPException(409, "The report is already being built")

    async def synthesize() -> None:
        s["workerStage"] = "synthesizing_lane"
        s["report"] = await asyncio.to_thread(lane_report, s, body.answers)
        s["workerStage"] = "synthesizing_blueprints"
        await run_blueprints(s, body.answers)

    try:
        await run_saving(s, synthesize())
    except Exception as exc:
        s["workerStage"], s["error"], s["report"] = "error", explain(exc), None
        await persist(s)
        raise HTTPException(502, s["error"])
    s["workerStage"] = "report_ready"
    await persist(s)
    return {"report": s["report"]}


app.mount("/", StaticFiles(directory=Path(__file__).parent.parent / "frontend", html=True, check_dir=False), name="frontend")
