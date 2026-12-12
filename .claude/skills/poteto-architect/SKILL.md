---
name: poteto-architect
description: Lauren Tan's (@poteto) pstack architectural rigor—Inverted Trust Pyramid, strict boundary parsing, state machines over scattered booleans, and the Codebase Garden rule.
---

# /poteto-architect — High-Trust Code & Boundary Architecture

Apply these rules whenever designing modules, schemas, or refactoring code:

1. **Model the Domain Explicitly:**
   - Replace scattered boolean flags (`isLoading && !hasError && data !== null`) with explicit discriminated unions / state machines (`idle | scouting | verifying | verified | contradicted | failed`).
   - Every factual item rendered to the user MUST wrap or reference `SourceEvidence`:
     - `sourceUrl: string` (valid HTTP/HTTPS URL returned by Tavily)
     - `sourceTitle: string`
     - `verbatimQuote: string` (non-empty snippet from live extraction)
     - `retrievedAtIso: string`
     - `confidenceState: "verified" | "partial_uncertainty" | "conflicting_sources"`

2. **Boundary Discipline:**
   - Validate all Tavily responses and Claude tool-call JSON outputs at the ingestion boundary (`Zod` in TypeScript / `Pydantic` in Python).
   - Core domain calculators (`src/domain/`) must be pure deterministic functions with no network calls and no LLM calls so they can be unit-tested rapidly.

3. **Turn Mistakes into Executable Checks (Inverted Trust Pyramid):**
   - If a test, build, or runtime check fails twice for a similar reason, do not just add a prose warning—write a schema constraint, helper type, or regression test that catches that class of error automatically.

4. **Protect the Codebase Garden:**
   - Delete dead files, unused props, and abandoned experimental helpers in the same commit. Leftover dead code degrades subsequent agent edits.
