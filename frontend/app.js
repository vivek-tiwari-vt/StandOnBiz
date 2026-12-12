import { renderReport } from "./report.js";
import { showWatchHome } from "./watch.js";

const DISCLAIMER = "Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement.";
const HINT = " Try ?fallback=demo for the offline snapshot.";
const SUGGESTED = {
  boat: ["Captaining", "Charters", "Fiberglass repair", "Gelcoat repair", "Detailing"],
  dental: ["Cleanings", "Fillings", "Whitening", "Crowns", "TMJ treatment"],
  painter: ["Interior painting", "Exterior painting", "Kitchen cabinets", "Faux finishes"],
  handyman: ["Bathrooms", "Faucets", "Toilets", "Drywall", "Doors"],
  generic: ["Emergency visits", "Scheduled work", "Consults"],
};
const EXAMPLES = {
  boat: "I only fix hull holes and gelcoat",
  dental: "I only do TMJ and jaw-pain relief",
  painter: "I only paint kitchen cabinets",
  handyman: "I only work on bathrooms",
  generic: "I only do the one job I want to be known for",
};
const STEP_FIELDS = [
  ["location.area", "location.zip", "radiusMiles"],
  ["trade", "businessName", "websiteUrl"],
  ["services"],
  ["specialty"],
];
const RAIL = [
  ["scanning", "Scanning"],
  ["reviews", "Reviews"],
  ["directories", "Directories"],
  ["lane", "Your lane"],
  ["blueprints", "Blueprints"],
];

let state = "intake"; // intake | questions | report
let session = null;
let reportStamp = "";
let pollOrder = 0;
let latestPoll = 0;
let timer = null;
let buildDeadline = null;
let ui = {};
let presets = [];
let intakeStep = 0;
let intake = emptyIntake();
let intakeErrors = {};

function emptyIntake() {
  return {
    businessName: "",
    websiteUrl: "",
    location: { area: "", zip: "" },
    radiusMiles: 3,
    trade: "",
    services: [],
    specialty: "",
  };
}

function tradeKind(trade) {
  const blob = (trade || "").toLowerCase();
  if (/boat|marine|hull|marina|yacht|fiberglass/.test(blob)) return "boat";
  if (/dent|tmj|orthodon|jaw/.test(blob)) return "dental";
  if (/paint/.test(blob)) return "painter";
  if (/handy|plumb|bath/.test(blob)) return "handyman";
  return "generic";
}

const root = document.getElementById("app");
document.getElementById("safety").textContent = DISCLAIMER;

const h = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    if (kid instanceof Node) e.append(kid);
    else {
      const text = document.createTextNode("");
      text.textContent = kid;
      e.append(text);
    }
  }
  return e;
};

const hostname = (u) => { try { return new URL(u).hostname; } catch { return ""; } };
const isHttp = (u) => { try { return new URL(u).protocol === "https:"; } catch { return false; } };
const link = (url, text) => isHttp(url)
  ? h("a", { href: url, target: "_blank", rel: "noopener" }, text || hostname(url))
  : h("span", {}, text || "");
