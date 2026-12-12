---
name: issues-engine
description: Matt Pocock's tracer-bullet GitHub Issue decomposition (to-tickets + implement-spec) combined with Lauren Tan's Sequence Work into Verifiable Units.
---

# /issues-engine — Tracer-Bullet GitHub Issue DAG & Runner

Use `gh` CLI to manage the engineering roadmap as verifiable vertical slices:

## 1. Issue Decomposition Rules (Tracer Bullets, Not Horizontal Layers)
- Avoid horizontal tickets like `"Build all Tavily API wrappers"` or `"Build frontend components"`.
- Prefer vertical slices like `"Slice 1: Live Tavily extract + fee calculator + cited result card for Chicago Express Building Permit"`.
- Keep total issues tight and high-signal for a 4.5-hour sprint (**8 to 12 issues total across Phases 0–4**).
- Every GitHub Issue body created via `gh issue create` must follow this template:

````markdown
## Goal
[1-2 sentences on user-visible or verification capability unlocked]

## Dependencies
- Blocked by: #[id] (or None)

## Scope & Boundaries
- Files/modules: `[paths]`
- Tavily / Deterministic touchpoints: `[exact tools & pure functions]`

## Acceptance Criteria
- [ ] Criterion 1 (observable behavior, not internal implementation)
- [ ] Criterion 2 (citation traceability / deterministic test)
- [ ] Zero unslop / ponytail violations

## Verification Command
`[exact command to prove completion, e.g., npm test && npm run eval:smoke]`
````

## 2. Issue Execution Lifecycle
1. Pick the lowest-numbered open issue whose `Blocked by` dependencies are closed (`gh issue list --state open`).
2. Implement with `/ponytail full` + `/poteto-architect`, verify via `/verify-proof`, clean via `/unslop`.
3. Commit with `feat(phase-X): <summary> (#<id>)`.
4. Close on GitHub with real verification output:
   `gh issue close <id> --comment "Verified: <exact test/eval output>. Key files: <paths>. Shortcuts logged: <none or list>."`
