# PRD: Pick a Lane (100-Minute Fast-Ship Edition)

- **Event:** Chicago Claude Community × Tavily Build Day (*Main Street Track*)
- **Hard Submission Cutoff:** **3:00 PM CT Today** (Current Time: `1:18 PM CT` — **102 Minutes Remaining**)
- **Code Freeze Target:** **2:35 PM CT** (77-minute build sprint + 25-minute demo recording & upload buffer)
- **Product Type:** Self-Serve Local Niche, Review-Gap & AI/Search Positioning Workbench (Not an Agency or Auto-Poster)
- **Primary Live Demo:** Chicago Waterfront Generalist -> **Emergency Fiberglass Hull-Hole & Gelcoat Repair**
- **Backup Demo (1-Click Preset):** Lincoln Park General Dentist -> **Conservative TMJ & Jaw-Pain Relief**

---

## 1. Problem Statement & Core Needs

### 1.1 Problem Statement
Independent Chicago service operators—marine techs advertising *"captaining, charters, and fiberglass"*, Lincoln Park dentists burying TMJ care under general cleanings, solo attorneys mixing divorce and personal injury, or cabinet painters advertising whole-house handyman work—lose money marketing like generalists. Small businesses under $5M revenue typically spend **7–8% of revenue on marketing** ($70k–$80k/year per $1M revenue on 10–12% margins per SBA Ascent; Illinois has 1.4M small businesses, 99.6% of firms per SBA 2025 Illinois Profile). When an independent owner spends limited cash advertising *"I do everything,"* corporate rollups outbid them, and they miss stressed customers typing high-intent queries like *"hole in fiberglass boat hull Chicago harbor"* or *"locked jaw TMJ dentist Lincoln Park"*.

Meanwhile, three live web signals within 10 miles reveal the exact winning move:
1. **Competitor Homepage Claims:** What 5–8 nearby shops all put in their headline offer.
2. **Competitor Review Blind Spots:** Recurring public complaints (slow marina callbacks, 3-week haul-out waits, rushed 5-minute consults, surprise $3k splint bills) exposing poorly served demand.
3. **Trade Discovery Surfaces:** The specific directories, harbor vendor lists, and schema language that Google and AI search engines actually match for that trade.

### 1.2 Core V1 Needs (What Must Work by 2:35 PM CT)
- **Differentiation First:** Narrow a broad multi-service pitch into **one urgent, high-margin lane** + a **Stop-Leading-With list**.
- **Operational Edge ("How to Stand Out"):** Pair what nearby competitors *claim* with what customers *complain about* so the owner fixes the #1 local flaw and leads with that guarantee.
- **Zero-Wait Speed (`<12s` Backend Latency):** Fire parallel Tavily queries in a background task immediately upon intake while the owner answers **2 fast chip-assisted follow-up questions**.
- **100% Cited Proof & Paste-Ready Handout:** Every competitor and platform card links to a live URL (`sourceUrl` + `snippet`), ending in a 1-click copyable handout (Before/After card, 5 search phrases, GBP blurb, 3 FAQs, `LocalBusiness` JSON-LD, 7-day checklist, and safety disclaimer).

---

## 2. Scoped User Stories (With Micro-Problem Statements)

### US-1: 20-Second Intake + Instant Background Tavily Kickoff
- **Problem:** Owners will not fill out long forms or stare at a 20-second spinner.
- **Story:** *As a Chicago generalist business owner, I want to enter 4 compact fields (or click a pre-loaded Chicago Boat Fiberglass / Lincoln Park TMJ preset) so background competitor and platform research starts immediately while I answer 2 quick questions.*
- **Acceptance Criteria:**
  - 4 inputs: `businessNameOrUrl`, `tradeAndCurrentOffer`, `chicagoArea`, `painAndSuspectedSpecialty` + 2 preset buttons.
  - `POST /api/sessions` returns `<300ms` with `sessionId` and Follow-Up Question 1 while spawning async Tavily research.

### US-2: 10-Mile Competitor Claim vs. Review-Gap Scan (Tavily Worker)
- **Problem:** Owners guess at local competition and miss recurring service failures among nearby peers.
- **Story:** *As an owner, I want Tavily to scan 5–6 nearby Chicago competitors to see what they lead with on their sites versus where customers complain in public reviews/forums, so I find the open lane and how to beat them.*
- **Acceptance Criteria:**
  - Runs 3 parallel `Promise.all` / `asyncio.gather` Tavily calls (Competitor Claims + Public Review/Forum Signals + Trade Directories) + bounded `extract` on top 3 competitor URLs (`<12s` total wall time).
  - 100% of competitor cards render clickable `sourceUrl` and `verbatimSnippet`.

