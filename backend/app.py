import asyncio
import contextlib
import json
import os
import re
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


def supa() -> bool:
    # Vercel has many instances and no background work, so sessions live in Supabase there.
    # Local dev and tests keep the in-memory dict unless SESSION_STORE=supabase.
    on = os.getenv("VERCEL") == "1" or os.getenv("SESSION_STORE") == "supabase"
    return bool(on and os.getenv("SUPABASE_URL") and sb_key())


async def _sb(method: str, params: dict | None = None, body: dict | None = None, prefer: str | None = None):
    key = sb_key()
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        **({"Prefer": prefer} if prefer else {}),
    }
    response = await asyncio.to_thread(
        httpx.request,
        method,
        os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/sessions",
        params=params,
        content=None if body is None else json.dumps(body),
        headers=headers,
        timeout=15,
    )
    response.raise_for_status()
    return response.json() if response.content else None


def stored(s: dict, **over) -> dict:
    data = {k: v for k, v in s.items() if k != "task" and not str(k).startswith("_")}
    data.update(over)
    return {"data": data, "updated_at": datetime.now(timezone.utc).isoformat()}


async def persist(s: dict) -> None:
    if supa():
        await _sb("POST", body={"id": s["sessionId"], **stored(s)}, prefer="resolution=merge-duplicates")


async def claim(s: dict, from_stage: str, to_stage: str) -> bool:
    rows = await _sb(
        "PATCH",
        {"id": f"eq.{s['sessionId']}", "data->>workerStage": f"eq.{from_stage}"},
        stored(s, workerStage=to_stage),
        prefer="return=representation",
    )
    if rows:
        s["workerStage"] = to_stage
    return bool(rows)


async def run_saving(s: dict, coro) -> None:
    if not supa():
        return await coro
    task = asyncio.ensure_future(coro)
    try:
        while not (await asyncio.wait({task}, timeout=0.5))[0]:
            with contextlib.suppress(httpx.HTTPError):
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
        raise RuntimeError("Claude key is missing. Add ANTHROPIC_API_KEY, then click Build my lane again.")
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


class FollowUpAnswers(BaseModel):
    q1: str
    q2: str

    @field_validator("q1", "q2")
    @classmethod
    def limit_answer(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Each answer must be a string")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Each answer is required")
        if len(cleaned) > 500:
            raise ValueError("Each answer must be at most 500 characters")
        return cleaned


class Complete(BaseModel):
    answers: FollowUpAnswers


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
    for k in ("dynamicQ2Hint", "error", "sectionErrors"):
        if k in s:
            out[k] = s[k]
    # Progressive report: hide the lane payload until blueprints start so the UI
    # only opens the report once Call A has been stored.
    if s.get("report") and s["workerStage"] in {"synthesizing_blueprints", "report_ready"}:
        out["report"] = s["report"]
    return out


@app.get("/api/sessions/{sid}")
async def read_session(sid: str):
    s = await get_session(sid)
    if supa() and s["workerStage"] == "queued" and await claim(s, "queued", STAGES[0]):
        await run_saving(s, worker(s))
    return session_payload(s)


STR = {"type": "string"}


def arr(item: dict, n: int | None = None) -> dict:
    return {"type": "array", "items": item, **({"minItems": n, "maxItems": n} if n else {})}


def obj(**props) -> dict:
    return {"type": "object", "properties": props, "required": list(props)}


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
        snippet = c[:end].strip()
        if snippet not in c:
            snippet = c[: min(len(c), 280)]
        out.append({**it, "sourceUrl": e["url"], "sourceTitle": e["title"], "verbatimSnippet": snippet})
    return out


def rebuild_local_business(business: dict) -> str:
    location = business.get("location") or {}
    area = location.get("area") or ""
    zip_code = location.get("zip")
    schema: dict = {
        "@context": "https://schema.org",
        "@type": "LocalBusiness",
        "name": business.get("businessName") or "",
        "areaServed": [part for part in (area, zip_code) if part],
    }
    url = business.get("websiteUrl")
    if url:
        schema["url"] = url
    return json.dumps(schema, indent=2, ensure_ascii=False)


