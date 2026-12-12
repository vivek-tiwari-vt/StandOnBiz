import { renderGraphs } from "./graphs.js";
import { watchCompetitors } from "./watch.js";

const safety = "Recommendation only — not legal, medical, or repair pricing advice, and no guarantee of Google or AI search placement.";

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function box(className, ...children) {
  const node = el("div", className);
  node.append(...children);
  return node;
}

const title = text => el("h3", "", text);
const label = text => el("div", "r-label", text);
const paragraph = text => el("p", "", text);
const row = (...children) => box("r-row", ...children);
const chips = items => box("r-chips", ...items.map(item => el("span", "", item)));

function list(items, className = "") {
  const ul = el("ul", className);
  ul.append(...items.map(item => el("li", "", item)));
  return ul;
}

function button(text, action) {
  const btn = el("button", "", text);
  btn.type = "button";
  btn.addEventListener("click", action);
  return btn;
}

async function writeCopy(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = el("textarea", "r-clipboard", text);
    const focus = document.activeElement;
    document.body.append(area);
    try {
      area.select();
      if (!document.execCommand("copy")) throw new Error("Copy unavailable");
    } finally {
      area.remove();
      focus?.focus({ preventScroll: true });
    }
  }
}

function copy(text, field, caption = "Copy") {
  let timer;
  const btn = button(caption, async () => {
    clearTimeout(timer);
    try {
      await writeCopy(text);
      btn.textContent = "Copied";
    } catch {
      btn.textContent = "Copy failed";
    }
    btn.removeAttribute("aria-label");
    timer = setTimeout(() => {
      btn.textContent = caption;
      if (field) btn.setAttribute("aria-label", "Copy " + field);
    }, 1500);
  });
  btn.className = "r-copy";
  btn.setAttribute("aria-live", "polite");
  if (field) btn.setAttribute("aria-label", "Copy " + field);
  return btn;
}

function field(name, value, preview) {
  const text = Array.isArray(value) ? value.join("\n") : value;
  return box("r-field", row(label(name), copy(text, name)),
    preview ?? (Array.isArray(value) ? list(value) : paragraph(text)));
}

function check(text) {
  const line = el("label", "r-check");
  const input = el("input");
  input.type = "checkbox";
  line.append(input, el("span", "", text));
  return line;
}

function source(item) {
  let url;
  try {
    url = new URL(item.sourceUrl);
  } catch {
    return el("span", "r-note", "Source unavailable");
  }
  if (url.protocol !== "https:") return el("span", "r-note", "Source unavailable");
  const link = el("a", "", "Source ↗");
  link.href = url.href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.title = item.sourceTitle || item.name;
  return row(link, el("span", "r-data", url.hostname));
}

function lane(d) {
  const ops = d.standOutOperationally;
  const table = el("dl", "r-ledger");
  for (const [name, text] of [["Gap", ops.competitorGap], ["Your edge", ops.yourOperationalEdge], ["Proof", ops.proofToShow]]) {
    table.append(el("dt", "r-label", name), el("dd", "", text));
  }
  return box("r-card", label("Before"), el("p", "r-strike", d.beforeOffer),
    el("div", "r-label r-lake", "Your lane"), el("p", "r-lane", d.recommendedLane),
    label("Why this wins"), paragraph(d.whyThisWins), label("Stop leading with"),
    box("r-strike", chips(d.stopLeadingWith)), table);
}

function evidence(items, competitors, offline) {
  if (!items.length) return paragraph("No cited sources available.");
  const board = box(competitors ? "r-pair" : "r-card");
  for (const item of items) {
    const entry = box(competitors ? "r-card" : "r-field");
    if (competitors) {
      const tag = el("span", "r-tag", item.tag);
      if (item.tag === "Generalist Blur") tag.classList.add("r-blur");
      if (item.tag === "Review Friction") tag.classList.add("r-friction");
      entry.append(tag, title(item.name), el("p", "r-note", item.area),
        label("Leads with"), paragraph(item.leadsWith), label("Gap"), paragraph(item.gapOrReviewSignal));
    } else {
      entry.append(title(item.name), paragraph(item.whyItMatters),
        label("What to publish"), paragraph(item.whatToPublish));
    }
    entry.append(el("blockquote", "", item.verbatimSnippet), source(item));
    board.append(entry);
  }
  if (!competitors) return board;
  watchCompetitors(board, items, offline);
  return box("r-stack", el("p", "r-note", "Watch competitors in this browser. Future reports compare excerpts when the same source appears. No background scans."), board);
}

function wireBlock(name, text, ...content) {
  return box("r-block", copy(text, name), ...content);
}