async function api(path, method, body) {
  const res = await fetch(path, {
    method, headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const text = await res.text();
    let payload;
    try { payload = JSON.parse(text); } catch { payload = null; }
    const err = new Error(typeof payload?.detail === "string" ? payload.detail : `Server returned ${res.status}.`);
    err.status = res.status;
    err.payload = payload;
    throw err;
  }
  return res.json();
}

function stepForField(field) {
  const idx = STEP_FIELDS.findIndex((fields) => fields.some((name) => field === name || field.endsWith(name)));
  return idx < 0 ? 0 : idx;
}

function stopPolling() {
  clearTimeout(buildDeadline);
  if (timer) {
    clearInterval(timer);
    latestPoll = pollOrder;
    timer = null;
  }
}

function startPolling() {
  stopPolling();
  timer = setInterval(poll, 1500);
  poll();
}

function railIndex(stage) {
  if (stage === "report_ready") return RAIL.length;
  if (stage === "mining_reviews") return 1;
  if (stage === "finding_platforms" || stage === "worker_done") return 2;
  if (stage === "synthesizing" || stage === "synthesizing_lane") return 3;
  if (stage === "synthesizing_blueprints") return 4;
  return 0;
}

function stageRail(stage) {
  const current = railIndex(stage);
  const list = h("ol", { class: "stage-rail", "aria-label": "Research stages" });
  RAIL.forEach(([, label], i) => {
    const done = current > i || current === RAIL.length;
    const isCurrent = current === i;
    const mark = done ? "✓" : i + 1;
    list.append(h("li", {
      "aria-current": isCurrent ? "step" : "false",
      class: "rail-stop" + (done ? " done" : "") + (isCurrent ? " current" : ""),
    }, h("span", { class: "rail-mark" + (done ? " checked" : "") + (isCurrent ? " filled" : ""), "aria-hidden": "true" }, mark),
      h("span", { class: "rail-label" }, label)));
  });
  return list;
}

function paintRail(stage) {
  if (!ui.rail || !stage || stage === "error") return;
  const next = stageRail(stage);
  ui.rail.replaceWith(next);
  ui.rail = next;
}

function go(next) {
  state = next;
  if (next !== "questions" && next !== "report") stopPolling();
  ui = {};
  root.replaceChildren(views[state]());
  window.scrollTo(0, 0);
}

function showReport(report, { partial = false, sectionErrors = {}, offline = false } = {}) {
  if (!partial) stopPolling();
  const stamp = JSON.stringify([report, partial, sectionErrors]);
  if (state === "report" && stamp === reportStamp) return;
  reportStamp = stamp;
  if (state !== "report") go("report");
  ui.rail.hidden = !partial;
  renderReport(ui.reportRoot, report, { partial, sectionErrors, offline });
}

function errBox() {
  return h("div", { class: "err", role: "alert" });
}

function setErr(el, msg) {
  el.textContent = msg ? msg + HINT : "";
}

const views = {
  intake() {
    const wrap = h("div", { class: "intake" });
    const progress = h("div", { class: "progress" },
      h("span", {}, intakeStep < 4 ? `Step ${intakeStep + 1} of 4` : "Review"),
      [0, 1, 2, 3].map(i => h("span", { class: i <= intakeStep ? "filled" : "" })));
    const card = h("form", { class: "card question" });
    card.append(progress);
    const mount = (...nodes) => { for (const node of nodes) if (node != null && node !== false) card.append(node); };
    const err = errBox();
    const payload = () => ({
      businessName: intake.businessName.trim(),
      websiteUrl: intake.websiteUrl.trim() || null,
      location: { area: intake.location.area.trim(), zip: intake.location.zip.trim() || null },
      radiusMiles: Number(intake.radiusMiles),
      trade: intake.trade.trim(),
      services: intake.services,
      specialty: intake.specialty.trim(),
    });
    const start = async () => {
      card.querySelectorAll("button").forEach((b) => (b.disabled = true));
      setErr(err, "");
      try {
        session = await api("/api/sessions", "POST", payload());
        go("questions");
      } catch (e) {
        const detail = e.payload && e.payload.detail;
        if (Array.isArray(detail) && detail[0]) {
          const loc = (detail[0].loc || []).filter((part) => part !== "body" && typeof part === "string");
          const field = loc.length > 1 ? loc.slice(0, 2).join(".") : (loc[0] || "");
          intakeErrors = {};
          detail.forEach((item) => {
            const parts = (item.loc || []).filter((part) => part !== "body" && typeof part === "string");
            const key = parts.length > 1 ? parts.slice(0, 2).join(".") : (parts[0] || "");
            if (key) intakeErrors[key] = item.msg;
          });
          intakeStep = stepForField(String(field));
          go("intake");
          return;
        }
        setErr(err, "Could not start: " + e.message);
        card.querySelectorAll("button").forEach((b) => (b.disabled = false));
      }
    };
    const syncFields = () => {
      if (card.elements.area) intake.location.area = card.elements.area.value;
      if (card.elements.zip) intake.location.zip = card.elements.zip.value;
      if (card.elements.trade) intake.trade = card.elements.trade.value;
      if (card.elements.businessName) intake.businessName = card.elements.businessName.value;
      if (card.elements.websiteUrl) intake.websiteUrl = card.elements.websiteUrl.value;
      if (card.elements.specialty) intake.specialty = card.elements.specialty.value;
    };
    const next = () => {
      syncFields();
      intakeErrors = {};
      if (intakeStep === 0 && intake.location.area.trim().length < 2) intakeErrors["location.area"] = "Enter a neighborhood or landmark.";
      if (intakeStep === 0 && intake.location.zip && !/^\d{5}$/.test(intake.location.zip.trim())) intakeErrors["location.zip"] = "ZIP must be 5 digits.";
      if (intakeStep === 1 && intake.trade.trim().length < 2) intakeErrors.trade = "Enter your main business.";
      if (intakeStep === 1 && intake.businessName.trim().length < 1) intakeErrors.businessName = "Enter the business name.";
      if (intakeStep === 1 && intake.websiteUrl.trim() && !/^https?:\/\//.test(intake.websiteUrl.trim())) intakeErrors.websiteUrl = "Website must start with http:// or https://.";
      if (intakeStep === 2 && intake.services.length < 1) intakeErrors.services = "Add at least one service.";
      if (intakeStep === 3 && intake.specialty.trim().length < 2) intakeErrors.specialty = "Pick or type the one specialty.";
      if (Object.keys(intakeErrors).length) return go("intake");
      intakeStep += 1;
      go("intake");
    };
    const back = () => { if (intakeStep > 0) { syncFields(); intakeStep -= 1; go("intake"); } };
    card.addEventListener("submit", (e) => { e.preventDefault(); if (intakeStep < 4) next(); else start(); });
    card.addEventListener("keydown", (e) => {
      if (e.key === "Tab" && e.shiftKey && e.target === card.querySelector("input,button") && intakeStep > 0) {
        e.preventDefault();
        back();
      }
    });

    if (intakeStep === 0) {
      const area = h("input", { name: "area", maxlength: "80", value: intake.location.area, placeholder: "Lincoln Park, Chicago" });
      const zip = h("input", { name: "zip", maxlength: "5", value: intake.location.zip, placeholder: "60614", inputmode: "numeric" });
      area.addEventListener("input", () => { intake.location.area = area.value; });
      zip.addEventListener("input", () => { intake.location.zip = zip.value; });
      const rings = document.getElementById("radius-chart").content.cloneNode(true);
      const circles = rings.querySelectorAll(".ring");
      const miles = h("div", { class: "miles", role: "group", "aria-label": "Radius in miles" });
      const radiusLabel = h("p", { class: "muted" });
      function setRadius(n) {
        radiusLabel.textContent = `Compare businesses within ${n} ${n === 1 ? "mile" : "miles"}.`;
        intake.radiusMiles = n;
        circles.forEach((circle, i) => circle.classList.toggle("on", i + 1 === n));
        Array.from(miles.children).forEach((btn, i) => btn.setAttribute("aria-pressed", String(i + 1 === n)));
      }
      for (const n of [1, 2, 3]) miles.append(h("button", {
        class: "btn mile", type: "button", onclick: () => setRadius(n),
      }, `${n} mi`));
      setRadius(intake.radiusMiles);
      mount(
        h("h2", {}, "Where are you located?"),
        h("div", { class: "location-fields" },
          h("label", {}, "Neighborhood or landmark", area,
            intakeErrors["location.area"] ? h("span", { class: "err", role: "alert" }, intakeErrors["location.area"]) : null),
          h("label", {}, "ZIP ", h("span", { class: "muted" }, "(optional)"), zip,
            intakeErrors["location.zip"] ? h("span", { class: "err", role: "alert" }, intakeErrors["location.zip"]) : null)),
        h("div", { class: "radius-row" },
          h("div", {}, h("strong", {}, "Search radius"), miles, radiusLabel), rings),
        intakeErrors.radiusMiles ? h("div", { class: "err", role: "alert" }, intakeErrors.radiusMiles) : null,
      );
    } else if (intakeStep === 1) {
      const trade = h("input", { name: "trade", maxlength: "60", value: intake.trade, placeholder: "Dentist, painter, handyman, boat repair…" });
      const name = h("input", { name: "businessName", maxlength: "80", value: intake.businessName, placeholder: "Business name" });
      const site = h("input", { name: "websiteUrl", maxlength: "200", value: intake.websiteUrl, placeholder: "https:// optional" });
      trade.addEventListener("input", () => { intake.trade = trade.value; });
      name.addEventListener("input", () => { intake.businessName = name.value; });
      site.addEventListener("input", () => { intake.websiteUrl = site.value; });
      mount(
        h("h2", {}, "What's your main business?"),
        h("p", { class: "muted" }, "Name the trade, then the shop or practice. A website is optional."),
        h("label", {}, "Main business", trade),
        intakeErrors.trade ? h("div", { class: "err", role: "alert" }, intakeErrors.trade) : null,
        h("label", {}, "Business name", name),
        intakeErrors.businessName ? h("div", { class: "err", role: "alert" }, intakeErrors.businessName) : null,
        h("label", {}, "Website", site),
        intakeErrors.websiteUrl ? h("div", { class: "err", role: "alert" }, intakeErrors.websiteUrl) : null,
      );
    } else if (intakeStep === 2) {
      const box = h("input", { name: "service", "aria-label": "Add a service", maxlength: "60", placeholder: "Type a service, then Enter" });
      const add = (value) => {
        const text = value.trim();
        if (text.length < 2 || intake.services.length >= 12) {
          err.textContent = text.length < 2 ? "Use at least two characters for each service." : "Remove a service to add another one.";
          return;
        }
        if (intake.services.some((item) => item.toLowerCase() === text.toLowerCase())) return;
        intake.services.push(text);
        delete intakeErrors.services;
        go("intake");
      };
      box.addEventListener("keydown", (e) => {
        if (e.key === ",") { e.preventDefault(); add(box.value.replace(/,$/, "")); }
        if (e.key === "Enter") {
          e.preventDefault();
          if (box.value.trim()) add(box.value);
          else next();
        }
      });
      const chips = h("div", { class: "chips" }, intake.services.map((service) => h("button", {
        class: "chip", type: "button",
        onclick: () => { intake.services = intake.services.filter((item) => item !== service); go("intake"); },
      }, service + " ×")));
      const suggested = h("div", { class: "chips" }, (SUGGESTED[tradeKind(intake.trade)] || SUGGESTED.generic).map((service) => h("button", {
        class: "chip", type: "button", onclick: () => add(service),
      }, service)));
      mount(
        h("h2", {}, "What services do you offer?"),
        h("p", { class: "muted" }, "Add the menu you currently advertise. Up to 12 services."),
        chips, box, h("p", { class: "muted" }, "Suggested for this trade"), suggested,
        intakeErrors.services ? h("div", { class: "err", role: "alert" }, intakeErrors.services) : null,
      );
    } else if (intakeStep === 3) {
      const specialty = h("input", { name: "specialty", "aria-label": "Your specialty", maxlength: "120", value: intake.specialty, placeholder: EXAMPLES[tradeKind(intake.trade)] });
      specialty.addEventListener("input", () => {
        intake.specialty = specialty.value;
        Array.from(options.children).forEach(btn => btn.setAttribute("aria-pressed", String(btn.textContent === intake.specialty)));
      });
      const options = h("div", { class: "chips" }, intake.services.map((service) => h("button", {
        class: "chip", type: "button", "aria-pressed": String(intake.specialty === service),
        onclick: () => { specialty.value = service; specialty.dispatchEvent(new Event("input")); },
      }, service)));
      mount(
        h("h2", {}, "Pick the one thing you want to be known for."),
        h("p", { class: "muted" }, "Choose a service or describe your specialty in your own words."),
        options, specialty,
        h("p", { class: "muted" }, EXAMPLES[tradeKind(intake.trade)]),
        intakeErrors.specialty ? h("div", { class: "err", role: "alert" }, intakeErrors.specialty) : null,
      );
    } else {
      mount(
        h("h2", {}, `Ready to scan your ${intake.radiusMiles}-mile market?`),
        h("p", { class: "muted" }, "Research starts from this specialty and location."),
        h("p", {}, `${intake.location.area}${intake.location.zip ? " · " + intake.location.zip : ""} · ${intake.radiusMiles} mi`),
        h("p", {}, `${intake.businessName} · ${intake.trade}`),
        h("p", {}, intake.services.join(", ")),
        h("p", {}, h("strong", {}, intake.specialty)),
      );
    }

    const actions = h("div", { class: "row" },
      intakeStep > 0 ? h("button", { class: "btn", type: "button", onclick: back }, "Back") : null,
      h("button", { class: "btn primary", type: "submit" }, intakeStep < 4 ? "Next" : "Start research",
        h("span", { "aria-hidden": "true" }, "→")));
    card.append(actions, err);
    const presetBar = h("div", { class: "presets" }, presets.map((preset) => h("button", {
      class: "quiet", type: "button",
      onclick: () => {
        intake = {
          ...preset.intake,
          websiteUrl: preset.intake.websiteUrl || "",
          location: { area: preset.intake.location.area, zip: preset.intake.location.zip || "" },
          services: [...preset.intake.services],
        };
        intakeStep = 4;
        intakeErrors = {};
        go("intake");
      },
    }, "Try: " + preset.label)));
    if (intakeStep === 0) wrap.append(h("div", { class: "intro" },
      h("h2", {}, "Find your ", h("em", {}, "local edge.")),
      h("p", {}, "See how nearby businesses compete. Get a plan for your website, ads and search results built around your specialty.")));
    wrap.append(card);
    if (intakeStep === 0) {
      if (presets.length) wrap.append(presetBar);
      const watchHome = h("div", { id: "watch-home" });
      wrap.append(watchHome);
      showWatchHome(watchHome);
    }
    queueMicrotask(() => {
      const focusable = card.querySelector("input") || card.querySelector("button[type=submit]");
      focusable.focus({ preventScroll: true });
    });
    return wrap;
  },

  questions() {
    const answers = {};
    const qs = (session.questions || []).map((q) => {
      const ta = h("textarea", { "aria-label": q.text, maxlength: "500", required: "", placeholder: "Select above or write your answer" });
      answers[q.id] = ta;
      const chips = h("div", { class: "chips" }, (q.chips || []).map((c) => {
        const btn = h("button", { class: "chip", type: "button", "aria-pressed": "false" }, c);
        btn.addEventListener("click", () => {
          const items = ta.value.split(",").map(item => item.trim()).filter(Boolean);
          const selected = items.includes(c);
          const value = (selected ? items.filter(item => item !== c) : [...items, c]).join(", ");
          if (value.length > ta.maxLength) {
            ta.setCustomValidity("Use 500 characters or fewer.");
            ta.reportValidity();
            return;
          }
          ta.value = value;
          ta.dispatchEvent(new Event("input"));
        });
        return btn;
      }));
      ta.addEventListener("input", () => {
        ta.setCustomValidity(ta.value.trim() ? "" : "Choose a chip or write your own answer.");
        const items = ta.value.split(",").map(item => item.trim());
        for (const btn of chips.children) {
          const selected = items.includes(btn.textContent);
          btn.setAttribute("aria-pressed", String(selected));
          btn.classList.toggle("strike", selected && q.id === "q1");
        }
      });
      const box = h("div", { class: "q" }, h("p", {}, h("strong", {}, q.text)), chips, ta);
      if (q.id === "q2") box.append((ui.hint = h("div", { class: "hint", hidden: "" })));
      return box;
    });
    const err = errBox();
    const btn = ui.build = h("button", { class: "btn primary", type: "button" }, "Build my lane");
    btn.addEventListener("click", async () => {
      if (!answers.q1.reportValidity() || !answers.q2.reportValidity()) return;
      btn.disabled = true;
      btn.textContent = "Synthesizing with Claude…";
      setErr(err, "");
      if (!timer) startPolling();
      const id = session.sessionId;
      // A killed serverless request can leave a claimed session with no worker.
      buildDeadline = setTimeout(() => {
        stopPolling();
        ui.err.replaceChildren(h("span", {}, "This report is taking too long. "),
          h("a", { href: "?start=1" }, "Start over"), h("span", {}, " or "),
          h("a", { href: "?fallback=" + (tradeKind(intake.trade) === "dental" ? "dental" : "demo") }, "open an example report"));
      }, 300_000);
      try {
        const r = await api(`/api/sessions/${id}/complete`, "POST",
          { answers: { q1: answers.q1.value, q2: answers.q2.value } });
        if (session?.sessionId === id) showReport(r.report, { sectionErrors: r.sectionErrors });
      } catch (e) {
        if (session?.sessionId !== id || state !== "questions") return;
        if (e.status === 409) {
          if (!timer) startPolling();
          return;
        }
        clearTimeout(buildDeadline);
        btn.disabled = false;
        btn.textContent = "Build my lane";
        setErr(err, "Could not build your report. " + e.message);
      }
    });
    ui.rail = stageRail((session && session.workerStage) || "scanning_competitors");
    ui.counters = h("p", { class: "research-counters", "aria-live": "polite" }, "0 competitors · 0 reviews · 0 directories");
    ui.list = h("ul", { class: "ticker research-log", "aria-live": "polite" });
    ui.err = errBox();

    startPolling();
    return h("div", { class: "research-view" },
      h("h2", { class: "research-heading" }, "Researching ", h("em", {}, intake.location.area)),
      ui.rail,
      h("div", { class: "research-cols" },
        h("section", { class: "card follow-ups" }, h("h2", {}, "Two questions"), qs, h("div", { class: "row" }, btn), err),
        h("section", { class: "card research-log-card" },
          h("h2", {}, "Research log"),
          ui.counters, ui.list, ui.err)));
  },

  report() {
    ui.reportRoot = h("div");
    ui.err = errBox();
    ui.rail = stageRail("synthesizing_blueprints");
    const again = h("button", { class: "btn", type: "button", onclick: () => {
      if (fallback) return location.assign("?start=1");
      session = null;
      intake = emptyIntake();
      intakeStep = 0;
      intakeErrors = {};
      go("intake");
    } }, "Start over");
    return h("div", {}, ui.rail, ui.err, ui.reportRoot, h("div", { class: "row" }, again));
  },
};

async function poll() {
  if (!session) return;
  const id = session.sessionId;
  const order = ++pollOrder;
  try {
    const s = await api(`/api/sessions/${id}`, "GET");
    if (session?.sessionId !== id || order <= latestPoll) return;
    latestPoll = order;
    const done = s.workerStage === "report_ready" || s.workerStage === "error";
    if (done) stopPolling();
    if (s.report) showReport(s.report, { partial: !done, sectionErrors: s.sectionErrors });
    setErr(ui.err, s.workerStage === "error" ? s.error || "Research could not finish." : "");
    if (state !== "questions") return;
    if (s.workerStage === "error") {
      ui.build.disabled = false;
      ui.build.textContent = "Build my lane";
    }
    paintRail(s.workerStage);
    const kinds = s.evidenceByKind || {};
    const counts = `${kinds.competitor ?? 0} competitors · ${kinds.review ?? 0} reviews · ${kinds.platform ?? 0} directories`;
    if (counts !== ui.counters.textContent) ui.counters.textContent = counts;
    if (s.dynamicQ2Hint && ui.hint) {
      ui.hint.textContent = s.dynamicQ2Hint;
      ui.hint.hidden = false;
    }
    const ticker = s.liveTicker || [];
    const stamp = JSON.stringify(ticker);
    if (ui.tickerStamp === stamp) return;
    ui.tickerStamp = stamp;
    ui.list.replaceChildren(...ticker.slice().reverse().map(t => h("li", {},
      h("span", { class: "badge" }, t.kind || "source"),
      link(t.sourceUrl, t.label),
      h("span", { class: "domain" }, t.domain || hostname(t.sourceUrl)))));
  } catch (e) {
    if (session?.sessionId === id && order > latestPoll) setErr(ui.err, "Lost contact with the backend. " + e.message);
  }
}

const params = new URLSearchParams(location.search);
const fallback = params.get("fallback");
if (fallback === "demo" || fallback === "dental") {
  fetch(`fallback-${fallback}.json`).then((r) => r.json()).then((j) => showReport(j.report || j, { offline: true }))
    .catch((e) => root.replaceChildren(h("div", { class: "err" }, `Could not load fallback-${fallback}.json: ` + e.message)));
} else {
  const font = h("link", {
    rel: "stylesheet",
    href: "https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500&display=swap",
  });
  document.head.append(font);
  if (params.get("start") === "1") {
    api("/api/presets", "GET").then((rows) => { presets = rows; go("intake"); }).catch(() => go("intake"));
  } else {
    root.replaceChildren(document.getElementById("landing").content.cloneNode(true));
    showWatchHome(document.getElementById("watch-home"));
  }
}
