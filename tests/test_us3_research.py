import asyncio
import os
import threading
import time

os.environ.setdefault("TAVILY_API_KEY", "test-tavily-key")

import pytest
from httpx import ASGITransport, AsyncClient

from backend import app as appmod
from tests.test_us2_worker import BOAT_INTAKE, FakeTavily


LANE_REPORT = {
    "differentiation": {
        "beforeOffer": "Captaining, charters, and fiberglass on one page",
        "recommendedLane": "Emergency hull-hole and gelcoat repair at Burnham Harbor",
        "whyThisWins": "Nearby shops mix unrelated offers.",
        "stopLeadingWith": ["Charters", "Captaining", "Detailing"],
        "standOutOperationally": {
            "competitorGap": "Slow callbacks",
            "yourOperationalEdge": "Same-day photo triage",
            "proofToShow": "Before/after photos",
        },
    },
    "competitors": [],
    "platforms": [],
    "handout": {
        "oneLinePositioning": "Hull-hole repair at Burnham Harbor",
        "whoItIsFor": "Boat owners with a hole or gelcoat damage",
        "searchPhrases": ["a", "b", "c", "d", "e"],
        "gbpAndHomepageBlurb": "Paste-ready blurb",
        "faqs": [{"q": "q1", "a": "a1"}, {"q": "q2", "a": "a2"}, {"q": "q3", "a": "a3"}],
        "jsonLdSchema": '{"@type":"LocalBusiness"}',
        "sevenDayActionList": [f"Day {n}" for n in range(1, 8)],
        "disclaimer": appmod.DISCLAIMER,
    },
}

ANSWERS = {"q1": "Charters, Captaining, Detailing", "q2": "Before/after photos"}


@pytest.fixture(autouse=True)
def _clean_store():
    appmod.SESSIONS.clear()
    yield
    appmod.SESSIONS.clear()


async def _create_ready_session(client: AsyncClient) -> str:
    created = await client.post("/api/sessions", json=BOAT_INTAKE)
    assert created.status_code == 200
    session_id = created.json()["sessionId"]
    await appmod.SESSIONS[session_id]["task"]
    return session_id


@pytest.mark.asyncio
async def test_complete_answers_require_q1_q2_and_500_chars(monkeypatch):
    monkeypatch.setattr(appmod, "tav", FakeTavily())
    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        session_id = await _create_ready_session(client)
        missing_q1 = await client.post(f"/api/sessions/{session_id}/complete", json={"answers": {"q2": "photos"}})
        missing_q2 = await client.post(f"/api/sessions/{session_id}/complete", json={"answers": {"q1": "Charters"}})
        empty_q1 = await client.post(f"/api/sessions/{session_id}/complete", json={"answers": {"q1": "  ", "q2": "photos"}})
        too_long = await client.post(
            f"/api/sessions/{session_id}/complete",
            json={"answers": {"q1": "x" * 501, "q2": "photos"}},
        )
        q2_long = await client.post(
            f"/api/sessions/{session_id}/complete",
            json={"answers": {"q1": "Charters", "q2": "y" * 501}},
        )
    assert missing_q1.status_code == 422
    assert missing_q2.status_code == 422
    assert empty_q1.status_code == 422
    assert too_long.status_code == 422
    assert q2_long.status_code == 422


@pytest.mark.asyncio
async def test_get_hides_report_before_synthesizing_blueprints(monkeypatch):
    monkeypatch.setattr(appmod, "tav", FakeTavily())
    lane_started = threading.Event()
    release_lane = threading.Event()

    def slow_lane(session, answers):
        lane_started.set()
        while not release_lane.is_set():
            time.sleep(0.02)
        return dict(LANE_REPORT)

    def hold_blueprints(session, answers, lane_report):
        time.sleep(0.4)
        return {"hero": {"headline": "Hull repair", "subhead": "Same-day photo triage", "primaryCta": "Send photos", "secondaryCta": "Call"}}

    def hold_ads(session, answers, lane_report):
        time.sleep(0.4)
        return {"adsBlueprint": {"googleSearch": {}}, "searchVisibility": {"reviewAsk": "Thanks for coming in."}}

    monkeypatch.setattr(appmod, "synthesize", slow_lane)
    monkeypatch.setattr(appmod, "synthesize_website", hold_blueprints)
    monkeypatch.setattr(appmod, "synthesize_ads_visibility", hold_ads)

    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        session_id = await _create_ready_session(client)
        before = (await client.get(f"/api/sessions/{session_id}")).json()
        assert before["workerStage"] == "worker_done"
        assert "report" not in before or before.get("report") in (None, {})
        assert "liveTicker" in before
        assert "evidenceByKind" in before

        complete_task = asyncio.create_task(
            client.post(f"/api/sessions/{session_id}/complete", json={"answers": ANSWERS})
        )
        await asyncio.wait_for(asyncio.to_thread(lane_started.wait, 2), 3)
        during_lane = (await client.get(f"/api/sessions/{session_id}")).json()
        assert during_lane["workerStage"] == "synthesizing_lane"
        assert "report" not in during_lane or during_lane.get("report") in (None, {})
        release_lane.set()
        response = await complete_task

    assert response.status_code == 200
    assert response.json()["report"]["differentiation"]["recommendedLane"]