def ensure_jsonld_schema(handout: dict, business: dict) -> None:
    raw = handout.get("jsonLdSchema")
    if isinstance(raw, (dict, list)):
        handout["jsonLdSchema"] = json.dumps(raw, indent=2, ensure_ascii=False)
        return
    if isinstance(raw, str):
        try:
            json.loads(raw)
            return
        except json.JSONDecodeError:
            pass
    handout["jsonLdSchema"] = rebuild_local_business(business)


def finalize_lane_report(rep: dict, session: dict) -> dict:
    """Fill citations from evidence, scrub ids, validate JSON-LD, overwrite disclaimer."""
    cleaned = json.loads(re.sub(r" ?\(E\d+(?:, ?E\d+)*\)", "", json.dumps(rep)))
    evidence = session.get("evidence") or []
    cleaned["competitors"] = cite(cleaned.get("competitors", []), evidence, {"competitor", "review"})
    cleaned["platforms"] = cite(cleaned.get("platforms", []), evidence, {"platform"})
    handout = cleaned.get("handout")
    if isinstance(handout, dict):
        ensure_jsonld_schema(handout, session.get("business") or {})
        handout["disclaimer"] = DISCLAIMER
    return cleaned


def _selfcheck() -> None:
    ev = [{"id": "E1", "kind": "competitor", "url": "https://a.com", "title": "A", "content": "Hull repair. " * 40}]
    got = cite([{"name": "x", "evidenceId": "E1"}, {"name": "y", "evidenceId": "E9"}, {"name": "z"}], ev, {"competitor", "review"})
    assert [g["name"] for g in got] == ["x"]
    assert got[0]["verbatimSnippet"] in ev[0]["content"] and len(got[0]["verbatimSnippet"]) <= 280
    assert got[0]["sourceUrl"].startswith("https://")
    assert cite([{"name": "p", "evidenceId": "E1"}], ev, {"platform"}) == []
    mixed = ev + [{"id": "E2", "kind": "platform", "url": "https://p.com", "title": "P", "content": "Directory listing for boat repair."}]
    assert cite([{"name": "wrong", "evidenceId": "E2"}], mixed, {"competitor", "review"}) == []
    review_ev = [{"id": "R1", "kind": "review", "url": "https://r.com", "title": "R", "content": "Slow callbacks and long waits at the yard."}]
    review_hit = cite([{"name": "peer", "evidenceId": "R1"}], review_ev, {"competitor", "review"})
    assert review_hit[0]["verbatimSnippet"] in review_ev[0]["content"]
    bad_handout = {"jsonLdSchema": "{not json", "disclaimer": "model wrote this"}
    intake = dict(PRESETS[0]["intake"])
    ensure_jsonld_schema(bad_handout, intake)
    parsed = json.loads(bad_handout["jsonLdSchema"])
    assert parsed["@type"] == "LocalBusiness"
    assert parsed["name"] == intake["businessName"]
    served = parsed["areaServed"]
    served_text = served if isinstance(served, str) else " ".join(str(item) for item in served)
    assert intake["location"]["area"] in served_text
    assert intake["location"]["zip"] in served_text
    kept = {"jsonLdSchema": '{"@type":"LocalBusiness","name":"Keep me"}'}
    ensure_jsonld_schema(kept, intake)
    assert json.loads(kept["jsonLdSchema"])["name"] == "Keep me"
    with_url = {**intake, "websiteUrl": "https://example.com/shop"}
    missing = {"jsonLdSchema": None}
    ensure_jsonld_schema(missing, with_url)
    assert json.loads(missing["jsonLdSchema"])["url"] == "https://example.com/shop"
    finalized = finalize_lane_report({
        "competitors": [{"name": "wrong", "evidenceId": "E2"}, {"name": "ok", "evidenceId": "E1"}],
        "platforms": [{"name": "dir", "evidenceId": "E2"}],
        "handout": {"jsonLdSchema": "nope", "disclaimer": "ignore me", "oneLinePositioning": "Lane (E1)"},
    }, {"evidence": mixed, "business": intake})
    assert [c["name"] for c in finalized["competitors"]] == ["ok"]
    assert finalized["platforms"][0]["verbatimSnippet"] in mixed[1]["content"]
    assert finalized["handout"]["disclaimer"] == DISCLAIMER
    assert "E1" not in finalized["handout"]["oneLinePositioning"]
    json.loads(finalized["handout"]["jsonLdSchema"])
    assert lane("Marine services / boat repair") == "boat" and lane("General dentist") == "dental" and lane("plumber") == "generic"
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


