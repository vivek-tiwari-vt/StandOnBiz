const DISCLAIMER = "Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement.";
const HINT = " Try ?fallback=demo for the offline snapshot.";
const FIELDS = [
  ["businessName", "Business name"], ["trade", "Trade"], ["chicagoArea", "Chicago area"],
  ["currentOffer", "Current offer"], ["pain", "Pain"], ["suspectedSpecialty", "Suspected specialty"],
];
const PRESETS = [
  ["Demo: Chicago boat generalist → hull holes & gelcoat", {
    businessName: "Lakefront Captain & Fiberglass", trade: "Marine services / boat repair",
    chicagoArea: "Burnham Harbor, South Loop", currentOffer: "Captaining, charters, and fiberglass",
    pain: "Ads for charters bring low-margin tire-kickers; repair calls are the profitable ones",
    suspectedSpecialty: "Fixing hull holes and gelcoat",
  }],
  ["Backup: Lincoln Park dentist → TMJ / jaw pain", {
    businessName: "Lincoln Park Family Dental", trade: "General dentist", chicagoArea: "Lincoln Park",
    currentOffer: "Cleanings, fillings, whitening, crowns",
    pain: "Competing on cleanings with every chain office on Clark St",
    suspectedSpecialty: "TMJ / jaw pain relief",
  }],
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

const root = document.getElementById("app");
document.getElementById("safety").textContent = DISCLAIMER;

const h = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  e.append(...kids.flat().filter((k) => k != null && k !== false));
  return e;
};

const hostname = (u) => { try { return new URL(u).hostname; } catch { return ""; } };
const isHttp = (u) => { try { return /^https?:$/.test(new URL(u).protocol); } catch { return false; } };
const link = (url, text) => isHttp(url)
  ? h("a", { href: url, target: "_blank", rel: "noopener" }, text || hostname(url))
  : h("span", {}, text || "");

async function api(path, method, body) {
  const res = await fetch(path, {
    method, headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error(`${res.status} ${(await res.text()).slice(0, 200)}`);
  return res.json();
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
    const inputs = FIELDS.map(([k, l]) => h("label", {}, l, h("input", { name: k, required: "" })));
    const err = errBox();
    const form = h("form", { class: "card" }, h("div", { class: "grid" }, inputs));
    const submit = h("button", { class: "btn primary", type: "submit" }, "Find my lane");
    const values = () => Object.fromEntries(FIELDS.map(([k]) => [k, form.elements[k].value.trim()]));
    const start = async () => {
      form.querySelectorAll("button").forEach((b) => (b.disabled = true));
      setErr(err, "");
      try {
        session = await api("/api/sessions", "POST", values());
        go("questions");
      } catch (e) {
        setErr(err, "Could not start: " + e.message);
        form.querySelectorAll("button").forEach((b) => (b.disabled = false));
      }
    };
    form.addEventListener("submit", (e) => { e.preventDefault(); start(); });
    const presets = PRESETS.map(([label, vals]) => h("button", {
      class: "btn", type: "button",
      onclick: () => { FIELDS.forEach(([k]) => (form.elements[k].value = vals[k])); start(); },
    }, label));
    form.append(h("div", { class: "row" }, submit, h("span", { class: "muted" }, "or"), presets), err);
    return form;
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

    const again = h("button", { class: "btn", type: "button", onclick: () => { session = report = null; go("intake"); } }, "Start over");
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
  go("intake");
}
