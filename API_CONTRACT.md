# Stand on Biz API contract v2

This contract defines the request and report shapes. See the [README](README.md) for the product decisions behind them.

v2 replaces the v1 6-field intake with the owner flow: **location (≤3-mile radius) → main business → services offered → specialty**. It adds three blueprints to the report: website, ads, and Google + AI search.

Run: `uv run uvicorn backend.app:app --port 8787` from the repo root. The backend serves `frontend/` at `/` (same origin, no CORS) and the API under `/api`.

## Product copy rules (all surfaces)

- Recommendations are "based on what nearby competitors, public reviews and trade directories show". **Never** write "based on other clients' experience": we have no client data. Write that claim only once real outcome data exists.
- The safety line is visible on every screen and is the last line of every copy-all: `Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement.`
- No prices, budgets in dollars, ranking promises, or invented statistics in generated text.

---

## 1. `GET /api/presets`

Shared demo presets, so the frontend and backend never drift.

```json
[
  {
    "id": "boat",
    "label": "Chicago boat generalist → hull holes & gelcoat",
    "intake": {
      "businessName": "Lakefront Captain & Fiberglass",
      "websiteUrl": null,
      "location": { "area": "Burnham Harbor, South Loop, Chicago", "zip": "60605" },
      "radiusMiles": 3,
      "trade": "Boat repair and marine services",
      "services": ["Captaining", "Charters", "Fiberglass repair", "Gelcoat repair", "Detailing"],
      "specialty": "Fixing hull holes and gelcoat damage"
    }
  },
  {
    "id": "dental",
    "label": "Lincoln Park dentist → TMJ / jaw pain",
    "intake": {
      "businessName": "Lincoln Park Family Dental",
      "websiteUrl": null,
      "location": { "area": "Lincoln Park, Chicago", "zip": "60614" },
      "radiusMiles": 2,
      "trade": "General dentistry",
      "services": ["Cleanings", "Fillings", "Whitening", "Crowns", "TMJ treatment"],
      "specialty": "TMJ and jaw pain relief"
    }
  }
]
```

## 2. `POST /api/sessions`

The intake is asked one question at a time in the UI and sent once, after the last answer. Local sessions start research in a background task. With Supabase, the first poll or completion request claims the queued session and runs research.

Request `IntakeV2`, validated server-side (FastAPI/pydantic, 422 on failure):

| field | type | rule |
|---|---|---|
| `businessName` | string | 1–80 chars, trimmed |
| `websiteUrl` | string \| null | optional; must start `http://` or `https://`; ≤200 chars |
| `location.area` | string | 2–80 chars (neighborhood, street or landmark) |
| `location.zip` | string \| null | optional; `^\d{5}$` |
| `radiusMiles` | int | 1, 2 or 3 (product rule: 3 miles at most) |
| `trade` | string | 2–60 chars: the main business |
| `services` | string[] | 1–12 items, each 2–60 chars, deduped case-insensitively |
| `specialty` | string | 2–120 chars: the one thing they want to be known for |

Response `200`:
```json
{
  "sessionId": "a1b2c3d4e5f6",
  "workerStage": "scanning_competitors",
  "questions": [
    { "id": "q1", "text": "Which of your services will you stop leading with on your homepage and ads?", "chips": ["Captaining", "Charters", "Detailing"] },
    { "id": "q2", "text": "What proof can you show that nearby shops can't?", "chips": ["Before/after photos", "Same-day photo triage", "Written scope before work", "Years / licenses / insurance"] }
  ]
}
```
- `q1.chips` = the intake `services` minus anything matching `specialty`. The owner picks what to drop.
- `q2.chips` are trade-aware (boat, dental or generic), as in v1.

Response `422` (FastAPI default): `{ "detail": [ { "loc": ["body","radiusMiles"], "msg": "...", "type": "..." } ] }`. The frontend shows `msg` under the matching question.

## 3. `GET /api/sessions/{id}`, polled every 1500 ms

```json
{
  "sessionId": "a1b2c3d4e5f6",
  "workerStage": "scanning_competitors | mining_reviews | finding_platforms | worker_done | synthesizing_lane | synthesizing_blueprints | report_ready | error",
  "evidenceCount": 14,
  "evidenceByKind": { "competitor": 6, "review": 4, "platform": 4 },
  "liveTicker": [ { "label": "Fiber Glass Boat Repair chicago.com", "sourceUrl": "https://...", "kind": "competitor", "domain": "fiberglassboatrepairchicago.com" } ],
  "dynamicQ2Hint": "Nearby: Marine Gelcoat Repair; Skyway Yacht Works",
  "evidence": [ { "id": "E1", "kind": "competitor", "url": "https://...", "title": "...", "content": "..." } ],
  "report": null,
  "sectionErrors": {},
  "error": null
}
```
- `liveTicker` grows as each search returns, not after all of them finish.
- **Progressive report.** Once `synthesizing_blueprints` starts, `report` holds the lane part (`differentiation`, `competitors`, `platforms`, `handout`), so the UI can render it. `websiteBlueprint`, `adsBlueprint` and `searchVisibility` are added at `report_ready`. The UI shows a skeleton for any missing key.
- `404` means an unknown id.

## 4. `POST /api/sessions/{id}/complete`

Request: `{ "answers": { "q1": "string ≤500", "q2": "string ≤500" } }`