def synthesize(s: dict, answers: dict) -> dict:
    ev = "\n\n".join(
        f"[{e['id']}] ({e['kind']}) {e['title']} — {e['url']}\n{e['content'][:1200]}"
        + (f"\nPAGE EXTRACT: {e['extract']}" if e.get("extract") else "")
        for e in s["evidence"])
    prompt = (f"You are a Chicago local-business positioning strategist.\n\n{WEDGE}\n\n"
              f"BUSINESS INPUTS:\n{json.dumps(s['business'], indent=1)}\n\nOWNER ANSWERS:\n{json.dumps(answers, indent=1)}\n\n"
              f"LIVE WEB EVIDENCE (cite only by evidenceId):\n{ev}\n\n"
              "Respond only by calling the submit_report tool. 3-6 competitors and 3-5 platforms, each citing the evidenceId "
              "of the evidence item that supports it; competitors may cite only (competitor) or (review) evidence, platforms only (platform) evidence; competitors must be real nearby businesses named in the evidence. "
              "Do not invent URLs, prices or statistics. Never mention evidence ids in any text field. The handout must be ready to paste into a Google Business Profile and homepage.")
    r = claude_client().messages.create(model=MODEL, max_tokens=16000, thinking={"type": "between_tools"}, tools=[REPORT_TOOL],
                               messages=[{"role": "user", "content": prompt}])
    print(f"synthesizing_lane: stop_reason={r.stop_reason} output_tokens={r.usage.output_tokens}", flush=True)
    if r.stop_reason == "max_tokens":
        raise RuntimeError("Claude ran out of output tokens before finishing the report")
    rep = next((b.input for b in r.content if b.type == "tool_use"), None)
    if rep is None or "handout" not in rep:
        raise RuntimeError("Claude returned no complete report; click Build my lane again")
    return finalize_lane_report(rep, s)


WEBSITE_TOOL = {
    "name": "submit_website_blueprint",
    "description": "Submit the website blueprint that matches the locked lane.",
    "input_schema": obj(
        websiteBlueprint=obj(
            hero=obj(headline=STR, subhead=STR, primaryCta=STR, secondaryCta=STR),
            sections=arr(obj(id=STR, title=STR, purpose=STR, copy=STR)),
            servicePages=arr(obj(slug=STR, title=STR, targetPhrase=STR, outline=arr(STR))),
            trustSignals=arr(STR),
            removeFromHomepage=arr(STR),
            navigation=arr(STR),
        ),
    ),
}

