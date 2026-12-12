const storageKey = "standonbiz.watch.v1";

function node(tag, text) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  return el;
}

function read() {
  const saved = JSON.parse(localStorage.getItem(storageKey) || "[]");
  return saved.filter(item => typeof item?.name === "string" && typeof item.quote === "string"
    && URL.canParse(item.url) && new URL(item.url).protocol === "https:");
}

function action(label, update) {
  const button = node("button", label);
  button.type = "button";
  button.addEventListener("click", () => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(update(read())));
      document.dispatchEvent(new Event("watchchange"));
    } catch {
      button.textContent = "Browser storage unavailable";
    }
  });
  return button;
}

const remove = url => action("Stop watching", items => items.filter(item => item.url !== url));

export function showWatchHome(root) {
  if (!root) return;
  root.replaceChildren();
  let saved;
  try { saved = read(); } catch { return; }
  if (!saved.length) return;
  const details = node("details");
  details.append(node("summary", "Competitor watch · " + saved.length),
    node("p", "Run another report to compare excerpts from the same sources. Saved only in this browser."));
  for (const item of saved) {
    const line = node("div");
    const link = node("a", item.name + " ↗");
    link.href = item.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    line.append(link, remove(item.url));
    details.append(line);
  }
  root.append(details);
}

export function watchCompetitors(board, items, offline) {
  function paint() {
    let saved;
    try { saved = read(); } catch { saved = null; }
    items.forEach((item, i) => {
      const card = board.children[i];
      const url = card.querySelector("a")?.href;
      if (!url || !item.verbatimSnippet) return;
      const panel = card.querySelector(".watch-panel") || node("div");
      panel.className = "watch-panel";
      panel.setAttribute("aria-live", "polite");
      panel.replaceChildren();
      const previous = saved?.find(x => x.url === url);
      const save = label => action(label, rows => [...rows.filter(x => x.url !== url), {
        url, name: item.name, quote: item.verbatimSnippet, date: new Date().toLocaleDateString(), offline,
      }]);
      if (!saved) {
        panel.append(node("small", "Enable browser storage to watch this competitor."));
      } else if (!previous) {
        panel.append(save("Watch competitor"));
      } else {
        const changed = item.verbatimSnippet !== previous.quote;
        panel.append(node("strong", offline ? "Watching · offline snapshot" :
          changed ? "Source excerpt changed" : "Watching · same excerpt"));
        if (changed) {
          const details = node("details");
          details.append(node("summary", "Saved " + previous.date + (previous.offline ? " · demo" : "")),
            node("p", previous.quote));
          panel.append(details);
          if (!offline) panel.append(save("Keep latest"));
        }
        panel.append(remove(url));
      }
      card.append(panel);
    });
  }
  paint();
  board.addEventListener("watchchange", paint);
}

document.addEventListener("watchchange", () => {
  showWatchHome(document.getElementById("watch-home"));
  document.querySelector("#competitors .r-pair")?.dispatchEvent(new Event("watchchange"));
});
