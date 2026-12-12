# Stand on Biz

**What should a local business be known for, and what can it show customers to back that up?** Stand on Biz helps independent service businesses choose one specialty to lead with, check it against nearby competitors, and turn it into a homepage, ads and a seven-day plan.

[Try it live](https://standonbiz.vercel.app/) · [Boat repair report](https://standonbiz.vercel.app/?fallback=demo) · [Dental report](https://standonbiz.vercel.app/?fallback=dental)

Built for the Main Street track at Chicago Claude Community × Tavily Build Day. The two example reports are saved runs. They open without calling Tavily or Claude.

## One decision, carried through the whole report

A boat owner with a cracked hull needs to know who can assess it, how soon they will hear back, and what happens before repairs begin. A shop advertising charters, captaining and fiberglass work gives all three services equal space. That makes the answers hard to find.

In the [boat example](frontend/fallback-demo.json), the shop leads with **hull and gelcoat repair at Burnham Harbor**. Its proof is a same-day response to damage photos and a written scope before work starts. The website asks for photos. The proposed search campaign lists charter terms as negative keywords. The shop can still sell charters.

That distinction shapes the intake. The owner names a specialty, chooses which services to take out of the headline, and says what they can actually prove. Before publishing, they should verify every promise in the generated copy.

## Why we built it this way

| Decision | Reason | Trade-off |
|---|---|---|
| Ask four questions up front, then two during research | The first four supply enough context to search. The last two capture choices the web cannot make for the owner. | The result depends on honest answers about operational capacity. |
| Separate retrieval from judgment | Tavily finds public pages. Claude compares the offers and suggests a positioning decision. A reader can follow each citation back to the source. | A search result is a sample. A missing claim on a page does not prove a competitor never offers it. |
| Return structured JSON and render it in JavaScript | The same fields power the report, charts, copy buttons and saved demos. A headline shuffle or clipboard action needs no model call. | The server and UI must agree on the [report contract](API_CONTRACT.md). |
| Choose the specialty first, then write the website and ads in parallel | Both writers get the same recommendation, exclusions and search phrases. The owner can read the first result while they finish. | A complete run uses three Claude requests. One failed follow-up can leave a section unavailable. |
| Keep final actions with the owner | The report gives the owner text to edit, review and copy. It never publishes a site, buys an ad or contacts customers. | The owner still needs to implement the plan. |

## How a live report works

1. **Intake.** The browser loads examples from `GET /api/presets`. It sends the reviewed business, location, services and specialty to `POST /api/sessions`. FastAPI validates the fields and returns a session ID plus two follow-up questions.
2. **Research.** The browser polls `GET /api/sessions/{id}` every 1.5 seconds. The [worker](backend/app.py) searches for competitors, reviews, directories and business profile guidance in parallel. It allows up to six Tavily searches and one extraction request for the top three competitor pages.
3. **Recommendation.** `POST /api/sessions/{id}/complete` supplies the two answers. Claude returns the proposed specialty, competitor comparisons, platforms and handout through a strict tool schema. The server resolves evidence IDs into HTTPS links and verbatim excerpts. It rejects unknown IDs and wrong source types.
4. **Execution plan.** Two parallel Claude calls produce the website plan and the combined ads and search plan. Python checks copy limits, applies the selected ad radius and adds excluded services to the negative keywords. The [renderer](frontend/report.js) shows the available sections and flags individual failures.
5. **Follow-up.** [Charts](frontend/graphs.js) count the competitors in this report, keyword types and characters used. [Competitor watch](frontend/watch.js) stores a public excerpt in this browser and compares it when a later report cites the same URL. Changes can reflect a different excerpt. There is no scheduled monitoring.

**Why JSON matters.** In the boat report, `stopLeadingWith` includes `"Charters"`. The UI strikes it through, the backend ensures `"charters"` appears among the negative keywords, and the handout repeats the decision. One value drives three behaviors without asking a model to interpret prose again.

## Run locally

Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/). From the repository root, run the following commands.

```sh
uv sync --locked
cp -n .env.example .env
```

Set `ANTHROPIC_API_KEY` and `TAVILY_API_KEY` in `.env`. Both are required for the FastAPI server. Existing shell variables take precedence. Keep keys out of the browser and Git.

```sh
uv run uvicorn backend.app:app --host 127.0.0.1 --port 8787
```

Open [the local app](http://127.0.0.1:8787/). For a **key-free demo**, run `python3 -m http.server 8080 --bind 127.0.0.1 --directory frontend` and open the [boat](http://127.0.0.1:8080/?fallback=demo) or [dental](http://127.0.0.1:8080/?fallback=dental) snapshot.

### Verification

```sh
uv run pytest -q
uv run python quickstart/verify_reports.py
```

The tests use simulated providers. The second command checks both saved reports. With the local API running, `uv run python quickstart/verify_reports.py --live` runs **both paid presets** and checks returned citations against session evidence.

### Deployment and limits

[Vercel](vercel.json) serves the FastAPI app defined by [the Python entrypoint](pyproject.toml). Local sessions use memory by default. Vercel uses Supabase so separate requests can read the same progress. For a new database, apply the [sessions migration](supabase/migrations/202612120001_sessions.sql) once. Set `SUPABASE_URL` and `SUPABASE_SECRET_KEY` server-side alongside the two provider keys. Set `SESSION_STORE=supabase` to exercise persistence locally.

- The selected 1–3 mile radius controls ad targeting. Search uses locality and ZIP terms. It does not calculate each competitor’s distance.
- This prototype has no owner sign-in. Treat session IDs as private and keep sensitive customer information out of the intake. Add access controls, spending limits and retention rules before wider use.
- An excerpt shows what a source said when retrieved. Charts describe the retrieved sample. Neither establishes market share or conversion lift.

> Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement.
