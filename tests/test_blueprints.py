import asyncio
import json
import os
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("TAVILY_API_KEY", "test-tavily-key")

from backend import app as appmod
from tests.test_us3_research import ANSWERS


def test_missing_anthropic_key_fails_server_startup(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"), TestClient(appmod.app):
        pass


@pytest.mark.parametrize("truncated", [False, True])
async def test_strict_tools_parallel_blueprints_and_repeat_complete(monkeypatch, truncated):
    fixture = Path(__file__).resolve().parents[1] / "frontend" / "fallback-demo.json"
    report = json.loads(fixture.read_text())
    site = report.pop("websiteBlueprint")
    ads, visibility = report.pop("adsBlueprint"), report.pop("searchVisibility")
    evidence = [
        {"id": "E1", "kind": "competitor", "url": "https://shop.example", "title": "Shop", "content": "Repair"},
        {"id": "E2", "kind": "platform", "url": "https://directory.example", "title": "Directory", "content": "Local shops"},
    ]
    report["competitors"] = [{"name": "Shop", "evidenceId": "E1"}]
    report["platforms"] = [{"name": "Directory", "evidenceId": "E2"}]
    visibility["citationsToEarn"] = [
        {"name": "Directory", "evidenceId": "E2"},
        {"name": "Wrong kind", "evidenceId": "E1"},
    ]
    payloads = {
        "submit_report": report,
        "submit_website_blueprint": site,
        "submit_ads_and_visibility": {"adsBlueprint": ads, "searchVisibility": visibility},
    }
    calls = []
    parallel = Barrier(2, timeout=3)

    def create(**request):
        tool, = request["tools"]
        name = tool["name"]
        calls.append(name)
        assert request["max_tokens"] == 16000 and request["thinking"] == {"type": "between_tools"}
        assert "tool_choice" not in request and tool["strict"]
        assert "maxItems" not in json.dumps(tool)
        if name != "submit_report":
            parallel.wait()
            prompt = request["messages"][0]["content"]
            assert report["differentiation"]["recommendedLane"] in prompt
            assert json.dumps(report["differentiation"]["stopLeadingWith"]) in prompt
            assert "https://directory.example" in prompt
        return SimpleNamespace(
            content=[SimpleNamespace(type="tool_use", input=payloads[name])],
            stop_reason="max_tokens" if truncated and name == "submit_ads_and_visibility" else "tool_use",
            usage=SimpleNamespace(output_tokens=900),
        )

    def client(*, max_retries):
        assert max_retries == 0
        return SimpleNamespace(messages=SimpleNamespace(create=create))

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-only")
    monkeypatch.delenv("SESSION_STORE", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(appmod, "Anthropic", client)
    monkeypatch.setattr(appmod, "_claude", None)
    session = {
        "sessionId": "local", "workerStage": "worker_done", "business": appmod.PRESETS[1]["intake"],
        "report": None, "evidence": evidence, "evidenceByKind": appmod.evidence_by_kind(evidence),
        "evidenceCount": len(evidence), "liveTicker": [],
    }
    monkeypatch.setitem(appmod.SESSIONS, "local", session)
    body = appmod.Complete(answers=ANSWERS)
    first, second = await asyncio.gather(appmod.complete("local", body), appmod.complete("local", body))
    assert first == second
    assert sorted(calls) == sorted(payloads)
    assert first["report"]["websiteBlueprint"] == site
    assert first["report"]["competitors"][0]["sourceUrl"] == evidence[0]["url"]
    state = await appmod.read_session("local")
    assert state["workerStage"] == "report_ready"
    if truncated:
        assert "adsBlueprint" not in first["report"] and "searchVisibility" not in first["report"]
        assert set(first["sectionErrors"]) == {"adsBlueprint", "searchVisibility"}
        assert first["sectionErrors"] == state["sectionErrors"]
        assert "ran out of output tokens" in first["sectionErrors"]["adsBlueprint"]
    else:
        assert first["sectionErrors"] == {}
        actual = first["report"]["adsBlueprint"]
        assert actual["googleSearch"]["geoTarget"] == "2-mile radius around 60614"
        assert actual["meta"]["geoRadiusMiles"] == 2
        citations = first["report"]["searchVisibility"]["citationsToEarn"]
        assert [item["sourceUrl"] for item in citations] == ["https://directory.example"]


def test_missing_supabase_credentials_do_not_fall_back_to_memory(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="SUPABASE_URL"):
        appmod.supa()


def test_provider_error_details_are_private():
    assert "internal" not in appmod.explain(RuntimeError("internal provider response"))


async def test_dental_fallback_only_runs_for_trade_directories(monkeypatch):
    from tests.test_us2_worker import FakeTavily

    fake = FakeTavily()
    monkeypatch.setattr(appmod, "tav", fake)
    intake = appmod.PRESETS[1]["intake"]
    session = {"business": intake, "liveTicker": []}
    await appmod.worker(session)
    assert session["workerStage"] == "worker_done"
    assert fake.search_queries.count(f"{intake['specialty']} {intake['location']['area']} Chicago") == 1


def test_platform_advice_does_not_count_the_same_source_as_multiple_listings():
    evidence = [{"id": "E1", "kind": "platform", "url": "https://list.example", "title": "Directory", "content": "Local listings"}]
    advice = [{"name": name, "evidenceId": "E1"} for name in ("Directory", "Directory categories")]
    rows = appmod.cite(advice, evidence, {"platform"})
    assert [row["name"] for row in rows] == ["Directory"]
