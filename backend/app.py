import asyncio
import json
import os
import re
import uuid
from pathlib import Path
from urllib.parse import urlparse

import anthropic
import tavily.errors
from anthropic import Anthropic
from dotenv import find_dotenv, load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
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


class NewSession(BaseModel):
    businessName: str
    trade: str
    chicagoArea: str
    currentOffer: str
    pain: str
    suspectedSpecialty: str


class Complete(BaseModel):
    answers: dict[str, str]


def make_questions(s: NewSession) -> list[dict]:
    kind = lane(f"{s.trade} {s.suspectedSpecialty}")
    if kind == "boat":
        q1 = ("Which broad services should stop leading your page one (charters, captaining, general work), "
              "and is your specialty emergency/same-week work or scheduled?",
              ["Drop charters and captaining from page one", "Emergency / same-week repair only", "Scheduled seasonal work too"])
        q2 = ("What proof can you show that a nearby shop can't?",
              ["Before/after hull photos", "Same-day dockside photo triage", "Written scope before haul-out", "Years / licenses / insurance"])
    elif kind == "dental":
        q1 = ("Which broad services should stop leading your page one (cleanings, whitening), "
              "and is your specialty urgent same-week care or scheduled?",
              ["Drop whitening and cleaning ads", "Same-week pain appointments", "Scheduled consults only"])
        q2 = ("What proof can you show that a chain office can't?",
              ["Before/after case results", "45-minute root-cause consult", "Upfront flat-rate pricing", "Years / credentials / training"])
    else:
        q1 = (f"Which broad services should stop leading your page one, and is your specialty ({s.suspectedSpecialty}) "
              "emergency/same-week work or scheduled?",
              ["Drop the generic services", "Emergency / same-week only", "Scheduled work too"])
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
    b = s["business"]
    specialty, trade, area = b["suspectedSpecialty"], b["trade"], b["chicagoArea"]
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
            items += await search(f"{specialty} {trade} Chicago reviews complaints")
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
            s["liveTicker"].append({"label": r.get("title") or r["url"], "sourceUrl": r["url"], "kind": kind})
        items = fresh
        s["evidenceCount"] = len(s["liveTicker"])
        done += 1
        s["workerStage"] = STAGES[min(done, len(STAGES) - 1)]
        if kind == "competitor" and items:
            s["dynamicQ2Hint"] = "Nearby: " + "; ".join((r.get("title") or r["url"])[:60] for r in items[:2])
        return items

    plan = [
        ("competitor", run("competitor", f"{specialty} {trade} near {area} Chicago", max_results=8)),
        ("review", run("review", f"{specialty} Chicago", include_domains=review_sites)),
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
async def create_session(body: NewSession):
    sid = uuid.uuid4().hex[:12]
    s = {"sessionId": sid, "business": body.model_dump(), "workerStage": STAGES[0], "evidenceCount": 0,
         "liveTicker": [], "evidence": [], "report": None}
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
    out = {k: s[k] for k in ("sessionId", "workerStage", "evidenceCount", "liveTicker", "evidence")}
    for k in ("dynamicQ2Hint", "error"):
        if k in s:
            out[k] = s[k]
    if s["workerStage"] == "report_ready":
        out["report"] = s["report"]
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


def _selfcheck() -> None:
    ev = [{"id": "E1", "kind": "competitor", "url": "https://a.com", "title": "A", "content": "Hull repair. " * 40}]
    got = cite([{"name": "x", "evidenceId": "E1"}, {"name": "y", "evidenceId": "E9"}, {"name": "z"}], ev, {"competitor", "review"})
    assert [g["name"] for g in got] == ["x"]
    assert got[0]["verbatimSnippet"] in ev[0]["content"] and len(got[0]["verbatimSnippet"]) <= 280
    assert got[0]["sourceUrl"].startswith("https://")
    assert cite([{"name": "p", "evidenceId": "E1"}], ev, {"platform"}) == []
    assert lane("Marine services / boat repair") == "boat" and lane("General dentist") == "dental" and lane("plumber") == "generic"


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
    print(f"synthesize: stop_reason={r.stop_reason} output_tokens={r.usage.output_tokens}", flush=True)
    if r.stop_reason == "max_tokens":
        raise RuntimeError("Claude ran out of output tokens before finishing the report")
    rep = next((b.input for b in r.content if b.type == "tool_use"), None)
    if rep is None or "handout" not in rep:
        raise RuntimeError("Claude returned no complete report; click Build my lane again")
    rep = json.loads(re.sub(r" ?\(E\d+(?:, ?E\d+)*\)", "", json.dumps(rep)))  # evidence ids are for citing, not for owner-facing prose
    rep["competitors"] = cite(rep.get("competitors", []), s["evidence"], {"competitor", "review"})
    rep["platforms"] = cite(rep.get("platforms", []), s["evidence"], {"platform"})
    rep["handout"]["disclaimer"] = DISCLAIMER
    return rep


@app.post("/api/sessions/{sid}/complete")
async def complete(sid: str, body: Complete):
    s = get_session(sid)
    if s["report"]:
        return {"report": s["report"]}
    await s["task"]
    if s["workerStage"] == "error" and not s.get("evidence"):  # only a worker failure is final; a failed synthesis can be retried
        raise HTTPException(502, s["error"])
    s["workerStage"] = "synthesizing"
    try:
        s["report"] = await asyncio.to_thread(synthesize, s, body.answers)
    except Exception as exc:
        s["workerStage"], s["error"] = "error", explain(exc)
        raise HTTPException(502, s["error"])
    s["workerStage"] = "report_ready"
    return {"report": s["report"]}


app.mount("/", StaticFiles(directory=Path(__file__).parent.parent / "frontend", html=True, check_dir=False), name="frontend")
