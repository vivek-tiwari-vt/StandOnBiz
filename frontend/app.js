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
const STAGES = {
  scanning_competitors: "Scanning Chicago competitors", mining_reviews: "Mining reviews for friction",
  finding_platforms: "Finding trade platforms", worker_done: "Evidence collected",
  synthesizing: "Synthesizing with Claude…", report_ready: "Report ready", error: "Error",
};

let state = "intake"; // intake | questions | report
let session = null;
let report = null;
let timer = null;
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
    e.append(kid);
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
    const err = new Error(`${res.status} ${text.slice(0, 200)}`);
    try { err.payload = JSON.parse(text); } catch { err.payload = null; }
    throw err;
  }
  return res.json();
}

function fieldError(detail, field) {
  if (!Array.isArray(detail)) return "";
  const hit = detail.find((item) => (item.loc || []).includes(field) || (item.loc || []).join(".").includes(field));
  return hit ? hit.msg : "";
}

function stepForField(field) {
  const idx = STEP_FIELDS.findIndex((fields) => fields.some((name) => field === name || field.endsWith(name)));
  return idx < 0 ? 0 : idx;
}

function go(next) {
  state = next;
  clearInterval(timer);
  ui = {};
  root.replaceChildren(views[state]());
  window.scrollTo(0, 0);
}

