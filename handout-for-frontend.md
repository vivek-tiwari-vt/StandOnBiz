# Handout for frontend

This is the starting note for the remaining Pick a Lane UI. Issue 1, the 4-question radius intake, is already in the app. Build the rest on top of that intake. Do not replace it with the older one-page form.

Shapes live in [`API_CONTRACT.md`](API_CONTRACT.md). Product positioning lives in [`PRD_Pick_a_Lane.md`](PRD_Pick_a_Lane.md). Where those two disagree, the contract wins for payloads and the PRD wins for positioning. The open frontend tickets are GitHub issues [#3](https://github.com/vivek-tiwari-vt/ClaudeBuildEvent/issues/3), [#4](https://github.com/vivek-tiwari-vt/ClaudeBuildEvent/issues/4), [#6](https://github.com/vivek-tiwari-vt/ClaudeBuildEvent/issues/6), [#7](https://github.com/vivek-tiwari-vt/ClaudeBuildEvent/issues/7), [#8](https://github.com/vivek-tiwari-vt/ClaudeBuildEvent/issues/8), and [#9](https://github.com/vivek-tiwari-vt/ClaudeBuildEvent/issues/9).

## Run it

From the repo root:

```bash
uv run uvicorn backend.app:app --port 8787
```

Open `http://127.0.0.1:8787/`. The backend serves `frontend/` at `/` and the API under `/api`. Same origin, no CORS.

The scan needs `TAVILY_API_KEY` in `.env`. **Build my lane** also needs `ANTHROPIC_API_KEY`. Without the Anthropic key, intake and the live ticker still work, and complete returns `502`.

Offline snapshots:

- `?fallback=demo` loads `frontend/fallback-demo.json` and makes no API calls.
- `?fallback=dental` is in the contract. That file is not in the repo yet, and `frontend/app.js` only handles `fallback=demo`.

## What is already built

The app is one static page: `frontend/index.html`, `frontend/styles.css`, `frontend/app.js`. There is no framework and no build step. Keep it that way unless the team explicitly switches.

### Intake, issue 1

Four questions, one screen at a time, then a review:

1. Location, optional ZIP, radius `1 · 2 · 3 mi`, with the SVG pin and rings.
2. Main business, business name, optional website.
3. Services as chips. Enter or comma adds a chip. `×` removes it. Max 12. Case-insensitive dedupe. Suggested chips depend on the trade.
4. Specialty. The owner's services are one-click options. A trade example sits under the field.

Then review, then **Start research**. That click is the `POST /api/sessions`.

Already working:

- Presets come from `GET /api/presets`. Each preset fills all four answers and jumps to review. One more click starts research.
- Enter advances. Shift+Tab or **Back** returns. Answers stay filled.
- A bad value shows `role="alert"` on the step that owns it.
- A server `422` uses `detail[].loc` and sends the owner back to that step.
- Empty services: if the service field is empty, Enter runs the step check and shows the error. If the field has text, Enter adds the chip.

Preset buttons today use the contract labels:

- `Try: Chicago boat generalist → hull holes & gelcoat`
- `Try: Lincoln Park dentist → TMJ / jaw pain`

### After intake, still the older screen

`POST /api/sessions` already returns two follow-up questions. The current questions screen is a usable sketch, not the issue 3 design.

- Left: both questions, chips, textareas, **Build my lane**.
- Right: stage text, source count, and a ticker of real URLs.
- Polling is `GET /api/sessions/{id}` every 1500 ms.
- `dynamicQ2Hint` appears under question 2 when the worker has competitor titles.
- Selected chips append into the textarea. They do not strike through.
- There is no stage rail, no kind counters, and no `aria-live` ledger.

The report screen is the older v1 report: lane hero, competitor cards, platform cards, copy buttons, handout sections, safety line. It does not yet render website, ads, or search blueprints. Those keys are not in the current complete response.

Current visual system is a plain teal workbench. Question titles use Fraunces. The chart-paper system in issue 9 is not applied yet. Current CSS still uses the old hex values, so issue 9's "tokens only" check will fail until that pass.

## API the UI can use today

`GET /api/presets` returns the two contract presets.

`POST /api/sessions` body:

```json
{
  "businessName": "Lakefront Captain & Fiberglass",
  "websiteUrl": null,
  "location": { "area": "Burnham Harbor, South Loop, Chicago", "zip": "60605" },
  "radiusMiles": 3,
  "trade": "Boat repair and marine services",
  "services": ["Captaining", "Charters", "Fiberglass repair", "Gelcoat repair", "Detailing"],
  "specialty": "Fixing hull holes and gelcoat damage"
}
```

Success is under 300 ms:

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

`q1.chips` are the owner's services minus the specialty match. For the boat preset that is Captaining, Charters, Detailing. For dental, TMJ treatment is removed.

`422` looks like `{ "detail": [ { "loc": ["body", "radiusMiles"], "msg": "..." } ] }`. Map the field to a step:

| Field | Step |
|---|---|
| `location.area`, `location.zip`, `radiusMiles` | 1 |
| `trade`, `businessName`, `websiteUrl` | 2 |
| `services` | 3 |
| `specialty` | 4 |

`GET /api/sessions/{id}` today returns `sessionId`, `workerStage`, `evidenceCount`, `evidenceByKind`, `liveTicker`, `evidence`, and sometimes `dynamicQ2Hint` or `error`. Each ticker item is `{ label, sourceUrl, kind, domain }`. `404` means an unknown id.

`POST /api/sessions/{id}/complete` body:

```json
{ "answers": { "q1": "Charters, Captaining, Detailing", "q2": "Before/after photos" } }
```

Today this waits for the worker, makes one Claude call, and returns `{ "report": ... }` with `differentiation`, `competitors`, `platforms`, and `handout`. A failed synthesis is `502` and can be retried. A worker failure with no evidence is final.

## Contract target the UI should be built for

The running backend is behind contract v2 on synthesis. Build the UI for the contract, and tolerate the current response until backend issue 3 lands.

Target stages:

`scanning_competitors` → `mining_reviews` → `finding_platforms` → `worker_done` → `synthesizing_lane` → `synthesizing_blueprints` → `report_ready`

The current complete call uses `synthesizing` instead of the two synthesis stages. The current `GET` includes `report` only when the stage is `report_ready`. The contract says that once `synthesizing_blueprints` starts, `GET` should already include the lane part, and the missing blueprint keys should render as skeletons.

Full report keys, when the backend catches up:

- `differentiation`
- `competitors`
- `platforms`
- `handout`
- `websiteBlueprint`
- `adsBlueprint`
- `searchVisibility`

Claude never writes URLs or quotes. Cards use the server-filled `sourceUrl`, `sourceTitle`, and `verbatimSnippet`. Only render `https` links. Open them with `target="_blank"` and `rel="noopener"`.

## Copy rules

These apply on every screen and in every copy-all:

- Say recommendations are based on what nearby competitors, public reviews, and trade directories show.
- Do not say "based on other clients' experience."
- The safety line stays visible, and it is the last line of a full-handout copy:

```text
Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement.
```

- No prices, dollar budgets, ranking promises, or invented statistics in UI chrome or generated text.
- Do not use Google or Meta logos in the ad and profile mocks.

## Build order

Do these in order. Each one can land without waiting for the later blueprints.

1. **Issue 9, chart paper.** Tokens, type, ledger rows, focus rings, safety footer, shared `Button`, `Chip`, `Tag`, `CopyButton`, `SectionSkeleton`, `ErrorNote`. Intake stays a 560px column. Research becomes a 5/7 split. Report gets the left section index on desktop and a chip bar under 768px.
2. **Issue 3, research view.** Replace the current questions screen. Keep the two questions. Strike selected q1 chips. Show `dynamicQ2Hint`. Turn the ticker into a newest-first ledger with kind tags and mono domains. Add the three counters and the five-stop stage rail. Poll until `report_ready` or `error`. When a partial report appears, open the report and skeleton the missing sections.
3. **Issue 4, lane report.** Restyle the existing hero, competitor board, platform list, and handout. Keep copy buttons working with the clipboard API and the textarea fallback. Announce **Copied** for 1.5 seconds.
4. **Issues 6, 7, and 8.** Add the website wireframe, ads previews, and search/AI cards. Until those keys exist, show skeletons rather than inventing sample copy.
5. **Fallbacks.** Keep `?fallback=demo` working with no API calls. Add `frontend/fallback-dental.json` from a real dental run, and load it for `?fallback=dental`. Never hand-write those snapshots.

## Screen map

| Screen | Now | Build next |
|---|---|---|
| Intake | 4 steps, review, presets | Keep the flow. Restyle to chart paper. |
| Research | Two questions plus a raw ticker | Issue 3 ledger, counters, stage rail |
| Lane report | v1 hero, competitors, platforms, handout | Issue 4 layout and copy behavior |
| Website | Missing | Issue 6 browser-frame wireframe |
| Ads | Missing | Issue 7 search preview, keyword table, social preview |
| Search and AI | Missing | Issue 8 profile card, answer cards, review ask, listings |
| Offline | `?fallback=demo` only, v1 report | Dental snapshot, then v2 keys when a real capture exists |

## Component notes

Use the issue text as the acceptance list. These are the behaviors that are easy to miss:

- `IntakeStepper` is already the source of truth for step, intake, and errors. Do not rebuild intake as one long form.
- `FollowUps` q1 chips come from the session questions, which already exclude the specialty. Selected chips get a strikethrough.
- `ResearchLog` is newest first. Domain is mono. The header counters are competitors, reviews, and directories, read from `evidenceByKind`. Directories are the `platform` count.
- `StageRail` labels sit beside the marks. Color alone is not enough. Current stages from the live worker are `scanning_competitors`, `mining_reviews`, `finding_platforms`, and `worker_done`.
- `CompetitorBoard` tags: Generalist Blur, Review Friction, Direct Peer. Each card needs a working https link and the verbatim snippet.
- `HandoutPanel` 7-day checkboxes are local UI state only.
- `WebsiteBlueprint` is a dashed sketch inside a browser frame. No stock photos and no screenshot of a real site.
- `SearchAdPreview` and `SocialAdPreview` are generic mocks. Shuffle rotates headline combinations.
- Keyword and negative lists copy one item per line.
- `ProfileCard` shows the GBP description count against 750 and notes that the category should be checked in the GBP dashboard.
- `AnswerCards` copy as FAQ HTML (`h3`/`p`) and as Markdown.
- `SectionSkeleton` pulses opacity only, and stays still when `prefers-reduced-motion` is set.

## Accessibility

- Every control works by keyboard.
- Focus rings stay visible.
- Tags and stage stops have text labels.
- Ticker and copy confirmations use live regions.
- Error text stays next to the field, with `role="alert"`.
- Issue 9 asks for Axe or Lighthouse accessibility of at least 95 on the report view, and for the report to stay readable at 110% zoom.

## Do not change

- Do not put API keys in frontend files.
- Do not call Tavily or Claude from the browser.
- Do not invent competitor names, snippets, or URLs when evidence is thin. Show the error or the offline snapshot.
- Do not geocode or draw a map. Radius is a 1, 2, or 3 mile choice, and distance is not enforced in the worker.
- Do not change `API_CONTRACT.md` from the frontend branch. If a payload is missing, build to the contract and leave the backend gap visible.

## Quick check before handing a screen back

- Boat preset and dental preset both reach the new screen.
- Keyboard can finish intake, including an empty-field error on the correct step.
- Ticker links are https and open in a new tab.
- Copy buttons work in a real browser.
- The safety line is on the screen and at the end of **Copy full handout**.
- A missing blueprint key shows a skeleton, not placeholder marketing copy.
