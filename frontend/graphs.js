function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function figure(title) {
  const graph = element("figure", "r-card r-graph");
  const caption = element("figcaption", "");
  caption.append(element("h3", "", title));
  graph.append(caption);
  return graph;
}

function competitors(rows) {
  const graph = figure("Competitors in this report");
  const plot = element("div", "r-mix");
  const ring = element("div", "r-ring");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("aria-hidden", "true");
  ring.append(svg, element("strong", "", rows.length));
  const legend = element("div", "r-legend");
  let offset = 0;
  for (const [tag, color] of [["Direct Peer", "ink"], ["Generalist Blur", "signal"], ["Review Friction", "friction"], ["Other", "ink-2"]]) {
    const count = tag === "Other" ? rows.length - offset : rows.filter(row => row.tag === tag).length;
    if (!count && tag === "Other") continue;
    const entry = element("div", "", tag);
    entry.style.borderColor = "var(--" + color + ")";
    entry.append(element("strong", "", count));
    legend.append(entry);
    if (!count) continue;
    const arc = document.createElementNS(svg.namespaceURI, "circle");
    arc.setAttribute("cx", 50);
    arc.setAttribute("cy", 50);
    arc.setAttribute("r", 42);
    arc.setAttribute("pathLength", rows.length);
    arc.setAttribute("stroke", "var(--" + color + ")");
    arc.setAttribute("stroke-dasharray", count + " " + rows.length);
    arc.setAttribute("stroke-dashoffset", -offset);
    svg.append(arc);
    offset += count;
  }
  plot.append(ring, legend);
  graph.append(plot);
  return graph;
}

function bar(label, count, max, showLimit = false) {
  const row = element("div", "r-measure");
  const track = element("div", "r-track");
  const fill = element("div", "");
  fill.style.width = Math.min(100, count / max * 100) + "%";
  track.append(fill);
  row.append(element("span", "", label), track, element("strong", "", showLimit ? count + "/" + max : count));
  return row;
}

export function renderGraphs(report) {
  const graphs = element("div", "r-graphs");
  if (report?.competitors?.length) graphs.append(competitors(report.competitors));

  const search = report?.adsBlueprint?.googleSearch;
  if (Array.isArray(search?.keywords) && Array.isArray(search.negativeKeywords)) {
    const rows = [
      ["Phrase match", search.keywords.filter(k => k.match === "phrase").length],
      ["Exact match", search.keywords.filter(k => k.match === "exact").length],
      ["Excluded", search.negativeKeywords.length],
    ];
    const max = Math.max(...rows.map(([, n]) => n));
    if (max) {
      const chart = figure("Search ad keywords");
      for (const [label, count] of rows) chart.append(bar(label, count, max));
      graphs.append(chart);
    }
  }

  const social = report?.adsBlueprint?.meta;
  const profile = report?.searchVisibility?.googleBusinessProfile;
  const limits = [
    ["Longest search headline", search?.headlines, 30],
    ["Longest search description", search?.descriptions, 90],
    ["Social headline", [social?.headline], 40],
    ["Social ad text", [social?.primaryText], 125],
    ["Profile description", [profile?.description], 750],
  ];
  const copy = figure("Characters used per field");
  copy.classList.add("r-limits");
  for (const [label, texts, limit] of limits) {
    const longest = Math.max(0, ...(texts ?? []).map(text => Array.from(text ?? "").length));
    if (longest) copy.append(bar(label, longest, limit, true));
  }
  if (copy.childElementCount > 1) graphs.append(copy);
  return graphs.childElementCount ? graphs : null;
}
