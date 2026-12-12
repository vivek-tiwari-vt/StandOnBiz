import asyncio
import json
import os
import re
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

import anthropic
import tavily.errors
from anthropic import Anthropic
from dotenv import find_dotenv, load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints as SC, ValidationError, field_validator
from tavily import TavilyClient

load_dotenv(find_dotenv(usecwd=True))
if not os.getenv("TAVILY_API_KEY"):
    raise RuntimeError("Missing env var: TAVILY_API_KEY. Put it in .env.")

MODEL = "claude-sonnet-5-5"
DISCLAIMER = "Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement."
STAGES = ["scanning_competitors", "mining_reviews", "finding_platforms"]
CTAS = ["Send Message", "Call Now", "Learn More", "Get Quote"]

app = FastAPI()
tav = TavilyClient()
_claude: Anthropic | None = None
SESSIONS: dict[str, dict] = {}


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


def S(lo: int, hi: int):
    return Annotated[str, SC(strip_whitespace=True, min_length=lo, max_length=hi)]


class Location(BaseModel):
    area: S(2, 80)
    zip: Annotated[str, SC(pattern=r"^\d{5}$")] | None = None


class IntakeV2(BaseModel):
    businessName: S(1, 80)
    websiteUrl: Annotated[str, SC(strip_whitespace=True, max_length=200, pattern=r"^https?://\S+$")] | None = None
    location: Location
    radiusMiles: int = Field(ge=1, le=3)
    trade: S(2, 60)
    services: list[S(2, 60)] = Field(min_length=1, max_length=12)
    specialty: S(2, 120)

    @field_validator("services")
    @classmethod
    def dedupe(cls, v: list[str]) -> list[str]:
        seen: dict[str, str] = {}
        for x in v:
            seen.setdefault(x.lower(), x)
        return list(seen.values())


class Complete(BaseModel):
    answers: dict[str, Annotated[str, SC(max_length=500)]]

    @field_validator("answers")
    @classmethod
    def need_both(cls, v: dict[str, str]) -> dict[str, str]:
        if not {"q1", "q2"} <= v.keys():
            raise ValueError("answers must include q1 and q2")
        return v


PRESETS = [
    {"id": "boat", "label": "Chicago boat generalist → hull holes & gelcoat",
     "intake": {"businessName": "Lakefront Captain & Fiberglass", "websiteUrl": None,
                "location": {"area": "Burnham Harbor, South Loop, Chicago", "zip": "60605"}, "radiusMiles": 3,
                "trade": "Boat repair and marine services",
                "services": ["Captaining", "Charters", "Fiberglass repair", "Gelcoat repair", "Detailing"],
                "specialty": "Fixing hull holes and gelcoat damage"}},
    {"id": "dental", "label": "Lincoln Park dentist → TMJ / jaw pain",
     "intake": {"businessName": "Lincoln Park Family Dental", "websiteUrl": None,
                "location": {"area": "Lincoln Park, Chicago", "zip": "60614"}, "radiusMiles": 2,
                "trade": "General dentistry",
                "services": ["Cleanings", "Fillings", "Whitening", "Crowns", "TMJ treatment"],
                "specialty": "TMJ and jaw pain relief"}},
]


@app.get("/api/presets")
async def presets():
    return PRESETS


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in {"and", "the", "for"}}


def make_questions(s: IntakeV2) -> list[dict]:
    kind = lane(f"{s.trade} {s.specialty}")
    q1 = ("Which of your services will you stop leading with on your homepage and ads?",
          [x for x in s.services if not words(x) & words(s.specialty)])
    if kind == "boat":
        q2 = ("What proof can you show that a nearby shop can't?",
              ["Before/after hull photos", "Same-day dockside photo triage", "Written scope before haul-out", "Years / licenses / insurance"])
    elif kind == "dental":
        q2 = ("What proof can you show that a chain office can't?",
              ["Before/after case results", "45-minute root-cause consult", "Upfront flat-rate pricing", "Years / credentials / training"])
    else:
        q2 = ("What proof can you show that nearby competitors can't?",
              ["Before/after photos", "Same-day triage", "Upfront flat-rate scope", "Years / licenses / insurance"])
    return [{"id": "q1", "text": q1[0], "chips": q1[1]}, {"id": "q2", "text": q2[0], "chips": q2[1]}]