The server awaits the worker and then synthesizes in two stages:
1. `synthesizing_lane`: Claude call A returns `differentiation`, `competitors`, `platforms` and `handout`. Citations are filled server-side.
2. `synthesizing_blueprints`: Claude calls B (`websiteBlueprint`) and C (`adsBlueprint` + `searchVisibility`) run **in parallel**. Each receives call A's `recommendedLane` and `stopLeadingWith`, so they agree with it.

Response `200`: `{ "report": PickALaneReportV2, "sectionErrors": {} }`. Both GET and POST can include a `sectionErrors` map from missing blueprint keys to plain-language errors. On a partial success the completed sections remain available. Concurrent builds can return `409`, in which case continue polling. The call is idempotent once ready.
Response `503` indicates research is still running. Continue polling before trying completion again.

Response `502`: `{ "detail": "plain-language error" }`. A failed synthesis can be retried by calling again. Only a worker failure is final.

## 5. `PickALaneReportV2`

The server drops overlong list entries and shortens individual copy fields at word boundaries. Requested list sizes are targets and may be lower after validation.

```json
{
  "differentiation": {
    "beforeOffer": "Captaining, charters, and fiberglass on one page",
    "recommendedLane": "Emergency hull-hole and gelcoat repair at Burnham Harbor",
    "whyThisWins": "…",
    "stopLeadingWith": ["Charters", "Captaining", "Detailing"],
    "standOutOperationally": { "competitorGap": "…", "yourOperationalEdge": "…", "proofToShow": "…" }
  },
  "competitors": [
    { "name": "Marine Gelcoat Repair", "area": "Chicago", "leadsWith": "…", "gapOrReviewSignal": "…",
      "tag": "Generalist Blur | Review Friction | Direct Peer",
      "sourceTitle": "…", "sourceUrl": "https://…", "verbatimSnippet": "exact Tavily substring ≤280" }
  ],
  "platforms": [
    { "name": "Google Business Profile", "whyItMatters": "…", "whatToPublish": "…",
      "sourceTitle": "…", "sourceUrl": "https://…", "verbatimSnippet": "…" }
  ],
  "handout": {
    "oneLinePositioning": "…", "whoItIsFor": "…",
    "searchPhrases": ["×5"], "gbpAndHomepageBlurb": "…",
    "faqs": [ { "q": "…", "a": "…" } ],
    "jsonLdSchema": "{ pretty JSON string, schema.org LocalBusiness, must JSON.parse }",
    "sevenDayActionList": ["Day 1: …", "… ×7"],
    "disclaimer": "<safety line, set by server>"
  },
  "websiteBlueprint": {
    "hero": { "headline": "≤70 ✂", "subhead": "≤160 ✂", "primaryCta": "≤25 ✂", "secondaryCta": "≤25 ✂" },
    "sections": [
      { "id": "proof", "title": "≤60", "purpose": "why this section exists, one line", "copy": "paste-ready, ≤600" }
    ],
    "servicePages": [ { "slug": "hull-hole-repair", "title": "…", "targetPhrase": "one of handout.searchPhrases", "outline": ["H2 …", "H2 …"] } ],
    "trustSignals": ["Before/after photo grid labeled by harbor", "…"],
    "removeFromHomepage": ["Charter booking widget", "…"],
    "navigation": ["Hull & gelcoat repair", "Photo triage", "Our work", "Contact"]
  },
  "adsBlueprint": {
    "googleSearch": {
      "campaignName": "Hull & gelcoat repair, 3 mi",
      "geoTarget": "3-mile radius around 60605",
      "keywords": [ { "phrase": "fiberglass hull repair chicago", "match": "phrase | exact" } ],
      "negativeKeywords": ["charter", "rental", "diy", "jobs"],
      "headlines": ["≤30 chars ✂, 5–10 items"],
      "descriptions": ["≤90 chars ✂, 2–4 items"],
      "landingPage": "/hull-hole-repair"
    },
    "meta": {
      "audience": "plain-language targeting description",
      "geoRadiusMiles": 3,
      "primaryText": "≤125 ✂",
      "headline": "≤40 ✂",
      "creativeIdea": "what the image or video shows",
      "cta": "Send Message | Call Now | Learn More | Get Quote"
    },
    "testPlan": ["Week 1: …", "Week 2: …"]
  },
  "searchVisibility": {
    "googleBusinessProfile": {
      "primaryCategory": "Boat repair shop",
      "secondaryCategories": ["…"],
      "description": "≤750 ✂",
      "services": ["…"],
      "postIdeas": ["…×3"]
    },
    "aiSearchAnswers": [
      { "question": "Who fixes a hole in a fiberglass boat hull near Burnham Harbor?", "answer": "≤320, written to be quoted verbatim by AI search" }
    ],
    "reviewAsk": "one paste-ready text the owner sends after a job, nudging specialty keywords",
    "citationsToEarn": [ { "name": "BoatPlanet Chicago", "why": "…", "sourceUrl": "https://… (platform evidence only)" } ]
  }
}
```

**Citation rule (unchanged).** Claude never writes URLs or quotes. Items return `evidenceId`. The backend fills `sourceUrl`, `sourceTitle` and `verbatimSnippet` from Tavily evidence and drops unknown or wrong-kind ids. `competitors` may cite `competitor` or `review` evidence. `platforms` and `searchVisibility.citationsToEarn` may cite only `platform` evidence.

## 6. Fallback snapshots

`?fallback=demo` loads `frontend/fallback-demo.json` and `?fallback=dental` loads `frontend/fallback-dental.json`. Each is a full v2 report captured from a real live run and never hand-written. These pages make no API calls.
