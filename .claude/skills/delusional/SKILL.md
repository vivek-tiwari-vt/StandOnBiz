---
name: delusional
description: Lauren Tan inspired prompt amplifier + autonomous end-to-end hackathon orchestrator. Researches live web sources with Tavily, creates full docs/ roadmap & specs, generates tracer-bullet GitHub issues, and builds/verifies each phase with ponytail, graphify, and rtk while briefing the human clearly.
---

# /delusional — Extreme-Goal Amplifier & Autonomous Engineering Orchestrator

When invoked with `/delusional [challenge + chosen local problem]`, execute this workflow in strict order. Do NOT write application code until Stages 1–4 complete.

---

## Stage 1: Live Scouting & Feasibility Research (No Guessing)
1. If the repo already has source files, run `/graphify .` (or inspect `graphify-out/GRAPH_REPORT.md`) to map existing assets cleanly.
2. Use **Tavily MCP** (`search`, `map`, `extract`, or `crawl`) right now to probe **3–5 real live Chicago web URLs** relevant to the problem:
   - Confirm which public pages are cleanly extractable vs. gated behind logins/CAPTCHAs.
   - Save 2–3 real extracted sample payloads into `tests/fixtures/live_samples/` so schemas and tests use authentic live web structure from minute one.
   - Identify the exact gap where a static LLM fails (stale schedules, changing municipal rules, scattered multi-page forms, live alerts) and where Tavily + deterministic code wins.

---

## Stage 2: Lauren Tan's 4-Question Delusional Amplification
Before writing specs, answer these four questions explicitly in your planning synthesis:
1. **The Tame Ceiling:** What ordinary "chat-with-search wrapper" will most hackathon teams build for this prompt?
2. **The 10x Delusional Lever:** How do we escalate one decisive axis by an order of magnitude without bloating scope? (e.g., *strict structural citation enforcement + multi-page Tavily `map`/`extract` synthesis + deterministic math/rule engine + interactive spatial/visual UI + built-in ground-truth eval dashboard*).
3. **The Hard Invariants:** What must hold across every commit?
   - No uncited factual claims in UI output (enforced by typed schema).
   - No LLM-guessed math/thresholds (all quantitative logic in tested deterministic code).
   - Graceful fallback to clearly badged real captured snapshots if live venue Wi-Fi drops during stage demo.
4. **The Independent Proof Bar (Scorer):** What automated script (`npm test` / `pytest` + `scripts/run_evals.*`) objectively measures whether we hit the bar against 5 real Chicago test cases?

---

## Stage 3: Generate Complete `docs/` Engineering & Product Suite
Create the `docs/` directory with six concise, zero-fluff files (apply `/unslop` standards while authoring):
1. **`docs/PRD.md`**
   - Specific named Chicago user & acute workflow pain (*"takes hours/days today, takes seconds here"*).
   - The 10-second visual demo hook ("easier to demo than to explain").
   - Explicit Non-Goals (what we refuse to build before 4:00 PM CST).
2. **`docs/GLOSSARY.md`** (Matt Pocock Ubiquitous Language)
   - Canonical names and exact TypeScript/Python shapes for every core domain entity (including `SourceEvidence`, `VerificationResult`, `EvalCase`) + banned synonym terms so subagents stay aligned.
3. **`docs/ARCHITECTURE.md`** (via `/poteto-architect` principles)
   - Exact Tavily tool pipeline (e.g., `map` -> `extract` -> boundary parser -> deterministic engine -> Claude structured synthesis -> visual UI).
   - Inverted Trust Pyramid table: which invariants are enforced by types, boundary validators, deterministic functions, and runtime tests.
   - Clean directory boundaries (`src/lib/tavily`, `src/domain/engine`, `src/components`, `tests/`).
