import os

os.environ.setdefault("TAVILY_API_KEY", "test-tavily-key")

import pytest
from httpx import ASGITransport, AsyncClient

from backend import app as appmod


BOAT_INTAKE = {
    "businessName": "Lakefront Captain & Fiberglass",
    "websiteUrl": None,
    "location": {"area": "Burnham Harbor, South Loop, Chicago", "zip": "60605"},
    "radiusMiles": 3,
    "trade": "Boat repair and marine services",
    "services": ["Captaining", "Charters", "Fiberglass repair", "Gelcoat repair", "Detailing"],
    "specialty": "Fixing hull holes and gelcoat damage",
}


class FakeTavily:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.search_queries: list[str] = []
        self.extract_urls: list[str] = []

    def search(self, query: str, **kwargs):
        self.search_queries.append(query)
        if self.fail:
            raise RuntimeError("tavily unavailable")
        domains = kwargs.get("include_domains") or []
        if "support.google.com" in domains:
            results = [
                {"title": "Choose a primary category", "url": "https://support.google.com/business/answer/7249669", "content": "Pick the category that best matches the business."},
            ]
        elif any(d in domains for d in ("yelp.com", "reddit.com", "thehulltruth.com")):
            results = [
                {"title": "Yelp boat repair complaints", "url": "https://www.yelp.com/biz/chicago-boat-repair", "content": "Slow callbacks and long haul-out waits."},
                {"title": "Reddit marina wait thread", "url": "https://www.reddit.com/r/chicago/comments/boat-wait", "content": "Three week wait for gelcoat repair."},
            ]
        elif any(d in domains for d in ("boatplanet.com", "marinas.com")):
            results = [
                {"title": "Boat Planet Chicago", "url": "https://www.boatplanet.com/chicago-repair", "content": "Directory of Chicago boat repair shops."},
                {"title": "Marinas.com Burnham", "url": "https://marinas.com/view/burnham", "content": "Harbor vendor listings."},
            ]
        else:
            results = [
                {"title": "Burnham Marine", "url": "https://burnham-marine.example/shop", "content": "Captaining, charters, and fiberglass repair."},
                {"title": "Harbor Gelcoat", "url": "https://harbor-gelcoat.example/shop", "content": "Mobile gelcoat and hull repair."},
                {"title": "South Loop Fiberglass", "url": "https://southloop-fiberglass.example/shop", "content": "Hull holes and gelcoat at the slip."},
                {"title": "insecure result", "url": "http://example.com/insecure", "content": "should be dropped"},
                {"title": "google serp", "url": "https://www.google.com/search?q=boat+repair", "content": "should be dropped"},
                {"title": "Yelp should not count as competitor", "url": "https://www.yelp.com/search?find_desc=boat", "content": "directory page"},
            ]
        return {"results": results}

    def extract(self, urls: list[str], **kwargs):
        self.extract_urls = urls
        return {"results": [{"url": url, "raw_content": "Full-service marina, storage, charters, general repair."} for url in urls]}


@pytest.fixture(autouse=True)
def _clean_store():
    appmod.SESSIONS.clear()
    yield
    appmod.SESSIONS.clear()


async def wait_for_worker(session_id: str) -> dict:
    session = appmod.SESSIONS[session_id]
    await session["task"]
    return session


@pytest.mark.asyncio
async def test_worker_collects_https_evidence_and_ticker(monkeypatch):
    fake = FakeTavily()
    monkeypatch.setattr(appmod, "tav", fake)
    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post("/api/sessions", json=BOAT_INTAKE)
        assert created.status_code == 200
        body = created.json()
        assert body["workerStage"] == "scanning_competitors"
        assert body["questions"][0]["id"] == "q1"
        session_id = body["sessionId"]
        await wait_for_worker(session_id)
        payload = (await client.get(f"/api/sessions/{session_id}")).json()

    assert payload["workerStage"] == "worker_done"
    assert payload["evidenceCount"] >= 3
    assert payload["liveTicker"]
    assert payload["dynamicQ2Hint"]
    assert len(fake.search_queries) >= 3
    assert fake.extract_urls[:3] == [
        "https://burnham-marine.example/shop",
        "https://harbor-gelcoat.example/shop",
        "https://southloop-fiberglass.example/shop",
    ]
    for item in payload["liveTicker"]:
        assert item["sourceUrl"].startswith("https://")
        assert "google.com/search" not in item["sourceUrl"]
    for item in payload["evidence"]:
        assert item["url"].startswith("https://")
        assert item["content"]


@pytest.mark.asyncio
async def test_worker_failure_sets_error_stage(monkeypatch):
    monkeypatch.setattr(appmod, "tav", FakeTavily(fail=True))
    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post("/api/sessions", json=BOAT_INTAKE)
        session_id = created.json()["sessionId"]
        await wait_for_worker(session_id)
        payload = (await client.get(f"/api/sessions/{session_id}")).json()

    assert payload["workerStage"] == "error"
    assert "tavily unavailable" in payload["error"]


@pytest.mark.asyncio
async def test_unknown_session_is_404():
    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/sessions/missing")
    assert response.status_code == 404


def test_cited_https_rejects_insecure_and_google_serp():
    assert appmod.cited_https("https://example.com/shop")
    assert appmod.cited_https("https://support.google.com/business/answer/7249669")
    assert not appmod.cited_https("http://example.com/shop")
    assert not appmod.cited_https("https://www.google.com/search?q=boat")
    assert not appmod.cited_https("https://www.google.com/maps/search/boat+repair")
    appmod._selfcheck()
