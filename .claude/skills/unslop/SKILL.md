---
name: unslop
description: Lauren Tan's pstack unslop + Comment Sicko discipline. Strips AI tells, hype fluff, fake placeholder data, and redundant code comments from UI, docs, and diffs.
---

# /unslop — Anti-Slop Code, UI, & Documentation Filter

Run across touched files before committing or closing a phase:

1. **Code Deslop (Comment Sicko + Ponytail Alignment):**
   - Delete comments that merely narrate what the code on the next line does (`// Fetch data from Tavily`). Keep ONLY `why` comments explaining non-obvious domain edge cases or `// shortcut:` debt markers.
   - Remove unused imports, pass-through wrapper functions that add zero boundary value, and single-use abstract base classes.

2. **UI & Demo Anti-Slop:**
   - Ban fake SaaS vanity fluff: no fake `"Trusted by 10,000 Chicagoans"`, no unverified `"99.9% AI Accuracy"` badges, no generic marketing hero hiding the working tool.
   - Open directly into the **working interactive workbench** pre-loaded with 3 one-click real Chicago test scenarios plus a live custom query input.

3. **Prose & Docs Deslop (`README.md`, `docs/`, Issue Comments):**
   - Cut filler phrases (*"In today's fast-paced world"*, *"Leveraging cutting-edge AI"*, *"seamlessly"*, *"delve"*, *"empower"*).
   - Replace vague adjectives with concrete specifics: name the exact Chicago portal crawled, the exact Tavily endpoints called, the exact deterministic rules checked, and the exact eval score measured.
