// Open knowledge map: exam topics on the left, the skills they build on to the right.
// Click on any node folds the graph below it open and closed; only open nodes draw their connections.
// Hover shows an info card; a click on the card opens the side panel (explanation from the course material,
// why the agent thinks it is missing, self-assessment). On touch screens a tap folds and shows the card.
// Staff get the same map with the class on it: share of students stuck per node, nodes the analysing agent
// proposed, the draft built from the knowledge base, and the tools to edit, confirm and publish.
const CM_STATE = { gap: "Gap", affected: "Gap further down", partly: "Partly", mastered: "Mastered", unknown: "Not tested yet" };
const CM_KIND = { topic: "Exam topic", concept: "Concept", atom: "Atomic skill" };
const CM_RATING = { not_yet: "No idea", partly: "Partly", got_it: "Got it" };
// Delia's reaction to the student's own estimate, and her nudge towards the check question
const CM_DELIA = {
  // [state, what she says, the nudge when there is a check question]
  not_yet: ["unsure", "No problem, that is what the map is for. Let the tutor explain it.", "Then try the question below."],
  partly: ["explain", "Good start!", "Answer the question below to see what is still missing."],
  got_it: ["done", "Yay, you've got it!", "Can you prove it? Answer the question below."],
};
// Text with formulas (Q_net, ∮ dU, c₁²/2): subscripts, fractions and Greek via KaTeX; plain escaping as fallback.
function cmFmt(text) {
  try { return typeof MathFmt !== "undefined" ? MathFmt.prose(text) : esc(text); } catch { return esc(text); }
}