ADS_TOOL = {
    "name": "submit_ads_and_visibility",
    "description": "Submit the ads blueprint and Google plus AI search visibility plan.",
    "input_schema": obj(
        adsBlueprint=obj(
            googleSearch=obj(
                campaignName=STR, geoTarget=STR,
                keywords=arr(obj(phrase=STR, match={"type": "string", "enum": ["phrase", "exact"]})),
                negativeKeywords=arr(STR),
                headlines=arr(STR),
                descriptions=arr(STR),
                landingPage=STR,
            ),
            meta=obj(
                audience=STR, geoRadiusMiles={"type": "integer"},
                primaryText=STR, headline=STR, creativeIdea=STR,
                cta={"type": "string", "enum": ["Send Message", "Call Now", "Learn More", "Get Quote"]},
            ),
            testPlan=arr(STR),
        ),
        searchVisibility=obj(
            googleBusinessProfile=obj(
                primaryCategory=STR, secondaryCategories=arr(STR), description=STR,
                services=arr(STR), postIdeas=arr(STR),
            ),
            aiSearchAnswers=arr(obj(question=STR, answer=STR)),
            reviewAsk=STR,
            citationsToEarn=arr(obj(name=STR, why=STR, evidenceId=STR)),
        ),
    ),
}


def evidence_block(s: dict) -> str:
    return "\n\n".join(
        f"[{e['id']}] ({e['kind']}) {e['title']} — {e['url']}\n{e['content'][:1200]}"
        + (f"\nPAGE EXTRACT: {e['extract']}" if e.get("extract") else "")
        for e in s.get("evidence") or []
    )


def scrub_ids(payload: dict) -> dict:
    return json.loads(re.sub(r" ?\(E\d+(?:, ?E\d+)*\)", "", json.dumps(payload)))


def clip_words(text: str, limit: int) -> str:
    value = str(text or "")
    if len(value) <= limit:
        return value
    cut = value[:limit]
    space = cut.rfind(" ")
    return cut[:space] if space > 0 else cut


def keep_under(items: list, limit: int) -> list[str]:
    kept = []
    for item in items or []:
        text = str(item)
        if len(text) <= limit:
            kept.append(text)
    return kept


def enforce_website_limits(blueprint: dict) -> dict:
    hero = dict(blueprint.get("hero") or {})
    hero["headline"] = clip_words(hero.get("headline", ""), 70)
    hero["subhead"] = clip_words(hero.get("subhead", ""), 160)
    hero["primaryCta"] = clip_words(hero.get("primaryCta", ""), 25)
    hero["secondaryCta"] = clip_words(hero.get("secondaryCta", ""), 25)
    sections = []
    for section in blueprint.get("sections") or []:
        copy = str(section.get("copy") or "")
        title = str(section.get("title") or "")
        sections.append({
            **section,
            "title": clip_words(title, 60),
            "copy": copy if len(copy) <= 600 else clip_words(copy, 600),
        })
    return {**blueprint, "hero": hero, "sections": sections}


def enforce_ads_limits(blueprint: dict) -> dict:
    search = dict(blueprint.get("googleSearch") or {})
    headlines = keep_under(search.get("headlines") or [], 30)
    descriptions = keep_under(search.get("descriptions") or [], 90)
    search["headlines"] = headlines[:10]
    search["descriptions"] = descriptions[:4]
    meta = dict(blueprint.get("meta") or {})
    meta["primaryText"] = clip_words(meta.get("primaryText", ""), 125)
    meta["headline"] = clip_words(meta.get("headline", ""), 40)
    return {**blueprint, "googleSearch": search, "meta": meta}


def enforce_search_limits(visibility: dict) -> dict:
    gbp = dict(visibility.get("googleBusinessProfile") or {})
    gbp["description"] = clip_words(gbp.get("description", ""), 750)
    answers = []
    for item in visibility.get("aiSearchAnswers") or []:
        answers.append({**item, "answer": clip_words(item.get("answer", ""), 320)})
    return {**visibility, "googleBusinessProfile": gbp, "aiSearchAnswers": answers}


def claude_tool_call(label: str, tool: dict, prompt: str) -> dict:
    r = claude_client().messages.create(
        model=MODEL, max_tokens=16000, thinking={"type": "between_tools"}, tools=[tool],
        messages=[{"role": "user", "content": prompt}],
    )
    print(f"{label}: stop_reason={r.stop_reason} output_tokens={r.usage.output_tokens}", flush=True)
    if r.stop_reason == "max_tokens":
        raise RuntimeError(f"Claude ran out of output tokens before finishing {label}")
    payload = next((b.input for b in r.content if b.type == "tool_use"), None)
    if payload is None:
        raise RuntimeError(f"Claude returned no {label} result; click Build my lane again")
    return payload