4. **`docs/ROADMAP.md`**
   - Break the build into **5 Phases**, each containing concrete vertical-slice tasks and **executable Acceptance Criteria**:
     - **Phase 0:** Project Skeleton, Strict Boundary Schemas, & Automated Scorer/Eval Harness ("eval is the first commit").
     - **Phase 1:** Tracer-Bullet Vertical Slice (1 real Chicago query flowing live through Tavily -> Deterministic Engine -> Cited Visual UI).
     - **Phase 2:** Multi-Tool Tavily Depth (`map`/`crawl`/`extract` orchestration, contradiction/uncertainty flagging, real snapshot cache toggle).
     - **Phase 3:** High-Impact Visual Surface + Clickable Source Evidence Drawer + Live Eval Score Tab.
     - **Phase 4:** Full Repo Audit (`/ponytail-audit` / review, `/verify-proof`, `/unslop`) + 2.5-Minute Recorded Demo Script (`docs/DEMO_SCRIPT.md`).
5. **`docs/EVALS.md`**
   - 5 concrete, real-world Chicago ground-truth test cases with expected deterministic outputs and source-citation assertions.
6. **`docs/DECISIONS.md`**
   - Plain-English architecture log and open one-way-door choices for the human.

---

## Stage 4: Plain-English Human Briefing & High-Leverage Decision Gate
Pause ONCE here and present to the human:
1. **How Everything Works (Plain English, 6–8 bullets):** Explain the live Chicago sources scouted, what Tavily extracts, what deterministic code computes, and what the visual UI shows judges in 10 seconds.
2. **Top Decisions Needed (Max 3 One-Way Doors):** Ask at most 3 high-impact product/UX questions, each with a clear **Recommended Default**.
3. Tell the human: *"Reply with your tweaks or say `go` to accept defaults—I will create all GitHub Issues and execute Phases 0–4 autonomously."*

*(Override: If the human's initial prompt explicitly includes `"run autonomous"` or `"use defaults"`, log recommended defaults in `docs/DECISIONS.md` and proceed directly to Stage 5 without pausing.)*

---

## Stage 5: Create Tracer-Bullet GitHub Issues (`/issues-engine`)
Invoke `/issues-engine` rules:
- Check `git remote -v` and `gh auth status`. If no GitHub remote exists yet and `gh` is authenticated, initialize or ask once for the desired repo name/visibility if ambiguous.
- Create labels (`phase-0` through `phase-4`, `vertical-slice`, `verification`) and create every roadmap deliverable as a numbered **GitHub Issue** via `gh issue create`, complete with:
  - User/System Value
  - Exact files/boundaries touched
  - `Blocked by: #<issue>` dependency edges
  - Executable Acceptance Criteria & Exact Verification Command

---

## Stage 6: Autonomous Execution Loop (`ponytail` + `graphify` + `verify-proof` + `unslop`)
Work through open GitHub Issues in topological order until Phase 4 is complete:
1. **Activate `/ponytail full` discipline** before coding each issue: minimal necessary code, stdlib-first, strict boundary validation, tests for risky/deterministic logic.
2. **Implement the issue cleanly** following `/poteto-architect` boundary rules (no mock slop inside `src/`).
3. **Verify against the real artifact (`/verify-proof`):** Run unit/integration tests, hit the actual endpoint or UI check, and verify all metrics against `docs/EVALS.md`.
4. **Review & Deslop:** Review the diff for dead code/shortcuts and apply `/unslop` on user-facing strings and docs.
5. **Commit & Close Issue with Proof:** Commit atomically referencing `Fixes #<id>`, and close the GitHub issue (`gh issue close <id> --comment "..."`) posting actual measured test/eval output and any `shortcut:` notes.
6. **Refresh Knowledge Graph & Brief Human at Phase Boundaries:** At the end of each Phase:
   - Run `/graphify .` so `graphify-out/` stays current.
   - Give the human a concise **Phase Briefing** (how the new pieces work, current eval score, how to preview locally right now, and ask a question only if a true product fork appeared—otherwise advance directly into the next phase).
