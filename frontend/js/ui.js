// Small DOM helpers shared by all pages: escaping, markdown, toasts, icons, view router.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// Minimal, safe markdown: paragraphs, **bold**, *italic*, `code`, bullet lists, line breaks.
// $…$ and $$…$$ become KaTeX where the page loads it (models write formulas that way); otherwise they stay as text.
function mathSegments(text) {
  const parts = [];
  if (typeof katex === "undefined") return { text, parts };
  // $$…$$ and \[…\] are display math, $…$ and \(…\) inline (models use both conventions)
  const out = text.replace(/\$\$([^$]+?)\$\$|\\\[([\s\S]+?)\\\]|\$([^$\n]+?)\$|\\\(([\s\S]+?)\\\)/g, (m, block, block2, inline, inline2) => {
    try {
      const tex = (block || block2 || inline || inline2).trim();
      parts.push(katex.renderToString(tex, { displayMode: Boolean(block || block2), throwOnError: true }));
      return `\u0000M${parts.length - 1}\u0000`;
    } catch { return m; }
  });
  return { text: out, parts };
}

function md(text) {
  const math = mathSegments(text);
  text = math.text;
  const lines = esc(text).split(/\n/);
  let html = "", inList = false;
  for (const raw of lines) {
    const line = raw
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*\s][^*]*?)\*(?!\*)/g, "$1<em>$2</em>")
      .replace(/`(.+?)`/g, "<code>$1</code>");
    const bullet = line.match(/^\s*[-•]\s+(.*)/);
    if (bullet) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${bullet[1]}</li>`;
      continue;
    }
    if (inList) { html += "</ul>"; inList = false; }
    html += line.trim() ? `<p>${line}</p>` : "";
  }
  if (inList) html += "</ul>";
  html = html.replace(/\u0000M(\d+)\u0000/g, (_, i) => math.parts[Number(i)]);
  return `<div class="md">${html}</div>`;
}

function toast(message, type = "info") {
  let root = document.getElementById("toast-root");
  if (!root) { root = document.createElement("div"); root.id = "toast-root"; root.setAttribute("role", "status"); document.body.appendChild(root); }
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  root.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

// Run an async action while showing a spinner on the button.
async function withBusy(button, fn) {
  const label = button.innerHTML;
  button.disabled = true;
  button.innerHTML = `<span class="spinner"></span> ${label}`;
  try { return await fn(); }
  catch (e) { toast(e.message, "error"); }
  finally { button.disabled = false; button.innerHTML = label; }
}

function fmtDate(iso, opts = { dateStyle: "medium", timeStyle: "short" }) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-GB", opts);
}

function fmtDay(iso) {
  return new Date(iso).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
}

function sourceChips(sources) {
  return (sources || []).map((s) =>
    `<button class="source-chip" data-doc="${s.document_id}" data-page="${s.page}" title="${esc(s.snippet || s.heading || "")}">${icon("slides")}${esc(s.label)}</button>`
  ).join("");
}

function pages(n) { return `${n} ${n === 1 ? "page" : "pages"}`; }
function plural(n, one, many) { return `${n} ${n === 1 ? one : many || one + "s"}`; }
function initials(name) { return String(name || "?").split(/\s+/).filter(Boolean).slice(-2).map((p) => p[0]).join("").toUpperCase(); }

// Segmented controls (class "segmented"): returns a setter; calls onChange(value).
function segmented(el, onChange) {
  el.addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-value]");
    if (!b || b.disabled) return;
    el.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
    onChange(b.dataset.value);
  });
}

// Stroke icons (24px grid).
const ICONS = {
  map: '<circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="5" r="2.5"/><circle cx="19" cy="19" r="2.5"/><circle cx="12" cy="12" r="2"/><path d="M7.5 12H10M13.7 10.8l3.4-4.2M13.7 13.2l3.4 4.2"/>',
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>',
  chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.1A8 8 0 1 1 21 12Z"/>',
  exam: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 3v3h6V3"/><path d="m9 13 2 2 4-4"/>',
  board: '<path d="M17 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9.5" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.9"/><path d="M16 3.1a4 4 0 0 1 0 7.8"/>',
  study: '<path d="M2 4h7a3 3 0 0 1 3 3v14a2 2 0 0 0-2-2H2z"/><path d="M22 4h-7a3 3 0 0 0-3 3v14a2 2 0 0 1 2-2h8z"/>',
  overview: '<path d="M3 3v18h18"/><path d="M8 17V10"/><path d="M13 17V6"/><path d="M18 17v-4"/>',
  problems: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6"/><path d="M12 16.5h.01"/>',
  inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5h13L22 12v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6z"/>',
  live: '<path d="M22 12h-4l-3 8L9 4l-3 8H2"/>',
  insights: '<path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7V16h8v-1.3A7 7 0 0 0 12 2z"/>',
  materials: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/><path d="M8 13h8"/><path d="M8 17h5"/>',
  agents: '<rect x="4" y="7" width="16" height="12" rx="3"/><path d="M12 3v4"/><circle cx="9" cy="13" r="1.2"/><circle cx="15" cy="13" r="1.2"/><path d="M2 12v3M22 12v3"/>',
  kb: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  slides: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M12 16v4"/><path d="M8 20h8"/>',
  send: '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0"/><path d="M12 18v4"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  sparkles: '<path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
  close: '<path d="M18 6 6 18M6 6l12 12"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  flag: '<path d="M4 22V4"/><path d="M4 4h12l-2 4 2 4H4"/>',
  circle: '<circle cx="12" cy="12" r="8"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6"/><path d="M12 17h.01"/>',
  refresh: '<path d="M20 11a8 8 0 0 0-14.7-4.3L3 9"/><path d="M3 4v5h5"/><path d="M4 13a8 8 0 0 0 14.7 4.3L21 15"/><path d="M21 20v-5h-5"/>',
  half: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor" stroke="none"/>',
  minus: '<circle cx="12" cy="12" r="8"/><path d="M8 12h8"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
  eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
  arrow: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
  panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/>',
  more: '<circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/>',
};
function icon(name, cls = "icon") {
  return `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ""}</svg>`;
}

// ---- Ink components (css/style.css) --------------------------------------------------------------------------
// The Delta mark: an ink Δ on the red seal.
function brandMark() {
  return `<span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5.2 19.2 Q9 11.5 12 4.6 Q15 11.5 18.8 19 Q12 20.5 4.8 19.2" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg></span>`;
}

