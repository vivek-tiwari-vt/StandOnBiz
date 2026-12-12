---
name: verify-proof
description: Lauren Tan's Prove It Works + Explain the Number verification harness. Prevents self-reported agent victory by testing the real running artifact and auditing every metric.
---

# /verify-proof — Runtime Verification & "Explain the Number" Gate

Do not declare a task, GitHub issue, or phase complete until every step below passes:

1. **Verify the Real Artifact (Not a Proxy):**
   - Typecheck + build passing is necessary, not sufficient.
   - Execute the real test suite AND verify the running server/API/UI against real input (and against the 5 cases in `docs/EVALS.md` once Phase 1+ is live).
   - Confirm that every rendered claim includes a non-empty, clickable `sourceUrl` and `verbatimQuote` originating from an actual Tavily payload (or clearly badged captured live fixture in offline fallback mode).

2. **Explain the Number:**
   - Before reporting any metric in the UI, `EVALS.md`, or GitHub issue closeout (e.g., `"4/5 cases passed"`, `"fee saved: $450"`, `"latency: 1.8s"`):
     - State the exact numerator, denominator, and formula.
     - Check whether caching, empty inputs, or skipped assertions artificially inflated the score.
     - Explicitly report **what failed or remains unverified** alongside what passed (epistemic honesty is prized by Anthropic judges).

3. **Epistemic Honesty Check:**
   - Test at least one adversarial or ambiguous query where live sources conflict or lack official data. Verify the app surfaces `"Conflicting / Missing Official Source"` rather than fabricating an answer.