### US-3: 2-Question Chip-Assisted Micro-Interview (Cut from 4 to 2 for Speed)
- **Problem:** Without knowing what the owner will drop and what operational proof they have, copy sounds generic.
- **Story:** *As an owner, while the scan finishes, I want to click through 2 targeted questions (sacrifice/focus + operational speed/proof) informed by my trade so the handout reflects real facts.*
- **Acceptance Criteria:**
  - **Q1 (Focus & Sacrifice):** *"Which broad services will you stop leading with on page one, and is your work emergency/same-week or scheduled?"* (with trade-specific clickable chips).
  - **Q2 (Proof & Edge vs. Competitors):** Dynamically injects 1 live worker signal if ready (e.g., *"Nearby shops mix charters + repair or have slow quote complaints—what proof can you show today: before/after photos, dockside triage, upfront flat-rate scope, years/licenses?"*).

### US-4: Trade-Specific Platforms & Paste-Ready Handout
- **Problem:** Generic "do SEO" advice is useless; a boat repairer, dentist, and lawyer are found on completely different platforms and need copy they can paste today.
- **Story:** *As an owner, I want named trade platforms with cited URLs plus a copy-ready positioning handout (Before/After, 5 search phrases, GBP blurb, 3 FAQs, JSON-LD schema, 7-day action list) so I can update my presence in 30 minutes.*
- **Acceptance Criteria:**
  - One-click **Copy** buttons on every handout section + **Copy All Markdown**.
  - Mandatory visible footer line: *"Recommendation only. Not legal, medical, or repair pricing advice. No guarantee of Google or AI search placement."*

---

## 3. How to Identify the Niche & Stand Out in the Market

V1 uses a **3-Step Wedge Formula** enforced directly inside the Claude synthesis prompt:
1. **Match Stressed Buyer Language:** Trade vague category nouns (*"marine services"*, *"general dentistry"*) for urgent problem searches (*"hole in fiberglass boat hull Chicago"*, *"jaw locked TMJ pain Lincoln Park"*).
2. **Exploit Generalist Blur & Review Friction:** Pick the lane where nearby competitors either mix 3 unrelated offers on one homepage (*captain + charters + repair*) OR draw complaints for slow callbacks, multi-week waits, or surprise bills.
3. **Lead With an Operational Contrast Guarantee:** Turn competitors' top friction point into the owner's operational standard:
   - *Primary Demo (Chicago Boat Shop):* Drop charters/captaining from the hero -> Own **Chicago Fiberglass Hull-Hole & Gelcoat Repair** -> Stand out operationally via **Same-Day Harbor Photo Triage & Written Scope Before Haul-Out** -> Publish on GBP (`Boat Repair Shop`), Chicago harbor/marina vendor boards, and local yacht/boater directories.
   - *Backup Demo (Lincoln Park Dentist):* Drop generic whitening ads -> Own **Conservative, Non-Surgical TMJ & Jaw-Pain Relief** -> Stand out operationally via **45-Min Root-Cause Jaw Consult & Upfront Splint Pricing** -> Publish on GBP, Zocdoc, Healthgrades, and ADA Find-a-Dentist.

---

## 4. Speed-Engineered Technical Spec (Ship in 75 Minutes)

### 4.1 Hard Cuts to Guarantee a 2:35 PM CT Code Freeze
- **In-Memory Session Store (`Map` / `dict`):** Zero database setup, zero auth, zero migrations.
- **Parallel Tavily Fan-Out (`<10s`):** Run all 3 `tavily.search(search_depth="basic", max_results=5)` calls concurrently + 1 batched `tavily.extract(urls=top_3_urls)`. Total cost: ~4 Tavily credits per run.
- **Fast Synthesis Model (`claude-sonnet-4-5` / `claude-sonnet`):** Single structured JSON synthesis call (`<5s` latency) once Q2 is submitted and worker promise resolves.
- **Emergency Snapshot Fallback:** Cache 1 real captured live JSON payload for *Boat Fiberglass* and *TMJ Dentist* behind an instant fallback if venue Wi-Fi drops at 3:00 PM.
- **Slide Guardrail:** Use cited SBA stats (`7–8%` marketing spend; `1.4M` IL small businesses). Do NOT put unverified room estimates (`5,000 boats`, `$500k vs $80`, `10% of Chicago population`) on slides as hard facts.

