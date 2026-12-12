import asyncio
import json
import os
import re
import uuid
from pathlib import Path

import anthropic
import tavily.errors
from anthropic import Anthropic
from dotenv import find_dotenv, load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from tavily import TavilyClient

load_dotenv(find_dotenv(usecwd=True))
_missing = [k for k in ("ANTHROPIC_API_KEY", "TAVILY_API_KEY") if not os.getenv(k)]
if _missing:
    raise RuntimeError(f"Missing env var(s): {', '.join(_missing)}. Put them in .env.")

MODEL = "claude-sonnet-5-5"
DISCLAIMER = "Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement."
STAGES = ["scanning_competitors", "mining_reviews", "finding_platforms"]

app = FastAPI()
tav = TavilyClient()
claude = Anthropic()
SESSIONS: dict[str, dict] = {}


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
    t = f"{s.trade} {s.suspectedSpecialty}".lower()
    if re.search(r"boat|marine|hull|marina|yacht|fiberglass", t):
        q1 = ("Which broad services should stop leading your page one (charters, captaining, general work), "
              "and is your specialty emergency/same-week work or scheduled?",
              ["Drop charters and captaining from page one", "Emergency / same-week repair only", "Scheduled seasonal work too"])
        q2 = ("What proof can you show that a nearby shop can't?",
              ["Before/after hull photos", "Same-day dockside photo triage", "Written scope before haul-out", "Years / licenses / insurance"])
    elif re.search(r"dent|tmj|orthodon|jaw", t):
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


async def worker(s: dict) -> None:
    b = s["business"]
    specialty, trade, area = b["suspectedSpecialty"], b["trade"], b["chicagoArea"]
    plan = [
        ("competitor", f"{specialty} {trade} near {area} Chicago"),
        ("review", f"{trade} {specialty} Chicago reviews complaints slow callback surprise bill"),
        ("platform", f"best directories and platforms to list a {trade} business in Chicago {specialty}"),
    ]
    done = 0

    async def run(kind: str, query: str) -> list[dict]:
        nonlocal done
        res = await asyncio.to_thread(tav.search, query=query, search_depth="basic", max_results=5)
        items = [r for r in res.get("results", []) if str(r.get("url", "")).startswith("https://") and r.get("content")]
        for r in items:
            s["liveTicker"].append({"label": r.get("title") or r["url"], "sourceUrl": r["url"], "kind": kind})
        s["evidenceCount"] = len(s["liveTicker"])
        done += 1
        if done < len(STAGES):
            s["workerStage"] = STAGES[done]
        if kind == "competitor" and items:
            s["dynamicQ2Hint"] = "Nearby: " + "; ".join((r.get("title") or r["url"])[:60] for r in items[:2])
        return items

    try:
        results = await asyncio.gather(*(run(k, q) for k, q in plan))
        evidence, seen = [], set()
        for (kind, _), items in zip(plan, results):
            for r in items:
                if r["url"] in seen:
                    continue
                seen.add(r["url"])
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


def cite(items: list[dict], evidence: list[dict]) -> list[dict]:
    by_id, out = {e["id"]: e for e in evidence}, []
    for it in items:
        e = by_id.get(it.pop("evidenceId", None))
        if not e:
            continue
        c = e["content"]
        end = min(len(c), 280)
        if end < len(c):
            cut = max(c.rfind(". ", 0, end), c.rfind(" ", 0, end))
            end = cut + 1 if cut > 80 else end
        out.append({**it, "sourceUrl": e["url"], "sourceTitle": e["title"], "verbatimSnippet": c[:end].strip()})
    return out


def _selfcheck() -> None:
    ev = [{"id": "E1", "url": "https://a.com", "title": "A", "content": "Hull repair. " * 40}]
    got = cite([{"name": "x", "evidenceId": "E1"}, {"name": "y", "evidenceId": "E9"}, {"name": "z"}], ev)
    assert [g["name"] for g in got] == ["x"]
    assert got[0]["verbatimSnippet"] in ev[0]["content"] and len(got[0]["verbatimSnippet"]) <= 280
    assert got[0]["sourceUrl"].startswith("https://")


def synthesize(s: dict, answers: dict) -> dict:
    ev = "\n\n".join(
        f"[{e['id']}] ({e['kind']}) {e['title']} — {e['url']}\n{e['content'][:1200]}"
        + (f"\nPAGE EXTRACT: {e['extract']}" if e.get("extract") else "")
        for e in s["evidence"])
    prompt = (f"You are a Chicago local-business positioning strategist.\n\n{WEDGE}\n\n"
              f"BUSINESS INPUTS:\n{json.dumps(s['business'], indent=1)}\n\nOWNER ANSWERS:\n{json.dumps(answers, indent=1)}\n\n"
              f"LIVE WEB EVIDENCE (cite only by evidenceId):\n{ev}\n\n"
              "Respond only by calling the submit_report tool. 3-6 competitors and 3-5 platforms, each citing the evidenceId "
              "of the evidence item that supports it; competitors must be real nearby businesses named in the evidence. "
              "Do not invent URLs, prices or statistics. Never mention evidence ids in any text field. The handout must be ready to paste into a Google Business Profile and homepage.")
    r = claude.messages.create(model=MODEL, max_tokens=6000, thinking={"type": "between_tools"}, tools=[REPORT_TOOL],
                               messages=[{"role": "user", "content": prompt}])
    rep = next((b.input for b in r.content if b.type == "tool_use"), None)
    if rep is None:
        raise RuntimeError("Claude did not call submit_report")
    rep = json.loads(re.sub(r" ?\(E\d+(?:, ?E\d+)*\)", "", json.dumps(rep)))  # evidence ids are for citing, not for owner-facing prose
    rep["competitors"] = cite(rep.get("competitors", []), s["evidence"])
    rep["platforms"] = cite(rep.get("platforms", []), s["evidence"])
    rep["handout"]["disclaimer"] = DISCLAIMER
    return rep


@app.post("/api/sessions/{sid}/complete")
async def complete(sid: str, body: Complete):
    s = get_session(sid)
    if s["report"]:
        return {"report": s["report"]}
    await s["task"]
    if s["workerStage"] == "error":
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