// StatusPill: one vocabulary for learning signals, coverage and review states. Tone + icon + label, never colour alone.
// Learning signals never judge: "needs another look", "possible gap", "understood".
const STATUS = {
  unexplored: ["neutral", "circle", "Not explored yet"],
  unknown: ["neutral", "circle", "Not explored yet"],
  possible: ["caution", "help", "Possible gap"],
  affected: ["caution", "help", "Possible gap"],
  gap: ["attention", "flag", "Needs another look"],
  practising: ["progress", "refresh", "Practising"],
  shaky: ["progress", "refresh", "Practising"],
  understood: ["resolved", "check", "Understood"],
  mastered: ["resolved", "check", "Understood"],
  ready: ["resolved", "check", "Understood"],
  covered: ["resolved", "check", "Clearly explained"],
  partly: ["caution", "half", "Mentioned, not explained"],
  not_covered: ["attention", "minus", "No direct explanation found"],
  uncertain: ["neutral", "help", "Uncertain – needs your review"],
  draft: ["neutral", "edit", "Draft"],
  approved: ["progress", "check", "Approved"],
  published: ["resolved", "check", "Published"],
  rejected: ["neutral", "close", "Rejected"],
  open: ["attention", "flag", "Open"],
  addressed: ["resolved", "check", "Addressed"],
  checking: ["neutral", "refresh", "Checking…"],
};
function statusPill(state, label) {
  const [tone, ic, text] = STATUS[state] || ["neutral", "circle", state];
  return `<span class="status ${tone}" data-state="${esc(state)}">${icon(ic)}${esc(label || text)}</span>`;
}

// AgentState: Delia plus one plain-language line of what she is really doing.
function agentState(state, text, { still = false } = {}) {
  const fig = typeof Delia !== "undefined" ? `<span class="d-wrap">${Delia.svg(state, { still, label: `Delia: ${text}` })}</span>` : "";
  return `<span class="agent-state" data-delia="${esc(state)}">${fig}<span>${esc(text)}</span></span>`;
}

// EvidenceRow: a source, the decisive words, why it matters, and "View source".
function evidenceRow({ label, loc = "", excerpt = "", why = "", doc, page, highlight = [], status = "" }) {
  const marks = highlight?.length ? ` data-highlight="${esc(JSON.stringify(highlight))}"` : "";
  const open = doc ? `<button class="source-chip" data-doc="${doc}" data-page="${page || 1}"${marks}>${icon("eye")}View source</button>` : "";
  return `<div class="evidence"><div class="evidence-head">${status}<strong class="small">${esc(label)}</strong>
      ${loc ? `<span class="evidence-loc">${esc(loc)}</span>` : ""}<span class="spacer"></span>${open}</div>
    ${excerpt ? `<blockquote>${esc(excerpt)}</blockquote>` : ""}${why ? `<div class="why">${esc(why)}</div>` : ""}</div>`;
}

// Empty state: a quiet Delia, a serif line, one sentence.
function emptyState(title, text = "", state = "idle") {
  const fig = typeof Delia !== "undefined" ? `<div class="d-wrap">${Delia.svg(state, { still: true, label: "Delia" })}</div>` : "";
  return `<div class="empty-state">${fig}<h3>${esc(title)}</h3>${text ? `<p>${esc(text)}</p>` : ""}</div>`;
}

// Hash-based view router for the single-page apps (student and staff).
const Router = {
  views: {},
  current: null,
  titles: {},

  register(name, { title, subtitle = "", onShow } = {}) {
    this.views[name] = { onShow, loaded: false };
    this.titles[name] = { title, subtitle };
  },

  show(name, params = {}) {
    if (!this.views[name]) name = Object.keys(this.views)[0];
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
    document.querySelectorAll(".nav-item[data-view], .bottom-nav [data-view]").forEach((n) => n.classList.toggle("active", n.dataset.view === name));
    const t = this.titles[name] || {};
    document.getElementById("view-title").textContent = t.title || "";
    document.getElementById("view-subtitle").textContent = t.subtitle || "";
    document.title = `${t.title} · Delta`;
    document.body.classList.remove("nav-open");
    if (location.hash.slice(1) !== name) history.replaceState(null, "", `#${name}`);
    this.current = name;
    const view = this.views[name];
    if (view.onShow) Promise.resolve(view.onShow(params, !view.loaded)).catch((e) => toast(e.message, "error"));
    view.loaded = true;
    window.scrollTo({ top: 0 });
  },

  start(fallback) {
    window.addEventListener("hashchange", () => {
      const name = location.hash.slice(1);
      if (name && name !== this.current) this.show(name);
    });
    this.show(location.hash.slice(1) || fallback);
  },
};