### 4.2 Exact Frontend <-> Backend REST Contracts

1. **`POST /api/sessions`**
   - **Request:** `{ businessName, trade, chicagoArea, currentOffer, pain, suspectedSpecialty }`
   - **Response (`<300ms`):** `{ sessionId, workerStage: "scanning_competitors", questions: [Q1, Q2] }` *(Returning both chip-assisted questions or generating Q2 after Q1 keeps UI snappy).*
2. **`GET /api/sessions/:id`** *(Polled every `1.5s`)*
   - **Response:** `{ sessionId, workerStage: "scanning_competitors" | "mining_reviews" | "finding_platforms" | "worker_done" | "report_ready", evidenceCount: number, liveTicker: [{ label, sourceUrl }], dynamicQ2Hint?: string, report?: PickALaneReport }`
3. **`POST /api/sessions/:id/complete`**
   - **Request:** `{ q1Answer: string, q2Answer: string }`
   - **Action:** Awaits background Tavily promise (usually already done while user clicked Q1/Q2), runs single Claude JSON synthesis, returns `{ report: PickALaneReport }`.

### 4.3 Locked `PickALaneReport` JSON Schema
```json
{
  "differentiation": {
    "beforeOffer": "Captain, charters, and fiberglass work in Chicago",
    "recommendedLane": "Chicago Fiberglass Hull-Hole, Impact & Gelcoat Repair",
    "whyThisWins": "Nearby waterfront listings blend charters, storage, and general maintenance; urgent structural hull/gelcoat damage has high buyer urgency and low dedicated specialist clarity.",
    "stopLeadingWith": ["Sunset boat charters", "Captain-for-hire", "General wash/detailing"],
    "standOutOperationally": {
      "competitorGap": "Slow marina callbacks and vague haul-out timelines during short boating season",
      "yourOperationalEdge": "24-hour dockside/text photo damage triage + written repair scope before haul-out",
      "proofToShow": "Before/after hull impact & color-matched gelcoat photo grid labeled by Chicago harbor"
    }
  },
  "competitors": [
    {
      "name": "Competitor Name",
      "area": "Burnham / South Loop",
      "leadsWith": "Full-service marina, storage, charters, general repair",
      "gapOrReviewSignal": "Generalist menu; fiberglass buried or slow seasonal turnaround cited",
      "tag": "Generalist Blur | Review Friction | Direct Peer",
      "sourceTitle": "Page Title",
      "sourceUrl": "https://..."
    }
  ],
  "platforms": [
    {
      "name": "Google Business Profile (Primary Category: Boat Repair Shop)",
      "whyItMatters": "Captures urgent local 'fiberglass boat repair Chicago' map-pack and AI search intent",
      "whatToPublish": "Set primary category to Boat Repair Shop, remove Charter primary tag, upload 10 hull before/after photos",
      "sourceUrl": "https://..."
    }
  ],
  "handout": {
    "oneLinePositioning": "Dedicated fiberglass hull-hole, collision, and color-matched gelcoat repair for Chicago boaters—with 24-hour harbor photo triage.",
    "whoItIsFor": "Chicago slip holders and trailer boaters at Burnham, Monroe, Belmont, Diversey, and DuSable harbors needing structural fiberglass or gelcoat repair without multi-week marina runarounds.",
    "searchPhrases": [
      "fiberglass boat hull repair Chicago",
      "hole in boat fiberglass repair near Burnham Harbor",
      "gelcoat crack and collision repair Chicago",
      "emergency fiberglass marine tech Chicago lakefront",
      "structural boat fiberglass repair Lake Michigan Chicago"
    ],
    "gbpAndHomepageBlurb": "Paste-ready 60-word paragraph...",
    "faqs": [
      { "q": "Can you assess a hull hole or gelcoat crack at my Chicago harbor slip?", "a": "..." },
      { "q": "Do you handle charters or mechanical engine rebuilds?", "a": "..." },
      { "q": "How fast can I get a written fiberglass scope?", "a": "..." }
    ],
    "jsonLdSchema": "{\n  \"@context\": \"https://schema.org\",\n  \"@type\": \"LocalBusiness\",\n  ...\n}",
    "sevenDayActionList": [
      "Day 1: Switch homepage H1 and GBP primary category to Fiberglass Boat Repair...",
      "Day 2: Move charters/captaining off your main navigation...",
      "Day 3: Publish 3 harbor-tagged before/after hull repair photos..."
    ],
    "disclaimer": "Recommendation only. Not legal, medical, or repair quote advice. No promise of Google or AI search ranking."
  }
}
```