function showReport(r) {
  if (state === "report") return;
  report = r;
  go("report");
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
    const progress = h("p", { class: "progress" }, intakeStep < 4 ? `Step ${intakeStep + 1} of 4` : "Review");
    const card = h("form", { class: "card question" });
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
    const back = () => { if (intakeStep > 0) { intakeStep -= 1; go("intake"); } };
    card.addEventListener("submit", (e) => { e.preventDefault(); if (intakeStep < 4) next(); else start(); });
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target && e.target.name !== "service") {
        e.preventDefault();
        if (intakeStep < 4) next();
        else start();
      }
      if (e.key === "Tab" && e.shiftKey && intakeStep > 0) { e.preventDefault(); back(); }
    });

    if (intakeStep === 0) {
      const area = h("input", { name: "area", value: intake.location.area, placeholder: "Lincoln Park, Burnham Harbor…" });
      const zip = h("input", { name: "zip", value: intake.location.zip, placeholder: "optional", inputmode: "numeric" });
      area.addEventListener("input", () => { intake.location.area = area.value; });
      zip.addEventListener("input", () => { intake.location.zip = zip.value; });
      const rings = h("div", { class: "rings", "aria-hidden": "true" });
      rings.innerHTML = `<svg viewBox="0 0 120 120" width="96" height="96"><circle cx="60" cy="60" r="48" class="ring ${intake.radiusMiles >= 3 ? "on" : ""}"/><circle cx="60" cy="60" r="32" class="ring ${intake.radiusMiles >= 2 ? "on" : ""}"/><circle cx="60" cy="60" r="16" class="ring ${intake.radiusMiles >= 1 ? "on" : ""}"/><circle cx="60" cy="54" r="5" class="pin"/></svg>`;
      const miles = h("div", { class: "miles", role: "group", "aria-label": "Radius in miles" },
        [1, 2, 3].map((n) => h("button", {
          class: "btn mile" + (intake.radiusMiles === n ? " on" : ""), type: "button",
          onclick: () => { intake.radiusMiles = n; go("intake"); },
        }, `${n} mi`)));
      mount(
        h("h2", {}, "Where are you located?"),
        h("p", { class: "muted" }, "Use a neighborhood or landmark, and keep the search radius to 3 miles at most."),
        h("label", {}, "Neighborhood or landmark", area),
        intakeErrors["location.area"] ? h("div", { class: "err", role: "alert" }, intakeErrors["location.area"]) : null,
        h("label", {}, "ZIP, optional", zip),
        intakeErrors["location.zip"] ? h("div", { class: "err", role: "alert" }, intakeErrors["location.zip"]) : null,
        h("div", { class: "radius-row" }, miles, rings),
        intakeErrors.radiusMiles ? h("div", { class: "err", role: "alert" }, intakeErrors.radiusMiles) : null,
      );
    } else if (intakeStep === 1) {
      const trade = h("input", { name: "trade", value: intake.trade, placeholder: "Dentist, painter, handyman, boat repair…" });
      const name = h("input", { name: "businessName", value: intake.businessName, placeholder: "Business name" });
      const site = h("input", { name: "websiteUrl", value: intake.websiteUrl, placeholder: "https:// optional" });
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
      const box = h("input", { name: "service", placeholder: "Type a service, then Enter" });
      const add = (value) => {
        const text = value.trim();
        if (!text || intake.services.length >= 12) return;
        if (intake.services.some((item) => item.toLowerCase() === text.toLowerCase())) return;
        intake.services.push(text);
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
      const specialty = h("input", { name: "specialty", value: intake.specialty, placeholder: EXAMPLES[tradeKind(intake.trade)] });
      specialty.addEventListener("input", () => { intake.specialty = specialty.value; });
      const options = h("div", { class: "chips" }, intake.services.map((service) => h("button", {
        class: "chip" + (intake.specialty === service ? " on" : ""), type: "button",
        onclick: () => { intake.specialty = service; go("intake"); },
      }, service)));
      mount(
        h("h2", {}, "Pick the one thing you want to be known for."),
        h("p", { class: "muted" }, "To be found today, specialize. Choose one service or type a tighter lane."),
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
      h("button", { class: "btn primary", type: "submit" }, intakeStep < 4 ? "Next" : "Start research"));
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
    wrap.append(progress, card, presetBar);
    queueMicrotask(() => { const focusable = card.querySelector("input,button"); if (focusable) focusable.focus(); });
    return wrap;
  },

  questions() {
    const answers = {};
    const qs = session.questions.map((q) => {
      const ta = h("textarea", { "aria-label": q.text });
      answers[q.id] = ta;
      const chips = h("div", { class: "chips" }, q.chips.map((c) => h("button", {
        class: "chip", type: "button",
        onclick: () => { ta.value = ta.value.trim() ? ta.value.trim().replace(/,$/, "") + ", " + c : c; ta.focus(); },
      }, c)));
      const box = h("div", { class: "q" }, h("p", {}, h("strong", {}, q.text)), chips, ta);
      if (q.id === "q2") box.append((ui.hint = h("div", { class: "hint", hidden: "" })));
      return box;
    });
    const err = errBox();
    const btn = h("button", { class: "btn primary", type: "button" }, "Build my lane");
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Synthesizing with Claude…";
      setErr(err, "");
      try {
        const r = await api(`/api/sessions/${session.sessionId}/complete`, "POST",
          { answers: { q1: answers.q1.value, q2: answers.q2.value } });
        showReport(r.report);
      } catch (e) {
        btn.disabled = false;
        btn.textContent = "Build my lane";
        setErr(err, "Synthesis failed: " + e.message);
      }
    });
    ui.stage = h("span", { class: "stage" });
    ui.count = h("span", { class: "muted" });
    ui.list = h("ul", { class: "ticker" });
    ui.err = errBox();
    timer = setInterval(poll, 1500);
    poll();
    return h("div", { class: "cols" },
      h("section", { class: "card" }, h("h2", {}, "Two questions"), qs, h("div", { class: "row" }, btn), err),
      h("section", { class: "card" }, h("h2", {}, "Live evidence"),
        h("div", {}, ui.stage, " · ", ui.count), ui.list, ui.err));
  },

  report() {
    const d = report.differentiation, hd = report.handout;
    const ops = d.standOutOperationally;
    const hero = h("section", { class: "card" },
      h("div", { class: "hero" },
        h("div", {}, h("h3", {}, "Today"), h("div", { class: "before" }, d.beforeOffer)),
        h("div", { class: "arrow", "aria-hidden": "true" }, "→"),
        h("div", {}, h("h3", {}, "Your lane"), h("div", { class: "lane" }, d.recommendedLane))),
      h("p", {}, d.whyThisWins),
      h("div", {}, h("h3", {}, "Stop leading with"),
        h("div", { class: "chips" }, (d.stopLeadingWith || []).map((s) => h("span", { class: "chip strike" }, s)))),
      h("div", { class: "ops" },
        [["Competitor gap", ops.competitorGap], ["Your operational edge", ops.yourOperationalEdge],
          ["Proof to show", ops.proofToShow]].map(([l, t]) => h("div", {}, h("b", {}, l), t))));

    const evidence = (x) => [h("blockquote", {}, x.verbatimSnippet), h("div", {}, link(x.sourceUrl, x.sourceTitle || hostname(x.sourceUrl)))];
    const comps = h("section", { class: "card" }, h("h2", {}, "Cited competitors gap"),
      h("div", { class: "cards" }, (report.competitors || []).map((c) => h("div", { class: "card" },
        h("h3", {}, c.name, h("span", { class: "badge" + (c.tag === "Review Friction" ? " review" : "") }, c.tag)),
        h("div", { class: "muted" }, c.area),
        h("p", {}, h("b", {}, "Leads with: "), c.leadsWith),
        h("p", {}, h("b", {}, "Gap / signal: "), c.gapOrReviewSignal),
        evidence(c)))));
    const plats = h("section", { class: "card" }, h("h2", {}, "Trade platforms"),
      h("div", { class: "cards" }, (report.platforms || []).map((p) => h("div", { class: "card" },
        h("h3", {}, p.name),
        h("p", {}, h("b", {}, "Why it matters: "), p.whyItMatters),
        h("p", {}, h("b", {}, "Publish: "), p.whatToPublish),
        evidence(p)))));

    const list = (a, tag = "ul") => h(tag, {}, (a || []).map((x) => h("li", {}, x)));
    const bullets = (a) => (a || []).map((x) => "- " + x).join("\n");
    const sections = [
      ["One-line positioning", h("p", {}, hd.oneLinePositioning), hd.oneLinePositioning],
      ["Who it's for", h("p", {}, hd.whoItIsFor), hd.whoItIsFor],
      ["Stop leading with", list(d.stopLeadingWith), bullets(d.stopLeadingWith)],
      ["5 search phrases", list(hd.searchPhrases), bullets(hd.searchPhrases)],
      ["GBP / homepage blurb", h("p", {}, hd.gbpAndHomepageBlurb), hd.gbpAndHomepageBlurb],
      ["3 FAQs", h("div", {}, (hd.faqs || []).map((f) => h("p", {}, h("b", {}, f.q), h("br"), f.a))),
        (hd.faqs || []).map((f) => `**${f.q}**\n${f.a}`).join("\n\n")],
      ["LocalBusiness JSON-LD", h("pre", {}, h("code", {}, hd.jsonLdSchema)), hd.jsonLdSchema],
      ["7-day checklist", list(hd.sevenDayActionList, "ol"),
        (hd.sevenDayActionList || []).map((x, i) => `${i + 1}. ${x}`).join("\n")],
    ];
    const full = () => "# Pick a Lane handout\n\n" + sections.map(([t, , text]) =>
      `## ${t}\n\n` + (t === "LocalBusiness JSON-LD" ? "```json\n" + text + "\n```" : text)).join("\n\n")
      + `\n\n---\n${DISCLAIMER}\n`;
    const handout = h("section", { class: "card" },
      h("div", { class: "row", style: "margin:0 0 8px;justify-content:space-between" },
        h("h2", { style: "margin:0" }, "Paste-ready handout"), copyBtn(full, "Copy full handout")),
      sections.map(([t, node, text]) => h("div", { class: "sec" },
        h("header", {}, h("h3", {}, t), copyBtn(() => text)), node)));

    const again = h("button", { class: "btn", type: "button", onclick: () => { session = report = null; intake = emptyIntake(); intakeStep = 0; intakeErrors = {}; go("intake"); } }, "Start over");
    return h("div", {}, hero, comps, plats, handout, h("div", { class: "row" }, again));
  },
};