function website(w) {
  const h = w.hero;
  const ctas = [h.primaryCta, h.secondaryCta].filter(Boolean);
  const frame = box("r-frame",
    box("r-bar", el("span", "", "● ● ●"), el("span", "r-data", "yourdomain.com")),
    wireBlock("navigation", w.navigation.join("\n"), el("strong", "", w.navigation.join("  ·  "))),
    wireBlock("hero", [h.headline, h.subhead, ...ctas].join("\n"),
      title(h.headline), paragraph(h.subhead), chips(ctas)));
  for (const section of w.sections) {
    frame.append(wireBlock(section.title, section.title + "\n\n" + section.copy,
      title(section.title), label(section.purpose), paragraph(section.copy)));
  }
  const pages = box("r-card", title("Service pages"));
  for (const page of w.servicePages) {
    pages.append(box("r-field", el("code", "r-data", "/" + page.slug.replace(/^\//, "")),
      el("h4", "", page.title), label("Target phrase"), paragraph(page.targetPhrase), list(page.outline)));
  }
  return box("r-site", frame, box("r-stack",
    box("r-card", title("Remove from homepage"), list(w.removeFromHomepage, "r-strike"),
      title("Trust signals"), list(w.trustSignals, "r-trust")), pages));
}

function ads({ googleSearch: g, meta, testPlan }, business) {
  let offset = 0;
  const headline = el("p", "r-ad-title");
  headline.setAttribute("aria-live", "polite");
  function rotate() {
    headline.textContent = g.headlines.concat(g.headlines).slice(offset, offset + Math.min(3, g.headlines.length)).join(" | ");
    offset = (offset + 1) % (g.headlines.length || 1);
  }
  rotate();
  const path = /^\/?[\w-]+(?:\/[\w-]+)*\/?$/.test(g.landingPage) ? "/" + g.landingPage.replace(/^\//, "") : "";
  const keywords = g.keywords.map(k => k.match === "exact" ? "[" + k.phrase + "]" : '"' + k.phrase + '"');
  const table = el("table", "r-keywords");
  table.setAttribute("aria-label", "Keywords and match types");
  g.keywords.forEach(({ match }, i) => {
    const tr = table.insertRow();
    tr.insertCell().textContent = keywords[i];
    tr.insertCell().textContent = match;
  });
  const search = box("r-card", title(g.campaignName), el("p", "r-data", g.geoTarget),
    box("r-preview", row(label("Sponsored"), button("Shuffle", rotate)),
      el("span", "r-data", "yourdomain.com" + path), headline, paragraph(g.descriptions[0])),
    field("Landing page", g.landingPage),
    box("r-pair", field("Headlines", g.headlines), field("Descriptions", g.descriptions)),
    box("r-pair", field("Keywords", keywords, table),
      field("Negative keywords", g.negativeKeywords, box("r-strike", chips(g.negativeKeywords)))));
  const social = box("r-card", title("Social ad"),
    box("r-preview", box("r-byline", el("span", "r-avatar", Array.from(business)[0]),
      box("", el("strong", "", business), label("Sponsored"))),
      paragraph(meta.primaryText), box("r-creative", label("Creative idea"), paragraph(meta.creativeIdea)),
      row(el("strong", "", meta.headline), el("span", "r-cta", meta.cta))),
    label("Audience · " + meta.geoRadiusMiles + " mi"), paragraph(meta.audience));
  const timeline = box("r-card", title("Test plan"), list(testPlan.slice(0, 2), "r-timeline"));
  if (testPlan.length > 2) timeline.append(label("Further tests"), list(testPlan.slice(2)));
  return box("r-stack", search, box("r-pair", social, timeline));
}

function search(v, business, target) {
  const profile = v.googleBusinessProfile;
  const listing = box("r-card", title("Business profile"),
    field("Business name", business), field("Primary category", profile.primaryCategory),
    el("p", "r-note", "Check in your GBP dashboard."),
    field("Secondary categories", profile.secondaryCategories, chips(profile.secondaryCategories)));
  if (target) listing.append(field("Service area", target));
  listing.append(field("Description · " + Array.from(profile.description).length + "/750", profile.description),
    field("Services", profile.services, chips(profile.services)), field("Post ideas", profile.postIdeas));

  const answers = box("r-card", title("Answers for AI search"));
  const markdown = [], html = [];
  for (const { question, answer } of v.aiSearchAnswers) {
    answers.append(box("r-field", el("h4", "", question), el("blockquote", "", answer),
      el("span", "r-note", "Put this on your FAQ page word for word")));
    markdown.push("### " + question + "\n\n" + answer);
    html.push(el("h3", "", question).outerHTML, paragraph(answer).outerHTML);
  }
  answers.append(row(copy(html.join("\n"), null, "Copy as FAQ HTML"),
    copy([...markdown, safety].join("\n\n"), null, "Copy all")));
  const review = box("r-card", row(title("Review request"), copy(v.reviewAsk, "review request")),
    el("p", "r-message", v.reviewAsk));
  const listings = box("r-card", title("Listings to earn"));
  for (const item of v.citationsToEarn) {
    listings.append(box("r-field", check(item.name), paragraph(item.why), source(item)));
  }
  return box("r-stack", listing, answers, review, listings);
}

function handout(h, stop) {
  const faq = h.faqs.map(({ q, a }) => "**" + q + "**\n" + a).join("\n\n");
  const days = h.sevenDayActionList;
  const parts = [
    ["One-line positioning", h.oneLinePositioning],
    ["Who it’s for", h.whoItIsFor],
    ["Stop leading with", stop, list(stop, "r-strike")],
    ["Search phrases", h.searchPhrases],
    ["Profile and homepage blurb", h.gbpAndHomepageBlurb],
    ["FAQs", faq, box("", ...h.faqs.flatMap(({ q, a }) => [el("strong", "", q), paragraph(a)]))],
    ["LocalBusiness JSON-LD", h.jsonLdSchema, el("pre", "", h.jsonLdSchema)],
    ["7-day checklist", days, box("", ...days.map(check))],
  ];
  const full = ["# Stand on Biz handout"];
  const panel = box("r-card");
  for (const [name, value, preview] of parts) {
    panel.append(field(name, value, preview));
    let text = value;
    if (Array.isArray(value)) text = value.map(item => (value === days ? "- [ ] " : "- ") + item).join("\n");
    if (name === "LocalBusiness JSON-LD") text = "```json\n" + value + "\n```";
    full.push("## " + name, text);
  }
  full.push("---", safety);
  panel.prepend(copy(full.join("\n\n"), null, "Copy full handout"));
  return panel;
}

const observers = new WeakMap();

export function renderReport(root, report, { sectionErrors = {}, partial = false, offline = false } = {}) {
  let business = "Your business";
  try {
    const name = JSON.parse(report?.handout?.jsonLdSchema || "{}")?.name;
    if (typeof name === "string" && name.trim()) business = name.trim();
  } catch {
    // Keep the rest of the report usable if the structured data is invalid.
  }
  const sections = [
    ["lane", "Lane", "differentiation", lane],
    ["competitors", "Competitors", "competitors", items => evidence(items, true, offline)],
    ["platforms", "Where you get found", "platforms", items => evidence(items, false)],
    ["website", "Website", "websiteBlueprint", website],
    ["ads", "Ads", "adsBlueprint", data => ads(data, business)],
    ["search", "Search & AI", "searchVisibility", data => search(data, business, report.adsBlueprint?.googleSearch.geoTarget)],
    ["handout", "Handout", "handout", data => handout(data, report.differentiation?.stopLeadingWith ?? [])],
  ];
  const nav = el("nav", "r-index");
  nav.setAttribute("aria-label", "Report sections");
  const content = box("r-content");
  const page = box("lane-report", nav, content);
  if (offline || partial) {
    const status = el("div", "r-data", [offline && "Offline snapshot", partial && "Building report…"].filter(Boolean).join(" · "));
    status.setAttribute("role", "status");
    content.append(status);
  }

  const entries = sections.map(([id, name, key, render], i) => {
    const section = el("section");
    section.id = id;
    section.tabIndex = -1;
    const number = String(i + 1).padStart(2, "0");
    const jump = button(name, () => {
      section.focus({ preventScroll: true });
      section.scrollIntoView();
    });
    jump.setAttribute("aria-label", name);
    jump.prepend(el("span", "r-data", number));
    nav.append(jump);
    section.append(el("h2", "", name));
    if (sectionErrors[key]) {
      const note = el("p", "r-error", sectionErrors[key] + " Try ?fallback=demo for the offline snapshot.");
      note.setAttribute("role", "alert");
      section.append(note);
    }
    if (report?.[key] == null) {
      const skeleton = box("r-skeleton", el("span"), el("span"), el("span"));
      skeleton.setAttribute("role", "status");
      skeleton.setAttribute("aria-label", name + (sectionErrors[key] ? " unavailable" : " loading"));
      section.append(skeleton);
    } else {
      section.append(render(report[key]));
    }
    if (id === "lane") {
      const graphs = renderGraphs(report);
      if (graphs) section.append(graphs);
    }
    content.append(section);
    return { section, jump };
  });
  if (!document.getElementById("safety")?.textContent.trim()) page.append(el("footer", "r-safety", safety));
  const checked = new Set(Array.from(root.querySelectorAll(".r-check input:checked"), input => input.parentElement.textContent));
  for (const input of page.querySelectorAll(".r-check input")) {
    input.checked = checked.has(input.parentElement.textContent);
  }
  observers.get(root)?.disconnect();
  root.replaceChildren(page);
  if (!window.IntersectionObserver) return;
  const spy = new IntersectionObserver(() => {
    const active = entries.find(({ section }) => section.getBoundingClientRect().bottom > 90) ?? entries.at(-1);
    if (active.jump.hasAttribute("aria-current")) return;
    if (nav.scrollWidth > nav.clientWidth) {
      nav.scrollLeft = active.jump.offsetLeft - (nav.clientWidth - active.jump.offsetWidth) / 2;
    }
    for (const entry of entries) {
      if (entry === active) entry.jump.setAttribute("aria-current", "location");
      else entry.jump.removeAttribute("aria-current");
    }
  }, { rootMargin: "-90px 0px 0px" });
  for (const { section } of entries) spy.observe(section);
  observers.set(root, spy);
}
