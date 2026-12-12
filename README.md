# Pick a Lane

Pick a Lane is a Chicago positioning workbench for independent service businesses. An owner who currently advertises several jobs at once — captaining, charters, and fiberglass repair, or cleanings, whitening, and jaw-pain care — uses it to choose one specialty and get copy they can paste the same day.

The recommendation comes from live public evidence: nearby competitor pages, public reviews, and the directories where that trade actually gets found. Tavily collects the evidence. Claude turns it into one lane, a stop-leading-with list, cited competitor and platform cards, and a paste-ready handout.

This repo is the Main Street entry for the Chicago Claude Community × Tavily Build Day.

## What an owner does

1. Answers four questions: location and radius (1, 2, or 3 miles), main business, services offered, and the specialty they want to be known for.
2. Starts research. The scan begins immediately and keeps running while the owner answers two follow-up questions.
3. Reads the lane report: what to lead with, what to stop leading with, cited nearby competitors, trade platforms, and a handout with search phrases, FAQs, JSON-LD, and a 7-day checklist.

Two presets are built in:

- Chicago boat generalist → hull holes and gelcoat repair
- Lincoln Park dentist → TMJ and jaw pain

`?fallback=demo` opens the saved boat snapshot when the live scan is unavailable.

## How it works

The browser talks to a FastAPI app. The same process serves the static page in `frontend/` and the API under `/api`.

- `POST /api/sessions` stores the intake and starts the Tavily worker.
- `GET /api/sessions/{id}` is polled every 1.5 seconds for the research log, source counts, and later the report.
- `POST /api/sessions/{id}/complete` waits for the worker, then Claude writes the lane report. Website, ads, and Google plus AI search blueprints are requested after the lane is locked.

Every competitor or platform card keeps a real `https` source link and a verbatim snippet from the Tavily result. Claude cites evidence by id. The server fills the URL and snippet and drops citations that point at the wrong kind of source.

Local runs keep sessions in memory. On Vercel, sessions use Supabase when `SUPABASE_URL` and a server key are present.

## Run it

From the repo root:

```bash
cp .env.example .env
# add TAVILY_API_KEY and ANTHROPIC_API_KEY
uv sync
uv run uvicorn backend.app:app --port 8787
```

Open [http://127.0.0.1:8787/](http://127.0.0.1:8787/).

The live scan needs `TAVILY_API_KEY`. **Build my lane** also needs `ANTHROPIC_API_KEY`. Without the Anthropic key, intake and the research log still work, and the report step returns an error.

```bash
uv run pytest -q
```

## Where the rules live

- [`API_CONTRACT.md`](API_CONTRACT.md) — request and response shapes
- [`PRD_Pick_a_Lane.md`](PRD_Pick_a_Lane.md) — product positioning
- [`handout-for-frontend.md`](handout-for-frontend.md) — frontend notes for the remaining screens

Recommendations are based on what nearby competitors, public reviews, and trade directories show. The safety line on every screen is:

> Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement.