@pytest.mark.asyncio
async def test_mocked_staged_synthesis_stores_lane_before_blueprints(monkeypatch):
    monkeypatch.setattr(appmod, "tav", FakeTavily())
    blueprints_started = threading.Event()
    release_blueprints = threading.Event()

    def fake_lane(session, answers):
        return dict(LANE_REPORT)

    def slow_website(session, answers, lane_report):
        blueprints_started.set()
        while not release_blueprints.is_set():
            time.sleep(0.02)
        return {"hero": {"headline": "Hull repair", "subhead": "Photo triage", "primaryCta": "Send photos", "secondaryCta": "Call"}}

    def slow_ads(session, answers, lane_report):
        while not release_blueprints.is_set():
            time.sleep(0.02)
        return {
            "adsBlueprint": {"googleSearch": {"campaignName": "Hull repair"}},
            "searchVisibility": {"reviewAsk": "Thanks for the repair."},
        }

    monkeypatch.setattr(appmod, "synthesize", fake_lane)
    monkeypatch.setattr(appmod, "synthesize_website", slow_website)
    monkeypatch.setattr(appmod, "synthesize_ads_visibility", slow_ads)

    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        session_id = await _create_ready_session(client)
        complete_task = asyncio.create_task(
            client.post(f"/api/sessions/{session_id}/complete", json={"answers": ANSWERS})
        )
        await asyncio.wait_for(asyncio.to_thread(blueprints_started.wait, 2), 3)
        payload = None
        for _ in range(50):
            payload = (await client.get(f"/api/sessions/{session_id}")).json()
            if payload["workerStage"] == "synthesizing_blueprints":
                break
            await asyncio.sleep(0.02)
        assert payload is not None
        assert payload["workerStage"] == "synthesizing_blueprints"
        assert payload["report"]["differentiation"]["recommendedLane"] == LANE_REPORT["differentiation"]["recommendedLane"]
        assert "websiteBlueprint" not in payload["report"]
        assert "adsBlueprint" not in payload["report"]
        release_blueprints.set()
        response = await complete_task
        ready = (await client.get(f"/api/sessions/{session_id}")).json()

    assert response.status_code == 200
    report = response.json()["report"]
    assert report["websiteBlueprint"]["hero"]["headline"] == "Hull repair"
    assert report["adsBlueprint"]["googleSearch"]["campaignName"] == "Hull repair"
    assert ready["workerStage"] == "report_ready"
    assert ready["report"]["searchVisibility"]["reviewAsk"] == "Thanks for the repair."


@pytest.mark.asyncio
async def test_missing_anthropic_key_returns_502_without_fake_report(monkeypatch):
    monkeypatch.setattr(appmod, "tav", FakeTavily())
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    appmod._claude = None
    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        session_id = await _create_ready_session(client)
        response = await client.post(f"/api/sessions/{session_id}/complete", json={"answers": ANSWERS})
        payload = (await client.get(f"/api/sessions/{session_id}")).json()
    assert response.status_code == 502
    assert "detail" in response.json()
    assert payload.get("report") in (None, {})
    assert "report" not in payload or payload.get("report") in (None, {})


@pytest.mark.asyncio
async def test_failed_blueprint_keeps_lane_report(monkeypatch):
    monkeypatch.setattr(appmod, "tav", FakeTavily())

    def fake_lane(session, answers):
        return dict(LANE_REPORT)

    def fail_website(session, answers, lane_report):
        raise RuntimeError("website blueprint failed")

    def ok_ads(session, answers, lane_report):
        return {
            "adsBlueprint": {"googleSearch": {"campaignName": "Hull repair"}},
            "searchVisibility": {"reviewAsk": "Thanks for the repair."},
        }

    monkeypatch.setattr(appmod, "synthesize", fake_lane)
    monkeypatch.setattr(appmod, "synthesize_website", fail_website)
    monkeypatch.setattr(appmod, "synthesize_ads_visibility", ok_ads)

    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        session_id = await _create_ready_session(client)
        response = await client.post(f"/api/sessions/{session_id}/complete", json={"answers": ANSWERS})
        payload = (await client.get(f"/api/sessions/{session_id}")).json()

    assert response.status_code == 200
    report = response.json()["report"]
    assert report["differentiation"]["recommendedLane"] == LANE_REPORT["differentiation"]["recommendedLane"]
    assert "websiteBlueprint" not in report
    assert report["adsBlueprint"]["googleSearch"]["campaignName"] == "Hull repair"
    assert payload["workerStage"] == "report_ready"
    assert "websiteBlueprint" in payload["sectionErrors"]


def test_supabase_store_stays_off_without_vercel_or_keys(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("SESSION_STORE", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    assert appmod.supa() is False
    saved = appmod.stored({"sessionId": "abc", "workerStage": "queued", "task": object(), "_complete_lock": object()})
    assert "task" not in saved["data"]
    assert "_complete_lock" not in saved["data"]
    assert saved["data"]["workerStage"] == "queued"