const ConceptMap = {
  courseId: null,
  data: null,
  byId: {},
  children: {},
  parents: {},
  expanded: new Set(), // open nodes: their children are on the canvas
  filterTask: null, // "1a" … shows only what that subtask needs
  openPath: [],
  selected: null,
  hovered: null,
  detail: null,
  proving: false,
  gapCursor: 0,
  view: { k: 1, x: 0, y: 0 },
  xy: {},

  init(courseId) {
    this.courseId = courseId;
    const svg = document.getElementById("cmap");
    let drag = null;
    svg.addEventListener("pointerdown", (ev) => {
      drag = { x: ev.clientX, y: ev.clientY, vx: this.view.x, vy: this.view.y, moved: false, node: ev.target.closest("[data-node]"), pid: ev.pointerId };
    });
    svg.addEventListener("pointermove", (ev) => {
      if (drag) {
        const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
        if (!drag.moved && Math.abs(dx) + Math.abs(dy) > 4) { drag.moved = true; svg.setPointerCapture(drag.pid); this.hideHover(); }
        if (drag.moved) { this.view.x = drag.vx + dx; this.view.y = drag.vy + dy; this.applyView(); }
        return;
      }
      if (ev.pointerType === "touch") return; // touch has no hover: a tap shows the card (activate)
      const node = ev.target.closest("[data-node]");
      const id = node ? Number(node.dataset.node) : null;
      if (id !== this.hovered) { this.hovered = id; this.paint(); }
      if (id !== this.muted) this.muted = null; // the pointer left the node that was just folded
      if (id) { if (id !== this.muted && (id !== this.hoverId || !this.hoverShown())) this.showHover(id); }
      else this.hideHover(300);
    });
    svg.addEventListener("pointerup", () => {
      if (!drag) return;
      const { moved, node } = drag;
      drag = null;
      if (moved) { this.persist(); return; }
      if (node) this.activate(Number(node.dataset.node));
      else { this.hideHover(); this.reset(); }
    });
    svg.addEventListener("pointerleave", (ev) => {
      if (ev.pointerType === "touch") return; // a finger lifting off is no "leave": the tapped card stays
      if (this.hovered) { this.hovered = null; this.paint(); }
      this.hideHover(300);
    });
    // the info card: hovering it keeps it open, a click opens the side panel
    const card = document.getElementById("cmap-hover");
    card.addEventListener("pointerenter", () => { clearTimeout(this.hoverT); if (this.hoverId) { this.hovered = this.hoverId; this.paint(); } });
    card.addEventListener("pointerleave", () => { this.hovered = null; this.paint(); this.hideHover(300); });
    card.addEventListener("click", () => { const id = this.hoverId; this.hideHover(); if (id) this.open(id); });
    // wheel / two-finger scroll pans; pinch or ctrl+wheel zooms (like Figma)
    svg.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      this.hideHover();
      if (ev.ctrlKey || ev.metaKey) {
        const r = svg.getBoundingClientRect();
        this.zoomAt(ev.clientX - r.left, ev.clientY - r.top, Math.exp(-ev.deltaY * 0.01));
      } else {
        this.view.x -= ev.shiftKey ? ev.deltaY : ev.deltaX;
        this.view.y -= ev.shiftKey ? 0 : ev.deltaY;
        this.applyView();
      }
      clearTimeout(this._persistT);
      this._persistT = setTimeout(() => this.persist(), 300);
    }, { passive: false });
    svg.addEventListener("keydown", (ev) => {
      const node = ev.target.closest("[data-node]");
      if (node && ev.key === "Enter" && ev.shiftKey) { ev.preventDefault(); this.open(Number(node.dataset.node)); }
      else if (node && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); this.activate(Number(node.dataset.node)); }
      if (ev.key === "Escape") this.reset();
    });
    document.getElementById("cmap-zoom").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-zoom]");
      if (!b) return;
      if (b.dataset.zoom === "fit") { this.fit(); return; }
      const r = svg.getBoundingClientRect();
      this.zoomAt(r.width / 2, r.height / 2, b.dataset.zoom === "in" ? 1.25 : 0.8);
      this.persist();
    });
    document.getElementById("cmap-fold").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-fold]");
      if (!b) return;
      this.filterTask = null;
      this.expanded = b.dataset.fold === "open" ? new Set(this.data.nodes.filter((n) => this.canFold(n.id)).map((n) => n.id)) : new Set();
      this.render();
      this.persist();
    });
    document.getElementById("cmap-tasks").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-task]");
      if (!b) return;
      this.filterTask = b.dataset.task || null;
      this.render();
      this.persist();
    });
    document.getElementById("cmap-crumbs").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-go]");
      if (b) { if (b.dataset.go === "root") this.reset(); else this.open(Number(b.dataset.go)); }
    });
    document.getElementById("cmap-jump").addEventListener("click", () => this.jumpToGap());
    document.getElementById("cmap-reset")?.addEventListener("click", () => this.resetStates());
    // the bar's two small popovers: the legend behind (i) and the rarely used actions behind (...)
    const pops = [["cmap-legend-btn", "cmap-legend"], ["cmap-more", "cmap-menu"]];
    const closePops = (except) => pops.forEach(([b, p]) => {
      if (p === except) return;
      document.getElementById(p)?.classList.add("hidden");
      document.getElementById(b)?.setAttribute("aria-expanded", "false");
    });
    for (const [btn, pop] of pops) {
      document.getElementById(btn)?.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const el = document.getElementById(pop), open = el.classList.contains("hidden");
        closePops(pop);
        el.classList.toggle("hidden", !open);
        ev.currentTarget.setAttribute("aria-expanded", String(open));
      });
    }
    document.getElementById("cmap-menu")?.addEventListener("click", () => closePops());
    document.addEventListener("click", (ev) => { if (!ev.target.closest(".om-pop-wrap")) closePops(); });
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closePops(); });
    document.getElementById("cmap-staff")?.addEventListener("click", (ev) => this.onStaffBar(ev));
    document.getElementById("cmap-detail").addEventListener("click", (ev) => this.onDetailClick(ev));
    document.getElementById("cmap-detail").addEventListener("submit", (ev) => this.onSubmit(ev));
    window.addEventListener("resize", () => { if (Router.current === "map" && this.data) this.render(); });
  },

  async load() {
    this.data = await api(`/courses/${this.courseId}/concept-map`);
    this.byId = Object.fromEntries(this.data.nodes.map((n) => [n.id, n]));
    this.children = {};
    this.parents = {};
    this.data.nodes.forEach((n) => { this.children[n.id] = []; this.parents[n.id] = []; });
    this.data.edges.forEach(([p, c]) => { if (this.children[p] && this.parents[c]) { this.children[p].push(c); this.parents[c].push(p); } });
    this.staff = this.data.course.students != null;
    document.getElementById("cmap")?.classList.toggle("staff", this.staff);
  },

  async show({ focus } = {}) {
    await this.load();
    const svg = document.getElementById("cmap");
    this.renderStaffBar();
    if (!this.data.nodes.length) {
      svg.innerHTML = "";
      document.getElementById("cmap-empty").textContent = this.staff
        ? "No map yet. Build the first one from your knowledge base."
        : this.data.approved === false
          ? "The lecturer is still reviewing the map for this course." : "No concept map for this course yet.";
      if (this.staff && !this.building) this.openBuild();
      return;
    }
    document.getElementById("cmap-empty").textContent = "";
    const saved = this.restore();
    if (focus) { // "Show on my knowledge map": open the topics above the gap
      this.filterTask = null;
      this.openTo(focus);
    }
    svg.innerHTML = ""; // a fresh course starts a fresh drawing
    this.render();
    if (saved?.view) { this.view = saved.view; this.applyView(); }
    const target = focus || saved?.selected;
    if (target && this.byId[target]) await this.open(target);
    else this.reset();
  },

  // --- persistence: the map looks the way you left it ---------------------------------------------
  storeKey() {
    const uid = (typeof Session !== "undefined" && Session.user?.id) || "me";
    return `cmap2:${this.courseId}:${uid}`; // v2: every node folds, not only topics
  },

  persist() {
    try {
      localStorage.setItem(this.storeKey(), JSON.stringify({
        expanded: [...this.expanded], filterTask: this.filterTask, selected: this.selected, view: this.view,
      }));
    } catch { /* storage may be unavailable; the map still works */ }
  },

  restore() {
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(this.storeKey()) || "null"); } catch { saved = null; }
    if (saved && Array.isArray(saved.expanded)) {
      this.expanded = new Set(saved.expanded.filter((id) => this.byId[id] && this.canFold(id)));
      this.filterTask = this.data.tasks?.some((t) => t.label === saved.filterTask) ? saved.filterTask : null;
      return saved;
    }
    // first visit: every node that leads to a gap is open, the rest stays folded
    this.expanded = new Set(this.data.nodes.filter((n) => this.canFold(n.id) && ["gap", "affected"].includes(this.tone(n))).map((n) => n.id));
    this.filterTask = null;
    return null;
  },

  // --- selection ----------------------------------------------------------------------------------
  activate(id) { // click: fold the graph below the node; the side panel opens from the info card
    if (this.canFold(id)) {
      if (this.expanded.has(id)) this.expanded.delete(id);
      else this.expanded.add(id);
      this.render();
      this.persist();
    }
    // with a mouse the card would cover the opened graph: it comes back once the pointer leaves the node.
    // Touch has no hover, so a tap shows the card (its only way into the side panel).
    if (matchMedia("(hover: none)").matches) this.showHover(id, { force: true });
    else { this.muted = id; this.hideHover(); }
  },

  canFold(id) { return !this.filterTask && (this.children[id] || []).length > 0; },

  openTo(id) { this.ancestorsOf(id).forEach((a) => this.expanded.add(a)); }, // every node above it opens

  async open(id) {
    this.selected = id;
    this.proving = false;
    this.paint();
    this.keepVisible(id);
    this.persist();
    const drawer = document.getElementById("cmap-detail");
    drawer.classList.add("open");
    this.panel = "node";
    this.editing = null;
    if (!this.detail || this.detail.id !== id) {
      drawer.innerHTML = `<div class="row between"><span class="small muted">${CM_KIND[this.byId[id]?.kind] || ""}</span><button class="btn ghost icon-only small" data-close aria-label="Close">${icon("close")}</button></div>
        <h3 style="margin:4px 0 8px">${esc(this.byId[id]?.title || "")}</h3><div class="om-loading small muted">Preparing the explanation…</div>`;
    }
    const d = await api(`/concepts/${id}`);
    if (this.selected !== id) return; // another node was clicked meanwhile
    this.detail = d;
    this.openPath = d.path.map((p) => p.id);
    this.renderCrumbs();
    if (this.staff) { await this.renderStaffDetail(d); return; }
    this.renderDetail(d);
    this.linkAnalysis(d);
  },

  // an existing step-by-step analysis of that upload beats "analyse it again"
  async linkAnalysis(d) {
    const upload = (d.evidence || []).find((e) => e.source === "upload");
    if (!upload?.task_id) return;
    try {
      const a = await api(`/courses/${this.courseId}/analyses/latest?task_id=${upload.task_id}`);
      const link = document.getElementById("om-analysis-link");
      if (link && this.selected === d.id) { link.href = `/pages/analysis.html?id=${a.id}`; link.textContent = "See your analysis →"; }
    } catch { /* 404: no analysis yet, keep the link to start one */ }
  },

  reset() {
    this.selected = null;
    this.detail = null;
    this.panel = null;
    this.editing = null;
    this.openPath = [];
    this.paint();
    this.renderCrumbs();
    this.persist();
    document.getElementById("cmap-detail").classList.remove("open");
  },

  panelFocus(selector) { // keep the panel where the student is working, e.g. the check question after "Got it"
    const el = selector && document.querySelector(`#cmap-detail ${selector}`);
    if (!el) return;
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    el.focus({ preventScroll: true });
  },

  // --- graph helpers ------------------------------------------------------------------------------
  walk(id, next) {
    const seen = new Set(), todo = [id];
    while (todo.length) for (const n of next[todo.pop()] || []) if (!seen.has(n)) { seen.add(n); todo.push(n); }
    return seen;
  },

  ancestorsOf(id) { return [...this.walk(id, this.parents)]; },

  lineage(id) { // the node, everything it builds on, everything that needs it
    return new Set([id, ...this.walk(id, this.children), ...this.walk(id, this.parents)]);
  },

  // which nodes are on the canvas right now
  visibleIds() {
    if (this.filterTask) { // only the topics and nodes this subtask needs
      const vis = new Set();
      const t = this.data.tasks.find((x) => x.label === this.filterTask);
      for (const id of t?.nodes || []) {
        vis.add(id);
        this.walk(id, this.children).forEach((c) => vis.add(c));
        this.walk(id, this.parents).forEach((p) => vis.add(p));
      }
      return vis;
    }
    // a node is on the canvas while an open path leads to it (shared nodes have several parents)
    const vis = new Set(this.data.roots), todo = [...this.data.roots];
    while (todo.length) {
      const id = todo.pop();
      if (!this.expanded.has(id)) continue;
      for (const c of this.children[id] || []) if (!vis.has(c)) { vis.add(c); todo.push(c); }
    }
    return vis;
  },

  edgeVisible(p, c, vis) {
    if (!vis.has(p) || !vis.has(c)) return false;
    if (this.filterTask) return true;
    return this.expanded.has(p); // a folded node draws no lines
  },

  pct(share) { return `${Math.round((share || 0) * 100)} %`; },

  status(n) {
    const fold = this.canFold(n.id)
      ? `${this.expanded.has(n.id) ? "▾" : "▸"} ${this.children[n.id].length} building blocks · ` : "";
    if (this.staff) { // the class on this node: how many are stuck here, or here and below
      const N = this.data.course.students;
      if (n.draft) return fold + "draft · not published";
      if (n.status === "proposed") return `new · ${plural(n.students_with_gap, "student")}`;
      if (n.kind === "atom" || !this.children[n.id].length) return n.students_with_gap ? `${n.students_with_gap} of ${N} students · ${this.pct(n.gap_share)}` : "";
      return fold + (n.students_below ? `${n.students_below} of ${N} stuck here or below` : "no gaps");
    }
    const p = n.progress;
    if (n.state === "gap") return fold + "Gap – start here";
    if (n.state === "affected") return fold + `${plural(p.gaps, "gap")} below`;
    if (n.state === "partly") return fold + "Partly understood";
    if (n.state === "mastered") return fold + "Mastered";
    return n.kind === "atom" ? "" : fold + `${p.mastered}/${p.total} mastered`;
  },

  tone(n) {
    if (!this.staff) return n.state;
    return n.students_with_gap ? "gap" : n.students_below ? "affected" : "unknown";
  },

  // --- layout -------------------------------------------------------------------------------------
  // columns come from the whole map (stable x); rows only from what is visible (compact y)
  layout(W, H, vis) {
    const nodes = this.data.nodes;
    const depth = {};
    const longest = (id) => depth[id] ?? (depth[id] = this.parents[id].length ? 1 + Math.max(...this.parents[id].map(longest)) : 0);
    nodes.forEach((n) => longest(n.id));
    const conceptDepths = nodes.filter((n) => n.kind !== "atom" && n.kind !== "topic").map((n) => depth[n.id]);
    const lastConcept = Math.max(1, ...conceptDepths);
    const col = {};
    nodes.forEach((n) => {
      col[n.id] = n.kind === "topic" || !this.parents[n.id].length ? 0
        : n.kind === "atom" ? lastConcept + 1 : Math.min(Math.max(1, depth[n.id]), lastConcept);
    });
    const ncols = Math.max(...Object.values(col)) + 1;
    const cols = Array.from({ length: ncols }, () => []);
    nodes.forEach((n) => { if (vis.has(n.id)) cols[col[n.id]].push(n.id); });
    const pos = {};
    cols.forEach((c) => c.forEach((id, i) => { pos[id] = i / Math.max(1, c.length - 1); }));
    const bary = (id, rel) => { const r = rel[id].filter((x) => pos[x] !== undefined); return r.length ? r.reduce((s, x) => s + pos[x], 0) / r.length : pos[id]; };
    for (let sweep = 0; sweep < 6; sweep++) {
      const order = sweep % 2 ? [...cols.keys()].reverse() : [...cols.keys()];
      for (const c of order) {
        if (c === 0 && sweep % 2 === 0) continue; // topics keep their order
        const rel = sweep % 2 ? this.children : this.parents;
        cols[c].sort((a, b) => bary(a, rel) - bary(b, rel));
        cols[c].forEach((id, i) => { pos[id] = i / Math.max(1, cols[c].length - 1); });
      }
    }
    const padL = 70, padR = Math.min(260, W * 0.2), top = this.topPad || 146, bottom = 50;
    H = Math.max(H, top + bottom + 44 * Math.max(...cols.map((c) => c.length)));
    const step = ncols > 1 ? (W - padL - padR) / (ncols - 1) : 0;
    const xy = {};
    cols.forEach((c, ci) => {
      const gap = Math.min(110, (H - top - bottom) / Math.max(1, c.length));
      const start = top + ((H - top - bottom) - gap * c.length) / 2; // short columns sit centred
      c.forEach((id, i) => { xy[id] = { x: padL + ci * step, y: start + gap * (i + 0.5) }; });
    });
    return { xy, cols, step, height: H };
  },

  radius(n) {
    if (n.kind === "topic") return 13 + Math.min(9, Math.sqrt(n.progress.total) * 1.6);
    if (n.kind === "atom") return 6;
    return 8 + Math.min(5, Math.sqrt(n.progress.total));
  },

  edgePath(p, c) {
    const a = this.xy[p], b = this.xy[c];
    const ra = this.radius(this.byId[p]), rb = this.radius(this.byId[c]), dx = Math.max(40, (b.x - a.x) * 0.5);
    return `M${a.x + ra},${a.y} C${a.x + ra + dx},${a.y} ${b.x - rb - dx},${b.y} ${b.x - rb},${b.y}`;
  },

  nodeInner(n) {
    const r = this.radius(n);
    const lines = this.wrap(n.title, n.kind === "topic" ? 22 : 24);
    const sub = this.status(n);
    const self = n.self_rating === "got_it" ? `<circle class="self" cx="${r * 0.72}" cy="${-r * 0.72}" r="3.5"/>` : "";
    return `<circle class="halo" r="${r + 7}"/><circle class="dot" r="${r}"/>${self}
      <text x="${r + 8}" y="${-(lines.length - 1) * 7 + (sub ? -4 : 4)}">${lines.map((l, i) => `<tspan x="${r + 8}" dy="${i ? 14 : 0}" class="t">${esc(l)}</tspan>`).join("")}${sub ? `<tspan x="${r + 8}" dy="14" class="s">${esc(sub)}</tspan>` : ""}</text>`;
  },

  // --- rendering: keyed, so folding animates instead of redrawing --------------------------------
  render() {
    const svg = document.getElementById("cmap");
    const wrap = document.getElementById("cmap-wrap");
    wrap.style.height = `${Math.max(480, window.innerHeight - wrap.getBoundingClientRect().top)}px`;
    const W = Math.max(svg.clientWidth, 1000), H = Math.max(svg.clientHeight, 640);
    // the bar above the map (path, staff tools, task filter) decides where the drawing starts
    this.renderCrumbs();
    this.renderTasks();
    this.renderStaffBar();
    const bar = document.querySelector("#cmap-wrap .om-bar-top");
    this.topPad = Math.max(146, bar && bar.offsetHeight ? bar.offsetTop + bar.offsetHeight + 58 : 0);
    const vis = this.visibleIds();
    const prev = this.xy || {};
    const { xy, cols, step, height } = this.layout(W, H, vis);
    this.xy = xy;
    this.world = { w: W, h: height };

    if (!svg.querySelector("#cmap-world")) {
      svg.innerHTML = `<g id="cmap-world"><g class="om-heads"></g><g class="om-edges"></g><g class="om-nodes"></g></g>`;
    }
    const heads = cols.map((c, i) => (c.length ? (i === 0 ? "Exam topics" : i === cols.length - 1 ? "Skills" : cols.length > 3 && i > 1 ? "Foundations" : "Concepts") : ""));
    svg.querySelector(".om-heads").innerHTML = heads.map((h, i) => h ? `<text class="om-head" x="${70 + i * step}" y="${(this.topPad || 146) - 24}">${h.toUpperCase()}</text>` : "").join("");

    // nodes: move existing ones, grow new ones out of their parent, fade removed ones
    const layer = svg.querySelector(".om-nodes");
    const existing = new Map([...layer.querySelectorAll(".om-node")].map((g) => [Number(g.dataset.node), g]));
    for (const [id, g] of existing) {
      if (!vis.has(id)) { g.classList.add("leaving"); setTimeout(() => g.remove(), 320); existing.delete(id); }
    }
    for (const n of this.data.nodes) {
      if (!vis.has(n.id)) continue;
      const { x, y } = xy[n.id];
      const cls = `om-node kind-${n.kind} state-${this.tone(n)}${n.status === "proposed" ? " proposed" : ""}${n.draft ? " draft" : ""}`;
      // staff: the more of the class is stuck here, the stronger the colour
      const heat = this.staff ? Math.min(1, (n.students_with_gap ? n.gap_share : n.below_share || 0) * 2.5).toFixed(2) : 1;
      let g = existing.get(n.id);
      if (g && !g.classList.contains("leaving")) {
        g.setAttribute("class", cls);
        g.innerHTML = this.nodeInner(n);
        g.style.transform = `translate(${x}px, ${y}px)`;
        g.style.setProperty("--heat", heat);
      } else {
        const from = this.parents[n.id].map((p) => prev[p] || xy[p]).find(Boolean) || { x, y };
        layer.insertAdjacentHTML("beforeend", `<g class="${cls} entering" data-node="${n.id}" tabindex="0" role="button" aria-label="${esc(n.title)}" style="--heat:${heat}; transform: translate(${from.x}px, ${from.y}px)">${this.nodeInner(n)}</g>`);
        g = layer.lastElementChild;
        requestAnimationFrame(() => requestAnimationFrame(() => { g.classList.remove("entering"); g.style.transform = `translate(${x}px, ${y}px)`; }));
      }
    }

    // edges: existing ones follow the nodes, new ones draw themselves in once the nodes have arrived
    const edgeLayer = svg.querySelector(".om-edges");
    const old = new Map([...edgeLayer.querySelectorAll(".om-edge")].map((e) => [`${e.dataset.p}-${e.dataset.c}`, e]));
    const keep = new Set();
    for (const [p, c] of this.data.edges) {
      if (!this.edgeVisible(p, c, vis)) continue;
      const key = `${p}-${c}`, d = this.edgePath(p, c);
      keep.add(key);
      const e = old.get(key);
      if (e) { e.setAttribute("d", d); e.style.d = `path("${d}")`; continue; }
      edgeLayer.insertAdjacentHTML("beforeend", `<path class="om-edge drawing" data-p="${p}" data-c="${c}" d="${d}" pathLength="1"/>`);
      const ne = edgeLayer.lastElementChild;
      setTimeout(() => ne.classList.add("drawn"), 260);
      setTimeout(() => ne.classList.remove("drawing", "drawn"), 900);
    }
    for (const [key, e] of old) if (!keep.has(key)) { e.classList.add("leaving"); setTimeout(() => e.remove(), 300); }

    this.applyView();
    this.paint();
    this.renderLegend();
    this.renderCrumbs();
  },

  wrap(text, max) {
    const words = text.split(/\s+/), lines = [""];
    for (const w of words) {
      if ((lines[lines.length - 1] + " " + w).trim().length > max && lines[lines.length - 1]) lines.push(w);
      else lines[lines.length - 1] = (lines[lines.length - 1] + " " + w).trim();
    }
    return lines.length > 2 ? [lines[0], lines.slice(1).join(" ").slice(0, max - 1) + "…"] : lines;
  },

  // highlight: hovered node wins, else the selected one; gap paths stay red
  paint() {
    const svg = document.getElementById("cmap");
    const focus = this.hovered ?? this.selected;
    const lit = focus ? this.lineage(focus) : null;
    svg.classList.toggle("has-focus", !!lit);
    svg.querySelectorAll(".om-node").forEach((g) => {
      const id = Number(g.dataset.node);
      g.classList.toggle("lit", !!lit && lit.has(id));
      g.classList.toggle("selected", id === this.selected);
    });
    const bad = (id) => ["gap", "affected"].includes(this.tone(this.byId[id]));
    svg.querySelectorAll(".om-edge").forEach((e) => {
      const p = Number(e.dataset.p), c = Number(e.dataset.c);
      e.classList.toggle("lit", !!lit && lit.has(p) && lit.has(c));
      e.classList.toggle("bad", bad(p) && bad(c));
    });
  },

  // --- hover preview ------------------------------------------------------------------------------
  showHover(id, { force = false } = {}) {
    const card = document.getElementById("cmap-hover");
    clearTimeout(this.hoverT);
    if (!id || (!force && matchMedia("(hover: none)").matches)) { this.hideHover(); return; }
    const n = this.byId[id], p = this.xy[id];
    if (!n || !p) return;
    this.hoverId = id;
    const first = (n.description || "").split(/(?<=[.!?])\s/)[0];
    card.innerHTML = `<div class="t">${esc(n.title)}</div>
      <div class="row"><span class="pill cm-pill state-${this.tone(n)}">${this.staff ? (this.status(n) || "No gaps") : CM_STATE[n.state]}</span>
      ${n.self_rating ? `<span class="pill om-self">You: ${CM_RATING[n.self_rating]}</span>` : ""}</div>
      ${first ? `<div class="d">${cmFmt(first)}</div>` : ""}<div class="h">Click here for details →</div>`;
    const sx = this.view.x + p.x * this.view.k, sy = this.view.y + p.y * this.view.k;
    const r = this.radius(n) * this.view.k;
    card.style.left = `${Math.max(8, sx - 20)}px`;
    card.style.top = `${sy + r + 14}px`;
    card.classList.add("show");
  },

  hideHover(delay = 0) { // with a delay the pointer can still move from the node onto the card
    clearTimeout(this.hoverT);
    const hide = () => { document.getElementById("cmap-hover")?.classList.remove("show"); this.hoverId = null; };
    if (delay) this.hoverT = setTimeout(hide, delay); else hide();
  },

  hoverShown() { return document.getElementById("cmap-hover")?.classList.contains("show"); },

  fit() { // whole map in view
    const svg = document.getElementById("cmap");
    const k = Math.min(1, svg.clientWidth / this.world.w, svg.clientHeight / this.world.h);
    this.view = { k, x: (svg.clientWidth - this.world.w * k) / 2, y: 0 };
    this.animateView();
    this.persist();
  },

  animateView() {
    const g = document.getElementById("cmap-world");
    g?.classList.add("om-anim");
    this.applyView();
    setTimeout(() => g?.classList.remove("om-anim"), 320);
  },

  // the drawer covers the right side: slide the map so the selected node stays in view
  keepVisible(id) {
    const svg = document.getElementById("cmap"), p = this.xy?.[id];
    if (!p) return;
    const W = svg.clientWidth, drawer = W > 760 ? 420 : 0;
    const sx = this.view.x + p.x * this.view.k, room = W - drawer - 260;
    if (sx > room) { this.view.x -= sx - room; this.animateView(); }
  },

  applyView() {
    const g = document.getElementById("cmap-world");
    if (g) g.setAttribute("transform", `translate(${this.view.x},${this.view.y}) scale(${this.view.k})`);
  },

  zoomAt(px, py, factor) {
    const k = Math.min(3, Math.max(0.4, this.view.k * factor));
    const f = k / this.view.k;
    this.view = { k, x: px - (px - this.view.x) * f, y: py - (py - this.view.y) * f };
    this.applyView();
  },

  renderCrumbs() {
    const el = document.getElementById("cmap-crumbs");
    if (!this.data) return;
    el.innerHTML = `<button class="crumb" data-go="root">${esc(this.data.course.title)}</button>` +
      this.openPath.map((id, i) => `<span class="sep">›</span><button class="crumb ${i === this.openPath.length - 1 ? "current" : ""}" data-go="${id}">${esc(this.byId[id]?.title || "")}</button>`).join("");
  },

  renderTasks() {
    const el = document.getElementById("cmap-tasks");
    const tasks = this.data.tasks || [];
    el.classList.toggle("hidden", !tasks.length);
    el.innerHTML = `<span class="small muted">Task</span>` +
      `<button class="om-chip ${this.filterTask ? "" : "active"}" data-task="">All</button>` +
      tasks.map((t) => `<button class="om-chip ${this.filterTask === t.label ? "active" : ""}" data-task="${esc(t.label)}">${esc(t.label)}</button>`).join("");
  },

  // Back to the start: every node grey ("Not tested yet"). Only this student's own states are removed.
  async resetStates() {
    if (!confirm("Reset your whole map? Every node goes back to \"Not tested yet\". Your ratings, proofs and notes on the nodes are removed. This cannot be undone.")) return;
    try {
      await api(`/courses/${this.courseId}/concept-map/reset`, { method: "POST" });
      this.reset(); // closes the side panel
      await this.load();
      this.render();
      toast("Your map is reset");
      if (typeof Onboarding !== "undefined") Onboarding.afterReset(); // grey again: Delia asks what you can already do
    } catch (e) { toast(e.message, "error"); }
  },

  renderLegend() {
    const gaps = this.data.nodes.filter((n) => n.state === "gap").length;
    const jump = document.getElementById("cmap-jump");
    jump.classList.toggle("hidden", this.staff || !gaps);
    jump.textContent = gaps > 1 ? `Jump to my gaps (${gaps})` : "Jump to my gap";
    // Reset only makes sense once something on the map has a state or a self-rating
    const touched = this.data.nodes.some((n) => n.state !== "unknown" || n.self_rating);
    document.getElementById("cmap-reset")?.classList.toggle("hidden", this.staff || !touched);
    const c = this.data.course;
    const summary = this.staff
      ? `${plural(c.students, "student")} · ${c.students_stuck} with at least one gap`
      : `${c.mastered} of ${c.total} mastered`;
    const items = this.staff
      ? `<span class="cm-legend state-gap"><i></i>Stuck here</span><span class="cm-legend state-affected"><i></i>Stuck below</span>
         <span class="cm-legend is-proposed"><i></i>New from students</span>${c.drafts ? `<span class="cm-legend is-draft"><i></i>Draft</span>` : ""}`
      : ["gap", "affected", "partly", "mastered"].map((s) => `<span class="cm-legend state-${s}"><i></i>${CM_STATE[s]}</span>`).join("");
    const progress = document.getElementById("cmap-progress");
    if (progress) { // student bar: the progress stays visible, the legend sits behind (i)
      progress.textContent = summary;
      document.getElementById("cmap-legend").innerHTML = items;
    } else {
      document.getElementById("cmap-legend").innerHTML = `<span class="small muted">${summary}</span>${items}`;
    }
  },

  jumpToGap() {
    const gaps = this.data.nodes.filter((n) => n.state === "gap");
    if (!gaps.length) return;
    const id = gaps[this.gapCursor++ % gaps.length].id;
    this.filterTask = null;
    this.openTo(id);
    this.render();
    this.open(id);
  },

  // --- side panel ---------------------------------------------------------------------------------
  renderDetail(d) {
    const n = this.byId[d.id] || {};
    const others = (n.also_in || []).filter((p) => !this.openPath.includes(p.id));
    const practice = d.kind !== "atom" ? this.practiceTarget(d.id) : null;
    const ex = d.explanation || {};
    const upload = (d.evidence || []).find((e) => e.source === "upload");
    const chats = (d.evidence || []).filter((e) => e.source !== "upload");
    const agent = this.staff ? null : d.state;
    // after any estimate the check question is open (Delia asks for it); without one, a button offers it
    const unproven = d.check_question && !d.proven;
    const showProof = unproven && (d.self_rating || this.proving);
    const [mood, says, nudge] = CM_DELIA[d.self_rating] || [];
    const delia = !this.staff && mood && !d.proven && typeof Delia !== "undefined"
      ? `<div class="om-delia"><div class="delia-stage" data-delia="${mood}">${Delia.svg(mood, { drawn: this.justRated, label: `Delia, ${mood}` })}</div>
          <div class="om-delia-says">${esc(says)}${unproven ? ` <strong>${esc(nudge)}</strong>` : ""}</div></div>` : "";
    this.justRated = false;
    document.getElementById("cmap-detail").innerHTML = `
      <div class="row between"><span class="small muted">${CM_KIND[d.kind]}</span>
        <button class="btn ghost icon-only small" data-close aria-label="Close">${icon("close")}</button></div>
      <h3 style="margin:4px 0 8px">${esc(d.title)}</h3>
      <div class="row om-status">
        ${agent ? `<span class="pill cm-pill state-${agent}">${CM_STATE[agent]}${agent === "mastered" && !d.proven ? " · not proven yet" : ""}</span>` : ""}
        ${d.self_rating ? `<span class="pill om-self">You: ${CM_RATING[d.self_rating]}</span>` : ""}
      </div>

      <section class="om-sec">
        <div class="om-label">What it is</div>
        <div class="om-explain">${cmFmt(ex.text || d.description || "")}</div>
        ${ex.sources?.length ? `<div class="row" style="margin-top:8px">${sourceChips(ex.sources)}</div>` : ""}
        ${d.kind !== "atom" ? `<div class="small muted" style="margin-top:8px">${d.progress.mastered} of ${d.progress.total} building blocks mastered${d.progress.gaps ? ` · ${plural(d.progress.gaps, "gap")}` : ""}${n.exam?.length ? ` · needed in ${n.exam.join(", ")}` : ""}</div>` : n.exam?.length ? `<div class="small muted" style="margin-top:8px">Needed in ${n.exam.join(", ")}</div>` : ""}
      </section>

      ${upload || chats.length ? `
      <section class="om-sec om-why">
        <div class="om-label">Why the agent thinks this is missing</div>
        ${upload ? `
          <div class="small muted">Your upload · Task ${upload.task ?? "?"}, step ${upload.step}${upload.at ? ` · ${fmtDate(upload.at, { day: "numeric", month: "short" })}` : ""}</div>
          ${upload.step_text ? `<blockquote class="om-quote">${cmFmt(upload.step_text)}</blockquote>` : ""}
          <div class="om-explain">${cmFmt(upload.explanation)}</div>
          <div class="row between small" style="margin-top:6px">
            ${upload.confidence != null ? `<span class="muted">Agent confidence ${Math.round(upload.confidence * 100)} %</span>` : "<span></span>"}
            ${upload.task_id ? `<a id="om-analysis-link" href="/pages/analysis.html?task=${upload.task_id}">Analyse this task in detail →</a>` : ""}
          </div>` : ""}
        ${chats.length ? `<ul class="small om-chatlist">${chats.map((c) => `<li><span class="muted">${c.source === "tutor chat" ? "You asked the tutor" : c.source === "study pal" ? "You told Study Pal" : esc(c.source)}${c.at ? ` · ${fmtDate(c.at, { day: "numeric", month: "short" })}` : ""}:</span> ${cmFmt(c.text)}${c.confirmed ? ` <span class="muted">· you confirmed it</span>` : ""}</li>`).join("")}</ul>` : ""}
      </section>` : ""}

      ${this.staff ? "" : `
      <section class="om-sec">
        <div class="om-label">How well do you understand it?</div>
        <div class="segmented om-rate" role="group" aria-label="Your own estimate">
          ${Object.entries(CM_RATING).map(([k, v]) => `<button data-rate="${k}" class="${d.self_rating === k ? "active" : ""}">${v}</button>`).join("")}
        </div>
        <div class="small muted" style="margin-top:6px">${d.check_question ? "Your estimate colours the map. One right answer below proves it." : "Your estimate colours the map, so you see where to look again."}</div>
        ${delia}
        ${showProof ? `
          <form class="cm-form" data-form="check">
            <label class="small"><strong>Show it in one question</strong></label>
            <div class="check-q">${cmFmt(d.check_question)}</div>
            <input name="answer" autocomplete="off" placeholder="Your answer">
            <button class="btn small">Check</button>
            <div class="check-result"></div>
          </form>` : unproven ? `<button class="btn ghost small" data-prove style="margin-top:8px">Prove it with a question →</button>` : ""}
        ${!d.check_question && practice ? `<button class="btn ghost small" data-go="${practice.id}" style="margin-top:8px">${practice.state === "gap" ? "Close your gap" : "Next open question"}: ${esc(practice.title)} →</button>` : ""}
      </section>`}

      <div class="row om-foot">
        <button class="btn soft small" data-explain="${esc(d.title)}">✦ Explain this with the tutor</button>
      </div>
      ${others.length ? `<div class="small muted" style="margin-top:8px">Also needed for ${others.map((p) => `<button class="link" data-go="${p.id}">${esc(p.title)}</button>`).join(", ")}</div>` : ""}`;
  },

  // the atom below a topic/concept to practise next: an open gap first, then an untested one
  practiceTarget(id) {
    const seen = new Set(), todo = [...this.children[id]], atoms = [];
    while (todo.length) {
      const c = todo.shift();
      if (seen.has(c)) continue;
      seen.add(c);
      const n = this.byId[c];
      if (n.kind === "atom" && n.has_check) atoms.push(n);
      todo.push(...this.children[c]);
    }
    return atoms.find((n) => n.state === "gap") || atoms.find((n) => n.state === "unknown") || atoms[0] || null;
  },

  async onDetailClick(ev) {
    if (ev.target.closest("[data-close]")) { this.reset(); return; }
    const chip = ev.target.closest(".source-chip");
    if (chip) { openSource(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    if (this.staff && await this.onStaffDetail(ev)) return;
    const rate = ev.target.closest("[data-rate]");
    if (rate) {
      const id = this.selected, rating = rate.dataset.rate;
      const r = await api(`/concepts/${id}/rate`, { method: "POST", body: { rating } });
      this.detail = { ...this.detail, self_rating: rating, state: r.state, proven: r.proven };
      this.justRated = true; // Delia draws herself in once, on the click
      await this.load(); // the topics above change too (a gap below, or none any more)
      this.render();
      const g = document.querySelector(`#cmap [data-node="${id}"]`);
      if (rating === "got_it") {
        // "Got it" covers everything below this node: those nodes light up too
        const lit = [g, ...(r.also || []).map((n) => document.querySelector(`#cmap [data-node="${n}"]`))].filter(Boolean);
        lit.forEach((el) => el.classList.add("just-mastered"));
        setTimeout(() => lit.forEach((el) => el.classList.remove("just-mastered")), 1600);
        if (r.also?.length) toast(`Also marked ${r.also.length} ${r.also.length === 1 ? "item" : "items"} below as Got it`);
      }
      this.renderDetail(this.detail);
      this.linkAnalysis(this.detail);
      this.panelFocus(rating === "not_yet" ? null : ".cm-form input");
      return;
    }
    if (ev.target.closest("[data-prove]")) { this.proving = true; this.renderDetail(this.detail); return; }
    const go = ev.target.closest("[data-go]");
    if (go) {
      const id = Number(go.dataset.go);
      this.openTo(id);
      this.render();
      this.open(id);
      return;
    }
    const ex = ev.target.closest("[data-explain]");
    if (ex) { Router.show("chat"); Tutor.send(`Explain ${ex.dataset.explain} step by step`, "deeper"); }
  },

  async onSubmit(ev) {
    ev.preventDefault();
    if (this.staff && ev.target.dataset.form !== "check") { await this.onStaffSubmit(ev); return; }
    const form = ev.target, button = form.querySelector("button");
    const id = this.selected;
    await withBusy(button, async () => {
      const answer = form.answer.value.trim();
      if (!answer) { toast("Write an answer first", "error"); return; }
      const r = await api(`/concepts/${id}/check`, { method: "POST", body: { answer } });
      form.querySelector(".check-result").innerHTML = `
        <div class="feedback ${r.correct ? "correct" : "wrong"}"><strong>${r.correct ? "Correct – gap closed" : "Not yet"}</strong>
          <div>${cmFmt(r.feedback)}</div><div class="small muted">Model answer: ${cmFmt(r.model_answer)}</div>
          ${r.correct && r.next_gap ? `<button class="btn small" data-go="${r.next_gap.id}">Next gap: ${esc(r.next_gap.title)} →</button>` : ""}
          ${r.correct && !r.next_gap ? `<div class="small">No open gaps left. Try the next exam task.</div>` : ""}</div>`;
      if (r.correct) {
        // the gap closes visibly: the node pulses green, the red path fades back to normal
        await this.load();
        this.render();
        const g = document.querySelector(`#cmap [data-node="${id}"]`);
        g?.classList.add("just-mastered");
        setTimeout(() => g?.classList.remove("just-mastered"), 1600);
        this.detail = { ...this.detail, state: r.state, proven: true };
        const status = document.querySelector("#cmap-detail .om-status .cm-pill");
        if (status) { status.className = `pill cm-pill state-${r.state}`; status.textContent = CM_STATE[r.state]; }
        const stage = document.querySelector("#cmap-detail .om-delia");
        if (stage && typeof Delia !== "undefined") {
          Delia.mount(stage.querySelector(".delia-stage"), "done", { label: "Delia, done" });
          stage.querySelector(".om-delia-says").textContent = "Proven! That one is really yours now.";
        }
      }
    });
  },

  // --- staff: toolbar ------------------------------------------------------------------------------
  renderStaffBar() {
    const el = document.getElementById("cmap-staff");
    if (!el || !this.data) return;
    el.classList.toggle("hidden", !this.staff);
    if (!this.staff) return;
    const c = this.data.course;
    el.innerHTML = `
      <button class="btn small" data-staff="build">✦ Build from knowledge base</button>
      <button class="btn secondary small" data-staff="topic">+ Exam topic</button>
      ${c.proposals ? `<button class="btn soft small" data-staff="proposals">Review new nodes (${c.proposals})</button>` : ""}
      ${c.drafts ? `<span class="om-sep"></span><span class="small muted">Draft: ${plural(c.drafts, "node")}</span>
        <button class="btn small" data-staff="publish">Publish to students</button>
        <button class="btn ghost small" data-staff="discard">Discard</button>` : ""}`;
  },

  async onStaffBar(ev) {
    const b = ev.target.closest("[data-staff]");
    if (!b) return;
    const act = b.dataset.staff, base = `/courses/${this.courseId}`;
    if (act === "build") { this.openBuild(); return; }
    if (act === "topic") { this.openAdd(null); return; }
    if (act === "proposals") {
      const list = this.data.nodes.filter((n) => n.status === "proposed");
      const n = list[this.proposalCursor = ((this.proposalCursor ?? -1) + 1) % list.length];
      this.reveal(n.id);
      return;
    }
    if (act === "publish") {
      await withBusy(b, async () => { await api(`${base}/concept-map/approve`, { method: "POST" }); toast("Published: this is now the base map for every student"); await this.refresh(); });
    }
    if (act === "discard") {
      if (!confirm("Discard all draft nodes? The published map stays as it is.")) return;
      await withBusy(b, async () => { const r = await api(`${base}/concept-map/discard-draft`, { method: "POST" }); toast(`${plural(r.deleted, "draft node")} removed`); this.reset(); await this.refresh(); });
    }
  },

  async refresh() { await this.load(); if (this.selected && !this.byId[this.selected]) this.reset(); this.render(); },

  reveal(id) { // open the topics above a node and select it
    this.filterTask = null;
    this.openTo(id);
    if (this.canFold(id)) this.expanded.add(id);
    this.render();
    this.open(id);
  },

  // --- staff: side panel ---------------------------------------------------------------------------
  async renderStaffDetail(d) {
    const n = this.byId[d.id] || {}, c = d.cohort || {}, ex = d.explanation || {};
    const N = c.students || 0, pr = c.proposal;
    const others = (n.also_in || []).filter((p) => !this.openPath.includes(p.id));
    const bar = (k, cls) => `<div class="om-meter"><i class="${cls}" style="width:${N ? Math.round((k / N) * 100) : 0}%"></i></div>`;
    const ratings = Object.entries(c.ratings || {}).map(([k, v]) => `${v} ${CM_RATING[k].toLowerCase()}`).join(" · ");
    const leaf = d.kind === "atom" || !d.children.length;
    let similar = null;
    if (pr) { // the review list knows the closest confirmed node (for "merge")
      try { similar = (await api(`/courses/${this.courseId}/concept-proposals`)).find((p) => p.id === d.id)?.most_similar || null; } catch { similar = null; }
      if (similar && similar.score < 0.5) similar = null; // a weak match is no merge suggestion
      if (this.selected !== d.id) return;
    }
    const el = document.getElementById("cmap-detail");
    if (this.editing === "edit") {
      el.innerHTML = `${this.panelHead("Edit node")}
        <form class="cm-form om-edit" data-form="edit">
          <label class="small">Title<input name="title" required minlength="2" maxlength="200" value="${esc(d.title)}"></label>
          <label class="small">Description<textarea name="description" rows="5" maxlength="2000">${esc(d.description || "")}</textarea></label>
          <div class="row"><button class="btn small">Save</button><button type="button" class="btn ghost small" data-cancel>Cancel</button></div>
        </form>`;
      return;
    }
    el.innerHTML = `
      <div class="row between"><span class="small muted">${CM_KIND[d.kind]}</span>
        <button class="btn ghost icon-only small" data-close aria-label="Close">${icon("close")}</button></div>
      <h3 style="margin:4px 0 8px">${esc(d.title)}</h3>
      <div class="row om-status">
        ${pr ? `<span class="pill om-new">New · proposed by the analysing agent</span>` : ""}
        ${c.draft ? `<span class="pill om-draft">Draft · students do not see it yet</span>` : ""}
        ${!pr && !c.draft ? `<span class="pill cm-pill state-${this.tone(n)}">${c.students_with_gap ? "Students are stuck here" : c.students_below ? "Students are stuck below" : "No gaps reported"}</span>` : ""}
      </div>

      ${pr ? `
      <section class="om-sec om-why">
        <div class="om-label">Why it was added</div>
        <div class="om-explain">${cmFmt(pr.reason || "A student's mistake did not fit any existing node.")}</div>
        ${pr.typical_mistake && pr.typical_mistake !== pr.reason ? `<div class="small muted" style="margin-top:6px">Typical mistake: ${cmFmt(pr.typical_mistake)}</div>` : ""}
        <div class="small muted" style="margin-top:6px">Seen with ${plural(pr.evidence_count, "student")}. Only they see this node until you decide.</div>
        <div class="row" style="margin-top:10px">
          <button class="btn small" data-review="confirm">Add to the map for everyone</button>
          ${similar ? `<button class="btn secondary small" data-review="merge" data-into="${similar.id}" title="Similarity ${Math.round(similar.score * 100)} %">Merge into “${esc(similar.title)}”</button>` : ""}
          <button class="btn ghost small" data-review="reject">Reject</button>
        </div>
      </section>` : ""}

      <section class="om-sec">
        <div class="om-label">What it is</div>
        <div class="om-explain">${cmFmt(ex.text || d.description || "")}</div>
        ${ex.sources?.length ? `<div class="row" style="margin-top:8px">${sourceChips(ex.sources)}</div>` : ""}
        ${n.exam?.length ? `<div class="small muted" style="margin-top:8px">Needed in ${n.exam.join(", ")}</div>` : ""}
      </section>

      <section class="om-sec">
        <div class="om-label">Across the course · ${plural(N, "student")}</div>
        <div class="om-stat"><strong>${c.students_with_gap}</strong> of ${N} have a gap right here <span class="muted">(${this.pct(c.gap_share)})</span></div>
        ${bar(c.students_with_gap, "gap")}
        ${leaf ? "" : `<div class="om-stat"><strong>${c.students_below}</strong> of ${N} are stuck here or on something it builds on <span class="muted">(${this.pct(c.below_share)})</span></div>${bar(c.students_below, "below")}`}
        <div class="om-stat"><strong>${c.students_mastered}</strong> of ${N} showed they master it</div>
        ${bar(c.students_mastered, "ok")}
        ${ratings ? `<div class="small muted" style="margin-top:6px">Students' own estimate: ${ratings}</div>` : ""}
        ${c.hotspots?.length ? `<div class="small" style="margin-top:10px"><span class="muted">Where it breaks below:</span>
          ${c.hotspots.map((h) => `<button class="link" data-go="${h.id}">${esc(h.title)} (${h.students_with_gap})</button>`).join(", ")}</div>` : ""}
      </section>

      ${c.examples?.length ? `
      <section class="om-sec">
        <div class="om-label">What students got wrong · anonymous</div>
        <ul class="small om-chatlist">${c.examples.map((e) => `<li><span class="muted">${esc(e.source || "student")}:</span> ${cmFmt(e.text)}</li>`).join("")}</ul>
      </section>` : c.examples_hidden ? `
      <section class="om-sec">
        <div class="om-label">What students got wrong · anonymous</div>
        <div class="small muted">Examples are shown from 3 affected students on, so that no example points to a person.</div>
      </section>` : ""}

      <section class="om-sec" data-coverage-sec>
        <div class="om-label">In your material</div>
        ${this.coverageHtml(d.coverage)}
      </section>

      <section class="om-sec">
        <div class="om-label">Clarification slides</div>
        ${this.slidesHtml(d)}
      </section>

      <div class="row om-foot">
        <button class="btn secondary small" data-edit>Edit</button>
        ${d.kind !== "atom" ? `<button class="btn secondary small" data-add="${d.id}">+ Building block</button>` : ""}
        <button class="btn ghost small" data-delete>Delete</button>
      </div>
      ${others.length ? `<div class="small muted" style="margin-top:8px">Also needed for ${others.map((p) => `<button class="link" data-go="${p.id}">${esc(p.title)}</button>`).join(", ")}</div>` : ""}`;
  },

  // --- staff: is this node explained in the material, and clarification slides for it ---------------------
  coverageHtml(cov) {
    if (!cov) {
      return `<p class="small muted">Check whether your uploaded material already explains this, and where exactly.</p>
        <button class="btn secondary small" data-coverage>Check my material</button>`;
    }
    const verdict = {
      covered: ["ok", "Explained in your material"], partly: ["warn", "Partly covered"],
      not_covered: ["gap", "Not explained in your material"], uncertain: ["", "Unclear: please review the passages"],
    }[cov.overall] || ["", cov.overall];
    const levels = { direct: "Explains it", brief: "Only mentions it", related: "Related topic" };
    const passages = (cov.passages || []).map((p) => {
      const token = encodeURIComponent(getToken() || "");
      const thumb = p.renderable ? `<button class="cov-thumb" data-doc="${p.document_id}" data-page="${p.page}" title="Open ${esc(p.label)}">
          <img loading="lazy" src="${API_BASE}/documents/${p.document_id}/pages/${p.page}.png?token=${token}" alt="${esc(p.label)}">
          ${(p.highlight || []).map(([x0, y0, x1, y1]) => `<i style="left:${x0 * 100}%;top:${y0 * 100}%;width:${(x1 - x0) * 100}%;height:${(y1 - y0) * 100}%"></i>`).join("")}
        </button>` : "";
      return `<li class="cov-p ${p.level}">
        <div class="row between"><span class="badge ${p.level === "direct" ? "success" : p.level === "brief" ? "warn" : ""}">${levels[p.level] || p.level}</span>
          <button class="link small" data-doc="${p.document_id}" data-page="${p.page}">${esc(p.label)}</button></div>
        ${p.heading ? `<div class="small muted">${esc(p.heading)}</div>` : ""}
        <blockquote class="cov-excerpt">${cmFmt(p.excerpt)}</blockquote>
        ${thumb}
        <div class="small muted">${esc(p.why)}</div></li>`;
    }).join("");
    return `<div class="row" style="gap:8px;align-items:center"><span class="pill cm-pill state-${verdict[0]}">${verdict[1]}</span>
        <button class="btn ghost small" data-coverage>Check again</button></div>
      ${cov.stale ? `<div class="small warn-text" style="margin-top:6px">Your knowledge base changed since this check.</div>` : ""}
      ${cov.summary ? `<p class="small" style="margin:8px 0 4px">${cmFmt(cov.summary)}</p>` : ""}
      ${cov.missing ? `<p class="small"><strong>Missing:</strong> ${cmFmt(cov.missing)}</p>` : ""}
      ${passages ? `<ul class="cov-list">${passages}</ul>` : `<p class="small muted">No passage of the knowledge base deals with it.</p>`}
      ${cov.engine === "offline" ? `<div class="small muted">Estimated from matching terms (no model available).</div>` : ""}`;
  },

  slidesHtml(d) {
    const made = d.node_materials || [];
    const recommend = d.coverage && ["partly", "not_covered"].includes(d.coverage.overall);
    return `<p class="small muted">${recommend ? "Recommended: the material does not fully explain it yet. " : ""}A short sequence for the lecture: the misconception, the missing step and a worked example, in your slides' style. You review it before students see anything.</p>
      ${made.length ? `<ul class="small cov-made">${made.map((m) => `<li><button class="link" data-open-material="${m.id}">${esc(m.title)}</button>
        <span class="badge ${m.status === "published" ? "success" : m.status === "rejected" ? "" : "warn"}">${m.status}</span> <span class="muted">${m.slides} slides</span></li>`).join("")}</ul>` : ""}
      <button class="btn ${recommend ? "" : "secondary"} small" data-make-slides>✦ Create 2–3 clarification slides</button>`;
  },

  unselect() { // a tool panel takes the drawer: nothing is selected, the whole map is visible again
    this.selected = null;
    this.detail = null;
    this.openPath = [];
    this.editing = null;
    if (this.data?.nodes.length) { this.paint(); this.renderCrumbs(); }
  },

  panelHead(title) {
    return `<div class="row between"><h3 style="margin:0">${esc(title)}</h3>
      <button class="btn ghost icon-only small" data-close aria-label="Close">${icon("close")}</button></div>`;
  },

  openAdd(parentId) {
    const parent = parentId ? this.byId[parentId] : null;
    if (!parentId) this.unselect();
    this.panel = "add";
    this.addParent = parentId;
    const el = document.getElementById("cmap-detail");
    el.classList.add("open");
    el.innerHTML = `${this.panelHead(parent ? "New building block" : "New exam topic")}
      ${parent ? `<p class="small muted">Below “${esc(parent.title)}”: something students need for it.</p>` : `<p class="small muted">A topic of the exam. Add its building blocks afterwards.</p>`}
      <form class="cm-form om-edit" data-form="add">
        <label class="small">Title<input name="title" required minlength="2" maxlength="200" placeholder="${parent ? "e.g. Multiplying fractions" : "e.g. Second law"}"></label>
        ${parent ? `<label class="small">Kind<select name="kind"><option value="concept">Concept (has building blocks of its own)</option><option value="atom">Atomic skill (one checkable skill)</option></select></label>` : ""}
        <label class="small">Description<textarea name="description" rows="4" maxlength="2000" placeholder="What it is, in one or two sentences"></textarea></label>
        <div class="row"><button class="btn small">Add</button><button type="button" class="btn ghost small" data-cancel>Cancel</button></div>
      </form>`;
    el.querySelector("input")?.focus();
  },

  // --- staff: build the map from the knowledge base -----------------------------------------------
  async openBuild() {
    this.unselect();
    this.panel = "build";
    const el = document.getElementById("cmap-detail");
    el.classList.add("open");
    el.innerHTML = `${this.panelHead("Build from the knowledge base")}<div class="om-loading small muted">Looking at the knowledge base…</div>`;
    let info;
    try { info = await api(`/courses/${this.courseId}/concept-map/build`); } catch (e) { toast(e.message, "error"); return; }
    if (this.panel !== "build") return;
    this.renderBuild(info);
    if (info.status === "running") this.pollBuild();
  },

  renderBuild(info) {
    const kb = info.knowledge_base || { documents: [], exam_tasks: 0 };
    const running = info.status === "running";
    const el = document.getElementById("cmap-detail");
    const result = info.status === "done" ? `
      <div class="feedback correct" style="margin-top:12px"><strong>${info.added ? `${plural(info.added, "new node")} added as a draft` : "Nothing new: the map already covers the knowledge base"}</strong>
        <div class="small">${info.reused} already on the map${info.skipped ? ` · ${info.skipped} skipped (no place found)` : ""}${info.engine === "offline" ? " · outline from slide headings, no model" : ""}</div>
        ${(info.notes || []).map((t) => `<div class="small muted" style="margin-top:4px">${esc(t)}</div>`).join("")}
        ${info.added ? `<div class="small" style="margin-top:6px">Draft nodes are dashed and only visible to you. Check them, edit what is off, then publish.</div>` : ""}</div>`
      : info.status === "failed" ? `<div class="feedback wrong" style="margin-top:12px"><strong>The build did not finish</strong><div class="small">${esc(info.step || "")}</div></div>` : "";
    el.innerHTML = `${this.panelHead("Build from the knowledge base")}
      <p class="small muted">The research agent reads your knowledge base and adds what the map is missing as a draft. Students keep the published map until you publish.</p>
      <section class="om-sec">
        <div class="om-label">In the knowledge base</div>
        ${kb.documents.length ? `<ul class="small om-chatlist">${kb.documents.slice(0, 8).map((d) => `<li>${esc(d.title)} <span class="muted">· ${plural(d.headings, "heading")}</span></li>`).join("")}${kb.documents.length > 8 ? `<li class="muted">+ ${kb.documents.length - 8} more</li>` : ""}</ul>` : `<div class="small muted">No slides or scripts yet.</div>`}
        <div class="small muted" style="margin-top:6px">${plural(kb.exam_tasks || 0, "old-exam task")} · <a href="#knowledge">Open the knowledge base →</a></div>
      </section>
      <form class="cm-form om-edit" data-form="build">
        <label class="small"><strong>What else should be part of the course knowledge?</strong>
          <textarea name="instructions" rows="5" maxlength="3000" ${running ? "disabled" : ""} placeholder="e.g. Also the content of Baehr &amp; Kabelac, Thermodynamik, chapters 1–4. Many students lack fractions and unit conversion.">${esc(info.instructions || "")}</textarea></label>
        ${info.model ? `<div class="small muted">The research agent outlines named sources from what it knows. It cannot open the web or the book itself yet, so check what it adds.</div>`
          : `<div class="small muted">No model connected: the draft is an outline from the slide headings, and this description is not used.</div>`}
        <div class="row"><button class="btn small" ${running ? "disabled" : ""}>${running ? "Building…" : "Build draft"}</button>
          ${running ? `<span class="small muted"><span class="mn-dot"></span> ${esc(info.step || "")}</span>` : ""}</div>
      </form>${result}`;
  },

  pollBuild() {
    clearTimeout(this._buildT);
    this.building = true;
    this._buildT = setTimeout(async () => {
      let info;
      try { info = await api(`/courses/${this.courseId}/concept-map/build`); } catch { this.building = false; return; }
      if (info.status === "running") { if (this.panel === "build") this.renderBuild(info); this.pollBuild(); return; }
      await this.buildDone(info);
    }, 2000);
  },

  async buildDone(info) {
    this.building = false;
    await this.load();
    if (this.data.nodes.length) document.getElementById("cmap-empty").textContent = "";
    // open the topics that got draft nodes, so the lecturer sees what is new
    this.data.nodes.filter((n) => n.draft).forEach((n) => {
      if (this.canFold(n.id)) this.expanded.add(n.id);
      this.openTo(n.id);
    });
    this.render();
    if (this.panel === "build" || !this.panel) { this.panel = "build"; document.getElementById("cmap-detail").classList.add("open"); this.renderBuild(info); }
    else toast(info.status === "done" ? `Draft ready: ${plural(info.added, "new node")}` : "The map build did not finish", info.status === "done" ? "info" : "error");
  },

  async onStaffDetail(ev) {
    const d = this.detail;
    const cov = ev.target.closest("[data-coverage]");
    if (cov) {
      await withBusy(cov, async () => {
        cov.textContent = "Checking your material…";
        try {
          d.coverage = { ...(await api(`/concepts/${d.id}/coverage`, { method: "POST" })), stale: false };
          if (this.detail === d) this.renderStaffDetail(d);
        } catch (e) { toast(e.message, "error"); }
      });
      return true;
    }
    const make = ev.target.closest("[data-make-slides]");
    if (make) {
      await withBusy(make, async () => {
        make.textContent = "The teaching assistant is drafting…";
        try {
          const m = await api(`/concepts/${d.id}/slides`, { method: "POST" });
          d.node_materials = [...(d.node_materials || []), { id: m.id, title: m.title, status: m.status, slides: m.content.slides.length }];
          if (this.detail === d) this.renderStaffDetail(d);
          toast("Draft ready: review it in the knowledge base");
        } catch (e) { toast(e.message, "error"); }
      });
      return true;
    }
    const open = ev.target.closest("[data-open-material]");
    if (open && typeof Review !== "undefined") { Review.open(Number(open.dataset.openMaterial)); return true; }
    const src = ev.target.closest("[data-doc]");
    if (src && typeof Slides !== "undefined") { Slides.open(Number(src.dataset.doc), Number(src.dataset.page)); return true; }
    if (ev.target.closest("[data-cancel]")) { this.editing = null; if (d && this.selected) { this.panel = "node"; this.renderStaffDetail(d); } else this.reset(); return true; }
    if (ev.target.closest("[data-edit]")) { this.editing = "edit"; this.renderStaffDetail(d); return true; }
    const add = ev.target.closest("[data-add]");
    if (add) { this.openAdd(Number(add.dataset.add)); return true; }
    if (ev.target.closest("[data-delete]")) {
      if (!confirm(`Delete “${d.title}”? Building blocks that only hang below it move one level up. Students' entries on it are removed.`)) return true;
      try { await api(`/concepts/${d.id}`, { method: "DELETE" }); toast("Node deleted"); this.reset(); await this.refresh(); } catch (e) { toast(e.message, "error"); }
      return true;
    }
    const rv = ev.target.closest("[data-review]");
    if (rv) {
      await withBusy(rv, async () => {
        const body = { action: rv.dataset.review, ...(rv.dataset.into ? { into: Number(rv.dataset.into) } : {}) };
        const r = await api(`/courses/${this.courseId}/concept-proposals/${d.id}`, { method: "POST", body });
        toast({ confirmed: "Added to the map for everyone", rejected: "Proposal rejected", merged: "Merged: the students' entries moved over" }[r.status] || "Done");
        this.detail = null;
        await this.load();
        const next = r.status === "confirmed" ? d.id : r.merged_into_id;
        if (next && this.byId[next]) this.reveal(next); else { this.reset(); this.render(); }
      });
      return true;
    }
    return false;
  },

  async onStaffSubmit(ev) {
    const form = ev.target, kind = form.dataset.form, button = form.querySelector("button");
    if (kind === "build") {
      await withBusy(button, async () => {
        const info = await api(`/courses/${this.courseId}/concept-map/build`, { method: "POST", body: { instructions: form.instructions.value.trim() } });
        if (info.status === "running") { this.renderBuild({ ...info, model: true }); this.pollBuild(); }
        else await this.buildDone({ ...info, model: false });
      });
      return true;
    }
    if (kind === "edit") {
      await withBusy(button, async () => {
        const id = this.selected;
        await api(`/concepts/${id}`, { method: "PATCH", body: { title: form.title.value.trim(), description: form.description.value.trim() } });
        toast("Saved");
        this.editing = null;
        this.detail = null;
        await this.refresh();
        this.open(id);
      });
      return true;
    }
    if (kind === "add") {
      await withBusy(button, async () => {
        const parent = this.addParent;
        const n = await api(`/courses/${this.courseId}/concepts`, { method: "POST", body: {
          title: form.title.value.trim(), description: form.description.value.trim(),
          kind: parent ? form.kind.value : "topic", parent_id: parent || null } });
        toast("Added to the map");
        await this.load();
        this.reveal(n.id);
      });
      return true;
    }
    return false;
  },
};
