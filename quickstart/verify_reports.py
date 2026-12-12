"""Check snapshots offline. Pass --live to run both paid presets once on localhost."""
import argparse
import asyncio
import json
import re
import traceback
from pathlib import Path
from time import monotonic

import httpx

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
SAFETY = "Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement."


def verify(report, evidence=None):
    handout = report["handout"]
    assert [len(handout[k]) for k in ("searchPhrases", "faqs", "sevenDayActionList")] == [5, 3, 7]
    assert isinstance(json.loads(handout["jsonLdSchema"]), dict)
    assert handout["disclaimer"] == SAFETY
    assert not re.search(r"\bE\d+\b", json.dumps(report))
    website = report["websiteBlueprint"]
    assert all(p["targetPhrase"] in handout["searchPhrases"] for p in website["servicePages"])
    search = report["adsBlueprint"]["googleSearch"]
    assert len(search["headlines"]) >= 5 and all(len(x) <= 30 for x in search["headlines"])
    assert len(search["descriptions"]) >= 2 and all(len(x) <= 90 for x in search["descriptions"])
    meta = report["adsBlueprint"]["meta"]
    assert len(meta["primaryText"]) <= 125 and len(meta["headline"]) <= 40
    visibility = report["searchVisibility"]
    assert len(visibility["googleBusinessProfile"]["description"]) <= 750
    assert len(visibility["aiSearchAnswers"]) >= 3 and len({item["sourceUrl"] for item in visibility["citationsToEarn"]}) >= 2
    for items, kinds in [(report["competitors"], {"competitor", "review"}),
                         (report["platforms"] + visibility["citationsToEarn"], {"platform"})]:
        assert items
        for item in items:
            assert item["sourceUrl"].startswith("https://") and item["verbatimSnippet"]
            if evidence is not None:
                assert any(e["url"] == item["sourceUrl"] and e["kind"] in kinds
                           and item["verbatimSnippet"] in e["content"] for e in evidence), item["name"]


async def run(client, preset, output):
    name = preset["id"]
    start = monotonic()
    session = (await client.post("/api/sessions", json=preset["intake"])).raise_for_status().json()
    url = "/api/sessions/" + session["sessionId"]
    answers = {q["id"]: ", ".join(q["chips"][:3]) for q in session["questions"]}
    complete = None
    lane = None
    while True:
        state = (await client.get(url)).raise_for_status().json()
        stage = state["workerStage"]
        if stage == "error":
            reason = state.get("error", "")
            if reason.startswith(("Tavily ", "This Tavily", "Claude ", "This Claude")):
                print(name, reason[:100])
            raise RuntimeError(f"{name} stopped at " + ("synthesis" if complete else "research"))
        if stage == "worker_done" and complete is None:
            worker = monotonic()
            complete = asyncio.create_task(client.post(url + "/complete", json={"answers": answers}))
        if state.get("report") and lane is None:
            lane = monotonic()
        if complete and complete.done():
            response = complete.result().raise_for_status().json()
            if stage == "report_ready":
                break
        await asyncio.sleep(0.25)
    end = monotonic()
    print(f"{name} worker {worker-start:.2f}s  A {lane-worker:.2f}s  B+C {end-lane:.2f}s  total {end-start:.2f}s", flush=True)
    assert not state.get("sectionErrors"), list(state["sectionErrors"])
    assert response["report"] == state["report"]
    verify(state["report"], state["evidence"])
    if output:
        path = output / ("fallback-demo.json" if name == "boat" else "fallback-dental.json")
        with path.open("x") as stream:
            json.dump(state["report"], stream, indent=2, ensure_ascii=False)
            stream.write("\n")
    print(name, "verified", flush=True)


async def live(output, port):
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=180) as client:
        presets = (await client.get("/api/presets")).raise_for_status().json()
        assert sorted(p["id"] for p in presets) == ["boat", "dental"]
        results = await asyncio.gather(*(asyncio.wait_for(run(client, p, output), 200) for p in presets),
                                       return_exceptions=True)
        for preset, result in zip(presets, results):
            if isinstance(result, Exception):
                print(preset["id"], type(result).__name__, "line", traceback.extract_tb(result.__traceback__)[-1].lineno)
        if any(isinstance(result, Exception) for result in results):
            raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--output", type=Path, help="Existing directory for verified snapshots, never overwrites files")
    args = parser.parse_args()
    if args.live:
        asyncio.run(live(args.output, args.port))
    else:
        for fixture in ("fallback-demo.json", "fallback-dental.json"):
            verify(json.loads((FRONTEND / fixture).read_text()))
            print(fixture, "verified offline")
