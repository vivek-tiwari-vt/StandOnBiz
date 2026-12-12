import json
import os

os.environ.setdefault("TAVILY_API_KEY", "test-tavily-key")

from backend import app as appmod


EVIDENCE = [
    {
        "id": "E1",
        "kind": "competitor",
        "url": "https://harbor-gelcoat.example/shop",
        "title": "Harbor Gelcoat",
        "content": "Mobile gelcoat and hull repair at the slip. Same-week structural work for Chicago harbors.",
    },
    {
        "id": "E2",
        "kind": "review",
        "url": "https://www.yelp.com/biz/chicago-boat-repair",
        "title": "Yelp boat repair complaints",
        "content": "Slow callbacks and long haul-out waits after the estimate.",
    },
    {
        "id": "E3",
        "kind": "platform",
        "url": "https://boatplanet.com/il/chicago/boatyard",
        "title": "BoatPlanet Chicago",
        "content": "Directory of Chicago boatyards with mixed service tags for engines, storage, and fiberglass.",
    },
]


def test_wrong_kind_citation_is_dropped():
    competitors = appmod.cite(
        [
            {"name": "Harbor Gelcoat", "evidenceId": "E1"},
            {"name": "Yelp is review, allowed for competitors", "evidenceId": "E2"},
            {"name": "Directory is the wrong kind", "evidenceId": "E3"},
            {"name": "Unknown id", "evidenceId": "E9"},
        ],
        EVIDENCE,
        {"competitor", "review"},
    )
    assert [row["name"] for row in competitors] == [
        "Harbor Gelcoat",
        "Yelp is review, allowed for competitors",
    ]
    platforms = appmod.cite(
        [
            {"name": "BoatPlanet", "evidenceId": "E3"},
            {"name": "Competitor page is the wrong kind", "evidenceId": "E1"},
            {"name": "Review is the wrong kind", "evidenceId": "E2"},
        ],
        EVIDENCE,
        {"platform"},
    )
    assert [row["name"] for row in platforms] == ["BoatPlanet"]


def test_verbatim_snippet_is_exact_substring():
    long_content = ("Hull hole repair at Burnham Harbor. " * 20).strip()
    evidence = [{
        "id": "E1",
        "kind": "competitor",
        "url": "https://harbor-gelcoat.example/shop",
        "title": "Harbor Gelcoat",
        "content": long_content,
    }]
    cited = appmod.cite([{"name": "Harbor Gelcoat", "evidenceId": "E1"}], evidence, {"competitor", "review"})
    snippet = cited[0]["verbatimSnippet"]
    assert snippet
    assert snippet in long_content
    assert len(snippet) <= 280
    assert cited[0]["sourceUrl"].startswith("https://")
    short = appmod.cite(
        [{"name": "Yelp", "evidenceId": "E2"}],
        EVIDENCE,
        {"competitor", "review"},
    )
    assert short[0]["verbatimSnippet"] in EVIDENCE[1]["content"]


def test_invalid_jsonld_falls_back_to_local_business():
    intake = {
        "businessName": "Lakefront Captain & Fiberglass",
        "websiteUrl": "https://example.com/lakefront",
        "location": {"area": "Burnham Harbor, South Loop, Chicago", "zip": "60605"},
    }
    handout = {"jsonLdSchema": "{not valid json", "disclaimer": "model line"}
    appmod.ensure_jsonld_schema(handout, intake)
    parsed = json.loads(handout["jsonLdSchema"])
    assert parsed["@type"] == "LocalBusiness"
    assert parsed["name"] == intake["businessName"]
    served = parsed["areaServed"]
    served_text = served if isinstance(served, str) else " ".join(str(part) for part in served)
    assert intake["location"]["area"] in served_text
    assert intake["location"]["zip"] in served_text
    assert parsed["url"] == intake["websiteUrl"]

    kept = {"jsonLdSchema": '{"@context":"https://schema.org","@type":"LocalBusiness","name":"Keep me"}'}
    appmod.ensure_jsonld_schema(kept, intake)
    assert json.loads(kept["jsonLdSchema"])["name"] == "Keep me"

    no_site = {**intake, "websiteUrl": None}
    missing = {"jsonLdSchema": None}
    appmod.ensure_jsonld_schema(missing, no_site)
    rebuilt = json.loads(missing["jsonLdSchema"])
    assert "url" not in rebuilt

    finalized = appmod.finalize_lane_report(
        {
            "competitors": [
                {"name": "wrong kind", "evidenceId": "E3"},
                {"name": "kept", "evidenceId": "E1"},
            ],
            "platforms": [{"name": "BoatPlanet", "evidenceId": "E3"}],
            "handout": {
                "jsonLdSchema": "broken",
                "disclaimer": "ignore",
                "oneLinePositioning": "Repair lane (E1)",
            },
        },
        {"evidence": EVIDENCE, "business": intake},
    )
    assert [row["name"] for row in finalized["competitors"]] == ["kept"]
    assert finalized["competitors"][0]["verbatimSnippet"] in EVIDENCE[0]["content"]
    assert finalized["platforms"][0]["verbatimSnippet"] in EVIDENCE[2]["content"]
    assert finalized["handout"]["disclaimer"] == appmod.DISCLAIMER
    assert "E1" not in finalized["handout"]["oneLinePositioning"]
    json.loads(finalized["handout"]["jsonLdSchema"])


def test_selfcheck_covers_issue_4_rules():
    appmod._selfcheck()
