# Pick a Lane — LOCKED CONTRACT (both workers build to this exactly)

Worktree: /Users/vivektiwari-nexus3/claudeXtavily/.claude/worktrees/pick-a-lane-mvp-31b487
PRD (reference only, not in worktree): /Users/vivektiwari-nexus3/claudeXtavily/prd_pick_a_lane_3pm_sprint_edition.md
Run: `uv run uvicorn backend.app:app --port 8787` from worktree root (or `uv run backend/app.py`). Backend serves frontend/ statically at `/` (same origin, no CORS). API under `/api`.

## POST /api/sessions   (<300ms, kicks off background Tavily worker)
Request:  { businessName, trade, chicagoArea, currentOffer, pain, suspectedSpecialty }   (all strings)
Response: { sessionId, workerStage: "scanning_competitors", questions: [ {id:"q1", text, chips:[str,...]}, {id:"q2", text, chips:[str,...]} ] }
Questions are deterministic, trade-aware (keyword match on trade/specialty; boat/marine, dental, generic fallback). No LLM call here.
  q1 = Focus & sacrifice: which broad services stop leading on page one + emergency/same-week vs scheduled.
  q2 = Proof & edge vs competitors: what proof can you show (before/after photos, same-day triage, upfront flat-rate scope, years/licenses).

## GET /api/sessions/{id}   (frontend polls every 1500ms)
Response: {
  sessionId,
  workerStage: "scanning_competitors" | "mining_reviews" | "finding_platforms" | "worker_done" | "synthesizing" | "report_ready" | "error",
  evidenceCount: number,
  liveTicker: [ { label, sourceUrl, kind: "competitor"|"review"|"platform" } ],   // appended as EACH search returns
  dynamicQ2Hint?: string,       // e.g. "Nearby shops: X mixes charters + repair" once competitor results land
  report?: PickALaneReport,     // present when workerStage == "report_ready"
  error?: string
}
404 if unknown id.

## POST /api/sessions/{id}/complete
Request:  { answers: { q1: string, q2: string } }
Action: await background worker, set stage "synthesizing", ONE Claude call (forced tool_use, input_schema = report shape), set stage "report_ready".
Response: { report: PickALaneReport }   (frontend should also tolerate falling back to polling GET if this request is slow)

## PickALaneReport
{
  "differentiation": {
    "beforeOffer": str, "recommendedLane": str, "whyThisWins": str,
    "stopLeadingWith": [str],
    "standOutOperationally": { "competitorGap": str, "yourOperationalEdge": str, "proofToShow": str }
  },
  "competitors": [ { "name", "area", "leadsWith", "gapOrReviewSignal",
                     "tag": "Generalist Blur" | "Review Friction" | "Direct Peer",
                     "sourceTitle", "sourceUrl", "verbatimSnippet" } ],          // 3-6 items
  "platforms":   [ { "name", "whyItMatters", "whatToPublish",
                     "sourceTitle", "sourceUrl", "verbatimSnippet" } ],          // 3-5 items
  "handout": {
    "oneLinePositioning": str, "whoItIsFor": str,
    "searchPhrases": [str x5], "gbpAndHomepageBlurb": str,
    "faqs": [ {"q","a"} x3 ], "jsonLdSchema": str (pretty JSON string of schema.org LocalBusiness),
    "sevenDayActionList": [str x7], "disclaimer": str
  }
}
CITATION RULE: sourceUrl / sourceTitle / verbatimSnippet are filled by the BACKEND from Tavily results (Claude returns an evidenceId per item; unknown ids are dropped). verbatimSnippet is an exact substring of Tavily content (<=280 chars). Every sourceUrl is https and came from Tavily.

DISCLAIMER (exact, frontend constant always visible + backend overwrites handout.disclaimer):
"Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement."

## Presets (frontend buttons, fictional business names)
Boat (primary): businessName "Lakefront Captain & Fiberglass", trade "Marine services / boat repair", chicagoArea "Burnham Harbor, South Loop", currentOffer "Captaining, charters, and fiberglass", pain "Ads for charters bring low-margin tire-kickers; repair calls are the profitable ones", suspectedSpecialty "Fixing hull holes and gelcoat"
Dentist (backup): businessName "Lincoln Park Family Dental", trade "General dentist", chicagoArea "Lincoln Park", currentOffer "Cleanings, fillings, whitening, crowns", pain "Competing on cleanings with every chain office on Clark St", suspectedSpecialty "TMJ / jaw pain relief"
