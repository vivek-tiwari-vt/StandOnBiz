import os
import time

os.environ.setdefault("TAVILY_API_KEY", "test-tavily-key")

import pytest
from httpx import ASGITransport, AsyncClient

from backend import app as appmod


BOAT = appmod.PRESETS[0]["intake"]


@pytest.fixture(autouse=True)
def _clean_store():
    appmod.SESSIONS.clear()
    yield
    appmod.SESSIONS.clear()


@pytest.mark.asyncio
async def test_presets_and_session_contract(monkeypatch):
    monkeypatch.setattr(appmod, "tav", type("T", (), {
        "search": lambda self, query, **kwargs: {"results": []},
        "extract": lambda self, urls, **kwargs: {"results": []},
    })())
    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        presets = await client.get("/api/presets")
        assert presets.status_code == 200
        body = presets.json()
        assert [row["id"] for row in body] == ["boat", "dental"]
        t0 = time.perf_counter()
        created = await client.post("/api/sessions", json=BOAT)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert created.status_code == 200
        payload = created.json()
        assert payload["workerStage"] == "scanning_competitors"
        assert payload["questions"][0]["id"] == "q1"
        assert "Captaining" in payload["questions"][0]["chips"]
        assert elapsed_ms < 300


@pytest.mark.asyncio
async def test_invalid_radius_and_services_are_422():
    transport = ASGITransport(app=appmod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        bad_radius = await client.post("/api/sessions", json={**BOAT, "radiusMiles": 4})
        empty = await client.post("/api/sessions", json={**BOAT, "services": []})
    assert bad_radius.status_code == 422
    assert empty.status_code == 422
    assert any("radiusMiles" in item.get("loc", []) for item in bad_radius.json()["detail"])
    assert any("services" in item.get("loc", []) for item in empty.json()["detail"])


def test_selfcheck_includes_intake_rules():
    appmod._selfcheck()