BOAT = r"boat|marine|hull|marina|yacht|fiberglass"
DENTAL = r"dent|tmj|orthodon|jaw"
SITES = {  # lane -> (review/forum domains, platform domains)
    "boat": (["yelp.com", "reddit.com", "thehulltruth.com", "boatdesign.net"],
             ["boatplanet.com", "marinas.com", "boatus.com", "chicagoharbors.info", "discoverboating.com", "yelp.com"]),
    "dental": (["reddit.com", "yelp.com", "ratemds.com", "realself.com"], ["zocdoc.com", "healthgrades.com", "ada.org", "yelp.com"]),
    "generic": (["yelp.com", "reddit.com"], ["yelp.com", "angi.com", "thumbtack.com", "bbb.org"]),
}
NOT_COMPETITORS = {d for pair in SITES.values() for ds in pair for d in ds} | {"support.google.com"}


def lane(text: str) -> str:
    return "boat" if re.search(BOAT, text.lower()) else "dental" if re.search(DENTAL, text.lower()) else "generic"


def domain(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.")


def is_competitor(r: dict) -> bool:
    d = domain(r["url"])
    return not any(d == x or d.endswith("." + x) for x in NOT_COMPETITORS) \
        and not re.search(r"how[- ]to|/blog/|steps", f"{r['url']} {r.get('title', '')}".lower())


def chicago_platform(r: dict) -> bool:
    blob = f"{r.get('url', '')} {r.get('title', '')}".lower()
    if "boatplanet.com" in blob and "/il/" not in blob and "chicago" not in blob and "illinois" not in blob:
        return False
    return True


async def worker(s: dict) -> None:
    b = s["intake"]
    specialty, trade, area, zip_ = b["specialty"], b["trade"], b["location"]["area"], b["location"]["zip"] or ""
    review_sites, platform_sites = SITES[lane(f"{trade} {specialty}")]
    done, total = 0, 4

    async def search(query: str, max_results: int = 5, **kw) -> list[dict]:
        res = await asyncio.to_thread(tav.search, query=query, search_depth="basic", max_results=max_results, **kw)
        return [r for r in res.get("results", []) if cited_https(r.get("url")) and r.get("content")]

    async def run(kind: str, query: str, **kw) -> list[dict]:
        nonlocal done
        items = await search(query, **kw)
        if kind == "competitor":
            items = [r for r in items if is_competitor(r)]
        if kind == "review" and len({domain(r["url"]) for r in items}) < 2:
            items += await search(f"{specialty} {trade} {area} reviews complaints")
        if kind == "platform":
            items = [r for r in items if chicago_platform(r)]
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
            s["liveTicker"].append({"label": r.get("title") or r["url"], "sourceUrl": r["url"], "kind": kind, "domain": domain(r["url"])})
        items = fresh
        s["evidenceCount"] = len(s["liveTicker"])
        s["evidenceByKind"] = dict(Counter(x["kind"] for x in s["liveTicker"]))
        done += 1
        s["workerStage"] = STAGES[min(done, len(STAGES) - 1)]
        if kind == "competitor" and items:
            s["dynamicQ2Hint"] = "Nearby: " + "; ".join((r.get("title") or r["url"])[:60] for r in items[:2])
        return items

    plan = [
        ("competitor", run("competitor", f"{specialty} {trade} near {area} {zip_}".strip(), max_results=8)),
        ("review", run("review", f"{specialty} {area}", include_domains=review_sites)),
        ("platform", run("platform", f"{trade} {specialty} Chicago", include_domains=platform_sites)),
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
        s["evidenceByKind"] = dict(Counter(e["kind"] for e in evidence))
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


@app.post("/api/sessions")
async def create_session(body: IntakeV2):
    sid = uuid.uuid4().hex[:12]
    s = {"sessionId": sid, "intake": body.model_dump(), "workerStage": STAGES[0], "evidenceCount": 0, "evidenceByKind": {},
         "liveTicker": [], "evidence": [], "report": None, "error": None, "sectionErrors": {}}
    SESSIONS[sid] = s
    s["task"] = asyncio.create_task(worker(s))
    return {"sessionId": sid, "workerStage": s["workerStage"], "questions": make_questions(body)}


def get_session(sid: str) -> dict:
    if sid not in SESSIONS:
        raise HTTPException(404, "unknown session")
    return SESSIONS[sid]


@app.get("/api/sessions/{sid}")
async def read_session(sid: str):
    s = get_session(sid)
    out = {k: s[k] for k in ("sessionId", "workerStage", "evidenceCount", "evidenceByKind", "liveTicker", "evidence", "report", "error", "sectionErrors")}
    if "dynamicQ2Hint" in s:
        out["dynamicQ2Hint"] = s["dynamicQ2Hint"]
    return out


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
        out.append({**it, "sourceUrl": e["url"], "sourceTitle": e["title"], "verbatimSnippet": c[:end].strip()})
    return out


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


def call(tool: dict, prompt: str, label: str) -> dict:
    t0 = time.time()
    r = claude_client().messages.create(model=MODEL, max_tokens=16000, thinking={"type": "between_tools"}, tools=[tool],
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


def fallback_jsonld(intake: dict) -> str:
    ld = {"@context": "https://schema.org", "@type": "LocalBusiness", "name": intake["businessName"],
          "description": intake["specialty"], "areaServed": intake["location"]["area"]}
    if intake["location"]["zip"]:
        ld["address"] = {"@type": "PostalAddress", "postalCode": intake["location"]["zip"]}
    if intake["websiteUrl"]:
        ld["url"] = intake["websiteUrl"]
    return json.dumps(ld, indent=2)


def lane_report(s: dict, answers: dict) -> dict:
    prompt = (f"You are a Chicago local-business positioning strategist.\n\n{WEDGE}\n\n"
              f"BUSINESS INTAKE:\n{json.dumps(s['intake'], indent=1)}\n\nOWNER ANSWERS (q1 = services they will stop leading with, q2 = proof they can show):\n{json.dumps(answers, indent=1)}\n\n"
              f"LIVE WEB EVIDENCE (cite only by evidenceId):\n{evidence_block(s)}\n\n"
              "Respond only by calling the submit_report tool. 3-6 competitors and 3-5 platforms, each citing the evidenceId "
              "of the evidence item that supports it; competitors may cite only (competitor) or (review) evidence, platforms only (platform) evidence; competitors must be real nearby businesses named in the evidence. "
              "stopLeadingWith lists the services from the owner's q1 answer, spelled as in their intake services. "
              f"Do not invent URLs, prices or statistics. {COPY_RULES} The handout must be ready to paste into a Google Business Profile and homepage.")
    rep = call(REPORT_TOOL, prompt, "call A (lane)")
    if "handout" not in rep:
        raise RuntimeError("Claude returned no complete report; click Build my lane again")
    rep["competitors"] = cite(rep.get("competitors", []), s["evidence"], {"competitor", "review"})
    rep["platforms"] = cite(rep.get("platforms", []), s["evidence"], {"platform"})
    if not jsonld_ok(rep["handout"].get("jsonLdSchema")):
        rep["handout"]["jsonLdSchema"] = fallback_jsonld(s["intake"])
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


def enforce_ads(a: dict, intake: dict, stop: list[str]) -> dict:
    g, m = a["googleSearch"], a["meta"]
    g["headlines"], g["descriptions"] = fit(g["headlines"], 30, 10), fit(g["descriptions"], 90, 4)
    g["keywords"] = [k for k in g["keywords"] if k.get("match") in ("phrase", "exact") and k.get("phrase")]
    have = {x.lower() for x in g["negativeKeywords"]}
    g["negativeKeywords"] += [x.lower() for x in stop if x.lower() not in have]
    g["geoTarget"] = f"{intake['radiusMiles']}-mile radius around {intake['location']['zip'] or intake['location']['area']}"
    m["primaryText"], m["headline"] = clip(m["primaryText"], 125), clip(m["headline"], 40)
    m["cta"] = m["cta"] if m["cta"] in CTAS else "Learn More"
    m["geoRadiusMiles"] = intake["radiusMiles"]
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

    good = PRESETS[0]["intake"]

    def bad(**kw) -> bool:
        try:
            IntakeV2(**{**good, **kw})
        except ValidationError:
            return True
        return False

    assert not bad()
    assert bad(radiusMiles=4) and bad(radiusMiles=0) and bad(services=[]) and bad(services=["x"]) and bad(services=["ab"] * 1 + ["cd%d" % i for i in range(12)])
    assert bad(location={"area": "Loop", "zip": "6060"}) and bad(websiteUrl="ftp://x.com") and bad(businessName="  ")
    assert IntakeV2(**{**good, "services": ["Detailing", "detailing ", "Charters"]}).services == ["Detailing", "Charters"]
    try:
        Complete(answers={"q1": "x"})
        raise AssertionError("q2 should be required")
    except ValidationError:
        pass
    assert [q["chips"] for q in make_questions(IntakeV2(**good))][0] == ["Captaining", "Charters", "Fiberglass repair", "Detailing"]
    assert "TMJ treatment" not in make_questions(IntakeV2(**PRESETS[1]["intake"]))[0]["chips"]

    intake = IntakeV2(**good).model_dump()
    ads = {"googleSearch": {"headlines": ["x" * 30, "y" * 31] + ["h%d" % i for i in range(12)], "descriptions": ["d" * 90, "e" * 91],
                            "keywords": [{"phrase": "a", "match": "phrase"}, {"phrase": "b", "match": "broad"}],
                            "negativeKeywords": ["jobs", "charter"], "geoTarget": "x"},
           "meta": {"primaryText": "word " * 40, "headline": "h", "cta": "Buy Now", "geoRadiusMiles": 9}}
    out = enforce_ads(ads, intake, ["Charters", "Captaining"])
    g = out["googleSearch"]
    assert "y" * 31 not in g["headlines"] and len(g["headlines"]) == 10 and all(len(h) <= 30 for h in g["headlines"])
    assert g["descriptions"] == ["d" * 90] and [k["phrase"] for k in g["keywords"]] == ["a"]
    assert g["negativeKeywords"] == ["jobs", "charter", "charters", "captaining"] and g["geoTarget"] == "3-mile radius around 60605"
    assert out["meta"]["geoRadiusMiles"] == 3 and out["meta"]["cta"] == "Learn More" and len(out["meta"]["primaryText"]) <= 125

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
    assert json.loads(fallback_jsonld(intake))["@type"] == "LocalBusiness"


async def run_blueprints(s: dict, answers: dict) -> None:
    rep, intake = s["report"], s["intake"]
    stop = rep["differentiation"]["stopLeadingWith"]
    d, hd = rep["differentiation"], rep["handout"]

    def build(tool: dict, label: str, extra: str) -> dict:
        ctx = (f"BUSINESS INTAKE:\n{json.dumps(intake, indent=1)}\n\nOWNER ANSWERS:\n{json.dumps(answers, indent=1)}\n\n"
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
                     f"Meta headline at most 40, geoRadiusMiles {intake['radiusMiles']}; negativeKeywords include every STOP LEADING WITH service; "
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
    s = get_session(sid)
    if s["workerStage"] == "report_ready":
        return {"report": s["report"]}
    if s["workerStage"].startswith("synthesizing"):
        raise HTTPException(409, "The report is already being built")
    await s["task"]
    if s["workerStage"] == "error" and not s.get("evidence"):  # only a worker failure is final; a failed synthesis can be retried
        raise HTTPException(502, s["error"])
    s["error"], s["sectionErrors"], s["report"] = None, {}, None
    try:
        s["workerStage"] = "synthesizing_lane"
        s["report"] = await asyncio.to_thread(lane_report, s, body.answers)
        s["workerStage"] = "synthesizing_blueprints"
        await run_blueprints(s, body.answers)
    except Exception as exc:
        s["workerStage"], s["error"], s["report"] = "error", explain(exc), None
        raise HTTPException(502, s["error"])
    s["workerStage"] = "report_ready"
    return {"report": s["report"]}


app.mount("/", StaticFiles(directory=Path(__file__).parent.parent / "frontend", html=True, check_dir=False), name="frontend")