def locked_lane(lane_report: dict) -> dict:
    differentiation = lane_report.get("differentiation") or {}
    return {
        "recommendedLane": differentiation.get("recommendedLane") or "",
        "stopLeadingWith": differentiation.get("stopLeadingWith") or [],
    }


def synthesize_website(s: dict, answers: dict, lane_report: dict) -> dict:
    locked = locked_lane(lane_report)
    prompt = (
        "You are writing a paste-ready website blueprint for a Chicago local business.\n\n"
        f"BUSINESS INPUTS:\n{json.dumps(s['business'], indent=1)}\n\n"
        f"OWNER ANSWERS:\n{json.dumps(answers, indent=1)}\n\n"
        f"LOCKED LANE (must agree with this):\n{json.dumps(locked, indent=1)}\n\n"
        f"LIVE WEB EVIDENCE (cite only by evidenceId):\n{evidence_block(s)}\n\n"
        "Respond only by calling the submit_website_blueprint tool. "
        "Hero headline ≤70, subhead ≤160, CTAs ≤25. Section copy ≤600. "
        "Do not invent URLs, prices, dollar budgets, ranking promises or statistics. "
        "Never mention evidence ids in any text field. Match the locked recommendedLane and stopLeadingWith."
    )
    payload = scrub_ids(claude_tool_call("synthesizing_blueprints_b", WEBSITE_TOOL, prompt))
    blueprint = payload.get("websiteBlueprint")
    if not isinstance(blueprint, dict):
        raise RuntimeError("Claude returned no website blueprint")
    return enforce_website_limits(blueprint)


def synthesize_ads_visibility(s: dict, answers: dict, lane_report: dict) -> dict:
    locked = locked_lane(lane_report)
    prompt = (
        "You are writing ads and Google plus AI search copy for a Chicago local business.\n\n"
        f"BUSINESS INPUTS:\n{json.dumps(s['business'], indent=1)}\n\n"
        f"OWNER ANSWERS:\n{json.dumps(answers, indent=1)}\n\n"
        f"LOCKED LANE (must agree with this):\n{json.dumps(locked, indent=1)}\n\n"
        f"LIVE WEB EVIDENCE (cite only by evidenceId):\n{evidence_block(s)}\n\n"
        "Respond only by calling the submit_ads_and_visibility tool. "
        "Search headlines ≤30 chars, descriptions ≤90. Meta primaryText ≤125, headline ≤40. "
        "GBP description ≤750. AI search answers ≤320 and written to be quoted verbatim. "
        "citationsToEarn must cite only (platform) evidence by evidenceId. "
        "Do not invent URLs, prices, dollar budgets, ranking promises or statistics. "
        "Never mention evidence ids in any text field. Match the locked recommendedLane and stopLeadingWith."
    )
    payload = scrub_ids(claude_tool_call("synthesizing_blueprints_c", ADS_TOOL, prompt))
    ads = payload.get("adsBlueprint")
    visibility = payload.get("searchVisibility")
    if not isinstance(ads, dict) or not isinstance(visibility, dict):
        raise RuntimeError("Claude returned no ads or search visibility blueprint")
    citations = visibility.get("citationsToEarn") or []
    filled = []
    for item in citations:
        cited = cite([dict(item)], s.get("evidence") or [], {"platform"})
        if cited:
            row = cited[0]
            filled.append({"name": row.get("name") or item.get("name"), "why": row.get("why") or item.get("why"),
                           "sourceUrl": row["sourceUrl"]})
    visibility = enforce_search_limits({**visibility, "citationsToEarn": filled})
    return {"adsBlueprint": enforce_ads_limits(ads), "searchVisibility": visibility}