---

## 5. Minute-by-Minute War-Room Plan (`1:18 PM – 3:00 PM CT`)

| Window (CT) | Mins | Dev 1 (Backend: Tavily + Claude) | Dev 2 (Frontend: Intake + Results UI) | PM (Demo, Presets & Video) |
| :--- | :--- | :--- | :--- | :--- |
| **1:18 – 1:30** | `12m` | Drop `PRD_Pick_a_Lane.md` in repo; build in-memory session dict + `POST /api/sessions` returning mock/live status | Build single-page layout against `PickALaneReport` JSON above: Intake card (+ 2 preset pills) -> 2-Q + Live Ticker -> 3-Card Results + Copy Handout | Finalize exact text for Preset 1 (*Boat Fiberglass*) & Preset 2 (*Lincoln Park TMJ Dentist*) |
| **1:30 – 2:05** | `35m` | Implement 3-query parallel `Promise.all` / `asyncio.gather` Tavily worker + `extract` top 3 URLs + single-pass Claude Sonnet JSON handout synthesizer | Build **Before/After Hero Card**, **Cited Competitor & Platform Cards** (clickable external links), and **Handout Copy Buttons** + JSON-LD code block | Audit SBA citations; draft tight 2.5-min voiceover script following Section 6 below |
| **2:05 – 2:25** | `20m` | Wire live Frontend polling (`1.5s`) to Backend; validate every competitor/platform has a real `https://` `sourceUrl`; save 1 live JSON capture as offline fallback | Polish loading ticker transitions, `"Copied!"` toast states, and visible safety disclaimer footer | Run 2 full live end-to-end tests (Boat Fiberglass + TMJ Dentist); capture Before/After screenshots |
| **2:25 – 2:35** | `10m` | **HARD CODE FREEZE.** Fix only showstopper bugs; keep server warm | Freeze CSS; set browser zoom to 110% for crisp video legibility | Check mic audio & screen recorder |
| **2:35 – 2:55** | `20m` | Monitor terminal during take | Drive smooth demo clicks | **Record 2.5-min demo & submit by 2:55 PM CT** (5-min buffer before 3:00 PM lock) |

---

## 6. 2.5-Minute Winning Demo Script (Record at 2:35 PM CT)

1. **`0:00 – 0:20` The Main Street Hook:** *"Chicago small businesses under $5M spend 7–8% of revenue on marketing, yet most waste it advertising 'I do everything.' Meet a Chicago waterfront operator selling captaining, charters, and fiberglass repair on one page—invisible when a stressed boater searches 'hole in my fiberglass boat hull.'"*
2. **`0:20 – 0:55` Parallel Intake + Live Tavily Scan:** Click the **Chicago Boat Shop** preset (or paste the 1-paragraph intake) and hit **Find My Lane**. Point out the **Live Tavily Ticker** scanning nearby Chicago marinas, repair pages, boater forums, and directories in the background *while* clicking through the **2 fast owner questions** (dropping charters from page one + confirming harbor photo triage).
3. **`0:55 – 1:40` Cited Gap & Operational Wedge:** Show the **Before/After Card** (*"Captain, charters, fiberglass"* -> *"Chicago Fiberglass Hull-Hole & Gelcoat Repair"*). Click a **live Tavily citation URL** on a nearby competitor card proving generalist blur, highlight the **Operational Standout Fix** (*24-hour dockside photo triage*), and show the discovered **Trade Platforms** (GBP `Boat Repair Shop` + Chicago harbor vendor lists).
4. **`1:40 – 2:15` Paste-Ready Handout + Generalizability Proof:** Click **Copy** on the 5 search phrases, GBP blurb, and `LocalBusiness` JSON-LD schema (pointing out the non-guarantee safety line). Flash the **Lincoln Park TMJ Dentist** preset in 10 seconds to prove the engine generalizes to any Main Street trade (discovering Zocdoc/Healthgrades/ADA automatically).
5. **`2:15 – 2:30` Close:** *"Focus first, fix what nearby competitors fumble, and publish the exact structured words Google and AI search match—in two minutes instead of an $80,000 agency retainer."*