function copyBtn(getText, label = "Copy") {
  const b = h("button", { class: "btn small", type: "button" }, label);
  b.addEventListener("click", async () => {
    const text = getText();
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = h("textarea", { style: "position:fixed;opacity:0" });
      ta.value = text;
      document.body.append(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    b.textContent = "Copied";
    setTimeout(() => (b.textContent = label), 1500);
  });
  return b;
}

async function poll() {
  const id = session.sessionId;
  try {
    const s = await api(`/api/sessions/${id}`, "GET");
    if (state !== "questions" || session.sessionId !== id) return;
    if (s.report) return showReport(s.report);
    ui.stage.textContent = STAGES[s.workerStage] || s.workerStage;
    ui.count.textContent = `${s.evidenceCount ?? 0} sources`;
    if (s.dynamicQ2Hint) { ui.hint.textContent = s.dynamicQ2Hint; ui.hint.hidden = false; }
    ui.list.replaceChildren(...(s.liveTicker || []).slice().reverse().map((t) => h("li", {},
      h("span", { class: "badge " + t.kind, style: "margin:0 6px 0 0" }, t.kind),
      link(t.sourceUrl, t.label), " ", h("span", { class: "muted" }, hostname(t.sourceUrl)))));
    setErr(ui.err, s.workerStage === "error" ? s.error || "Backend reported an error." : "");
  } catch (e) {
    if (state === "questions") setErr(ui.err, "Lost contact with the backend: " + e.message);
  }
}

if (new URLSearchParams(location.search).get("fallback") === "demo") {
  document.getElementById("offline").hidden = false;
  fetch("fallback-demo.json").then((r) => r.json()).then((j) => showReport(j.report || j))
    .catch((e) => root.replaceChildren(h("div", { class: "err" }, "Could not load fallback-demo.json: " + e.message)));
} else {
  api("/api/presets", "GET").then((rows) => { presets = rows; go("intake"); }).catch(() => go("intake"));
}