def merge_blueprint_results(s: dict, website_result, ads_result) -> None:
    report = dict(s.get("report") or {})
    errors = dict(s.get("sectionErrors") or {})
    if isinstance(website_result, Exception):
        errors["websiteBlueprint"] = explain(website_result)
    elif isinstance(website_result, dict):
        report["websiteBlueprint"] = website_result
    if isinstance(ads_result, Exception):
        errors["adsBlueprint"] = explain(ads_result)
        errors["searchVisibility"] = explain(ads_result)
    elif isinstance(ads_result, dict):
        if ads_result.get("adsBlueprint"):
            report["adsBlueprint"] = ads_result["adsBlueprint"]
        if ads_result.get("searchVisibility"):
            report["searchVisibility"] = ads_result["searchVisibility"]
    s["report"] = report
    if errors:
        s["sectionErrors"] = errors
        s["error"] = "; ".join(f"{key}: {msg}" for key, msg in errors.items())


async def wait_for_worker(s: dict) -> dict:
    if supa():
        if s["workerStage"] == "queued" and await claim(s, "queued", STAGES[0]):
            await run_saving(s, worker(s))
        for _ in range(31):
            if s["workerStage"] not in ("queued", *STAGES):
                return s
            await asyncio.sleep(1)
            s = await get_session(s["sessionId"])
        raise HTTPException(503, "Research is still running. Try Build my lane again.")
    task = s.get("task")
    if task is not None:
        await task
    return s


async def finish_synthesis(s: dict, answers: dict) -> dict:
    s.pop("error", None)
    s.pop("sectionErrors", None)
    s["report"] = None

    async def synthesize_all() -> None:
        s["workerStage"] = "synthesizing_lane"
        s["report"] = await asyncio.to_thread(synthesize, s, answers)
        s["workerStage"] = "synthesizing_blueprints"
        website_result, ads_result = await asyncio.gather(
            asyncio.to_thread(synthesize_website, s, answers, s["report"]),
            asyncio.to_thread(synthesize_ads_visibility, s, answers, s["report"]),
            return_exceptions=True,
        )
        merge_blueprint_results(s, website_result, ads_result)
        s["workerStage"] = "report_ready"

    try:
        await run_saving(s, synthesize_all())
    except Exception as exc:
        s["report"] = None
        s["workerStage"], s["error"] = "error", explain(exc)
        await persist(s)
        raise HTTPException(502, s["error"])
    await persist(s)
    return s["report"]


@app.post("/api/sessions/{sid}/complete")
async def complete(sid: str, body: Complete):
    s = await get_session(sid)
    answers = body.answers.model_dump()
    if s.get("report") and s.get("workerStage") == "report_ready":
        return {"report": s["report"]}
    if supa():
        s = await wait_for_worker(s)
        if s.get("report") and s.get("workerStage") == "report_ready":
            return {"report": s["report"]}
        if str(s.get("workerStage", "")).startswith("synthesizing"):
            raise HTTPException(409, "The report is already being built")
        if s["workerStage"] == "error" and not s.get("evidence"):
            raise HTTPException(502, s.get("error") or "Research failed before any sources were collected.")
        if not await claim(s, s["workerStage"], "synthesizing_lane"):
            raise HTTPException(409, "The report is already being built")
        return {"report": await finish_synthesis(s, answers)}
    lock = s.setdefault("_complete_lock", asyncio.Lock())
    async with lock:
        if s.get("report") and s.get("workerStage") == "report_ready":
            return {"report": s["report"]}
        s = await wait_for_worker(s)
        if s["workerStage"] == "error" and not s.get("evidence"):  # only a worker failure is final; a failed synthesis can be retried
            raise HTTPException(502, s.get("error") or "Research failed before any sources were collected.")
        return {"report": await finish_synthesis(s, answers)}


app.mount("/", StaticFiles(directory=Path(__file__).parent.parent / "frontend", html=True, check_dir=False), name="frontend")
