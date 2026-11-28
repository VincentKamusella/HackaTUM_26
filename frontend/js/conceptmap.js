// Open knowledge map: exam topics on the left, the skills they build on to the right, all connected.
// Hover or click a node to light up everything it builds on and everything that needs it; the rest fades.
const CM_STATE = { gap: "Gap", affected: "Gap further down", mastered: "Mastered", unknown: "Not tested yet" };
const CM_KIND = { topic: "Exam topic", concept: "Concept", atom: "Atomic skill" };
const SVGNS = "http://www.w3.org/2000/svg";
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
  openPath: [], // path of the selected node (topic first), used by the detail panel
  selected: null,
  hovered: null,
  gapCursor: 0,
  view: { k: 1, x: 0, y: 0 },

  init(courseId) {
    this.courseId = courseId;
    const svg = document.getElementById("cmap");
    // pan with drag, zoom with wheel; a click without movement selects
    let drag = null;
    svg.addEventListener("pointerdown", (ev) => {
      const node = ev.target.closest("[data-node]");
      drag = { x: ev.clientX, y: ev.clientY, vx: this.view.x, vy: this.view.y, moved: false, node, pid: ev.pointerId };
    });
    svg.addEventListener("pointermove", (ev) => {
      if (drag) {
        const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
        if (!drag.moved && Math.abs(dx) + Math.abs(dy) > 4) { drag.moved = true; svg.setPointerCapture(drag.pid); }
        if (drag.moved) { this.view.x = drag.vx + dx; this.view.y = drag.vy + dy; this.applyView(); }
        return;
      }
      const node = ev.target.closest("[data-node]");
      const id = node ? Number(node.dataset.node) : null;
      if (id !== this.hovered) { this.hovered = id; this.paint(); }
    });
    svg.addEventListener("pointerup", () => {
      if (!drag) return;
      const { moved, node } = drag;
      drag = null;
      if (moved) return;
      if (node) this.open(Number(node.dataset.node));
      else this.reset();
    });
    svg.addEventListener("pointerleave", () => { if (this.hovered) { this.hovered = null; this.paint(); } });
    // wheel / two-finger scroll pans; pinch or ctrl+wheel zooms (like Figma)
    svg.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      if (ev.ctrlKey || ev.metaKey) {
        const r = svg.getBoundingClientRect();
        this.zoomAt(ev.clientX - r.left, ev.clientY - r.top, Math.exp(-ev.deltaY * 0.01));
      } else {
        this.view.x -= ev.shiftKey ? ev.deltaY : ev.deltaX;
        this.view.y -= ev.shiftKey ? 0 : ev.deltaY;
        this.applyView();
      }
    }, { passive: false });
    svg.addEventListener("keydown", (ev) => {
      const node = ev.target.closest("[data-node]");
      if (node && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); this.open(Number(node.dataset.node)); }
      if (ev.key === "Escape") this.reset();
    });
    document.getElementById("cmap-zoom").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-zoom]");
      if (!b) return;
      if (b.dataset.zoom === "fit") { this.fit(); return; }
      const r = svg.getBoundingClientRect();
      this.zoomAt(r.width / 2, r.height / 2, b.dataset.zoom === "in" ? 1.25 : 0.8);
    });
    document.getElementById("cmap-crumbs").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-go]");
      if (b) { if (b.dataset.go === "root") this.reset(); else this.focus(Number(b.dataset.go)); }
    });
    document.getElementById("cmap-jump").addEventListener("click", () => this.jumpToGap());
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
    this.staff = this.data.nodes.some((n) => n.students_with_gap !== undefined);
  },

  async show({ focus } = {}) {
    await this.load();
    const svg = document.getElementById("cmap");
    if (!this.data.nodes.length) {
      svg.innerHTML = "";
      document.getElementById("cmap-empty").textContent = this.data.approved === false
        ? "The lecturer is still reviewing the map for this course." : "No concept map for this course yet.";
      return;
    }
    document.getElementById("cmap-empty").textContent = "";
    this.render();
    const target = focus || this.selected;
    if (target && this.byId[target]) await this.focus(target);
    else this.reset();
  },

  // --- selection --------------------------------------------------------------------------------
  async focus(id) {
    await this.open(id);
  },

  async open(id) {
    this.selected = id;
    this.paint();
    this.keepVisible(id);
    const d = await api(`/concepts/${id}`);
    this.openPath = d.path.map((p) => p.id);
    this.renderCrumbs();
    this.renderDetail(d);
    document.getElementById("cmap-detail").classList.add("open");
  },

  reset() {
    this.selected = null;
    this.openPath = [];
    this.paint();
    this.renderCrumbs();
    document.getElementById("cmap-detail").classList.remove("open");
  },

  // --- graph helpers ------------------------------------------------------------------------------
  walk(id, next) {
    const seen = new Set(), todo = [id];
    while (todo.length) for (const n of next[todo.pop()] || []) if (!seen.has(n)) { seen.add(n); todo.push(n); }
    return seen;
  },

  lineage(id) { // the node, everything it builds on, everything that needs it
    return new Set([id, ...this.walk(id, this.children), ...this.walk(id, this.parents)]);
  },

  subtreeGaps(id) { // staff: gaps reported anywhere under this node
    return [id, ...this.walk(id, this.children)].reduce((s, i) => s + (this.byId[i].students_with_gap || 0), 0);
  },

  status(n) {
    if (this.staff) {
      if (n.kind === "atom") return n.students_with_gap ? plural(n.students_with_gap, "student") : "";
      const g = this.subtreeGaps(n.id);
      return g ? `${plural(g, "open gap")}` : "";
    }
    const p = n.progress;
    if (n.state === "gap") return "Gap – start here";
    if (n.state === "affected") return `${plural(p.gaps, "gap")} below`;
    if (n.state === "mastered") return "Mastered";
    return n.kind === "atom" ? "" : `${p.mastered}/${p.total} mastered`;
  },

  tone(n) {
    if (!this.staff) return n.state;
    const g = n.kind === "atom" ? n.students_with_gap : this.subtreeGaps(n.id);
    return g ? "gap" : "unknown";
  },

  // --- layout -------------------------------------------------------------------------------------
  layout(W, H) {
    const nodes = this.data.nodes;
    const depth = {};
    const longest = (id) => depth[id] ?? (depth[id] = this.parents[id].length ? 1 + Math.max(...this.parents[id].map(longest)) : 0);
    nodes.forEach((n) => longest(n.id));
    // columns: topics | concepts by depth | atomic skills last
    const conceptDepths = nodes.filter((n) => n.kind !== "atom" && n.kind !== "topic").map((n) => depth[n.id]);
    const lastConcept = Math.max(1, ...conceptDepths);
    const col = {};
    nodes.forEach((n) => {
      col[n.id] = n.kind === "topic" || !this.parents[n.id].length ? 0
        : n.kind === "atom" ? lastConcept + 1 : Math.min(Math.max(1, depth[n.id]), lastConcept);
    });
    const ncols = Math.max(...Object.values(col)) + 1;
    const cols = Array.from({ length: ncols }, () => []);
    nodes.forEach((n) => cols[col[n.id]].push(n.id));
    // order inside columns: barycentre sweeps against parents (right) and children (left)
    const pos = {};
    cols.forEach((c) => c.forEach((id, i) => { pos[id] = i / Math.max(1, c.length - 1); }));
    const bary = (id, rel) => { const r = rel[id].filter((x) => pos[x] !== undefined); return r.length ? r.reduce((s, x) => s + pos[x], 0) / r.length : pos[id]; };
    for (let sweep = 0; sweep < 6; sweep++) {
      const order = sweep % 2 ? [...cols.keys()].reverse() : [...cols.keys()];
      for (const c of order) {
        const rel = sweep % 2 ? this.children : this.parents;
        cols[c].sort((a, b) => bary(a, rel) - bary(b, rel));
        cols[c].forEach((id, i) => { pos[id] = i / Math.max(1, cols[c].length - 1); });
      }
    }
    const padL = 70, padR = Math.min(260, W * 0.2), top = 110, bottom = 50;
    H = Math.max(H, top + bottom + 40 * Math.max(...cols.map((c) => c.length))); // at least 40 px per node
    const step = ncols > 1 ? (W - padL - padR) / (ncols - 1) : 0;
    const xy = {};
    cols.forEach((c, ci) => {
      const gap = (H - top - bottom) / Math.max(1, c.length);
      c.forEach((id, i) => { xy[id] = { x: padL + ci * step, y: top + gap * (i + 0.5) }; });
    });
    return { xy, cols, step, height: H };
  },

  radius(n) {
    if (n.kind === "topic") return 13 + Math.min(9, Math.sqrt(n.progress.total) * 1.6);
    if (n.kind === "atom") return 6;
    return 8 + Math.min(5, Math.sqrt(n.progress.total));
  },

  // --- rendering ----------------------------------------------------------------------------------
  render() {
    const svg = document.getElementById("cmap");
    const wrap = document.getElementById("cmap-wrap");
    const top = wrap.getBoundingClientRect().top;
    wrap.style.height = `${Math.max(480, window.innerHeight - top)}px`;
    // the world never gets narrower than a readable map; on small screens it pans instead
    const W = Math.max(svg.clientWidth, 1000), H = Math.max(svg.clientHeight, 640);
    const { xy, cols, step, height } = this.layout(W, H);
    this.world = { w: W, h: height };
    this.xy = xy;
    const heads = cols.map((_, i) => i === 0 ? "Exam topics" : i === cols.length - 1 ? "Skills" : cols.length > 3 && i > 1 ? "Foundations" : "Concepts");
    let html = `<g id="cmap-world">`;
    html += heads.map((h, i) => `<text class="om-head" x="${70 + i * step}" y="84">${h.toUpperCase()}</text>`).join("");
    html += `<g class="om-edges">`;
    for (const [p, c] of this.data.edges) {
      const a = xy[p], b = xy[c];
      if (!a || !b) continue;
      const ra = this.radius(this.byId[p]), rb = this.radius(this.byId[c]), dx = Math.max(40, (b.x - a.x) * 0.5);
      html += `<path class="om-edge" data-p="${p}" data-c="${c}" d="M${a.x + ra},${a.y} C${a.x + ra + dx},${a.y} ${b.x - rb - dx},${b.y} ${b.x - rb},${b.y}"/>`;
    }
    html += `</g><g class="om-nodes">`;
    for (const n of this.data.nodes) {
      const { x, y } = xy[n.id], r = this.radius(n);
      const lines = this.wrap(n.title, n.kind === "topic" ? 22 : 24);
      const sub = this.status(n);
      html += `<g class="om-node kind-${n.kind} state-${this.tone(n)}${n.status === "proposed" ? " proposed" : ""}" data-node="${n.id}" tabindex="0" role="button" aria-label="${esc(n.title)}">
        <circle class="halo" cx="${x}" cy="${y}" r="${r + 7}"/>
        <circle class="dot" cx="${x}" cy="${y}" r="${r}"/>
        <text x="${x + r + 8}" y="${y - (lines.length - 1) * 7 + (sub ? -4 : 4)}">${lines.map((l, i) => `<tspan x="${x + r + 8}" dy="${i ? 14 : 0}" class="t">${esc(l)}</tspan>`).join("")}${sub ? `<tspan x="${x + r + 8}" dy="14" class="s">${esc(sub)}</tspan>` : ""}</text>
      </g>`;
    }
    html += `</g></g>`;
    svg.innerHTML = html;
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

  fit() { // whole map in view
    const svg = document.getElementById("cmap");
    const k = Math.min(1, svg.clientWidth / this.world.w, svg.clientHeight / this.world.h);
    this.view = { k, x: (svg.clientWidth - this.world.w * k) / 2, y: 0 };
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
    const sx = this.view.x + p.x * this.view.k, room = W - drawer - 260; // leave space for the label
    if (sx > room) {
      this.view.x -= sx - room;
      const g = document.getElementById("cmap-world");
      g?.classList.add("om-anim");
      this.applyView();
      setTimeout(() => g?.classList.remove("om-anim"), 320);
    }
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

  renderLegend() {
    const gaps = this.data.nodes.filter((n) => n.state === "gap").length;
    const jump = document.getElementById("cmap-jump");
    jump.classList.toggle("hidden", this.staff || !gaps);
    jump.textContent = gaps > 1 ? `Jump to my gaps (${gaps})` : "Jump to my gap";
    const c = this.data.course;
    document.getElementById("cmap-legend").innerHTML = this.staff
      ? `<span class="small muted">${plural(c.students_with_gap || 0, "open gap")} in the cohort</span>`
      : `<span class="small muted">${c.mastered} of ${c.total} mastered</span>` +
        ["gap", "affected", "mastered"].map((s) => `<span class="cm-legend state-${s}"><i></i>${CM_STATE[s]}</span>`).join("");
  },

  jumpToGap() {
    const gaps = this.data.nodes.filter((n) => n.state === "gap");
    if (!gaps.length) return;
    this.focus(gaps[this.gapCursor++ % gaps.length].id);
  },

  renderDetail(d) {
    const n = this.byId[d.id] || {};
    const others = (n.also_in || []).filter((p) => !this.openPath.includes(p.id));
    const why = (n.evidence || []).filter((e) => e.source === "exam upload").pop();
    const practice = d.kind !== "atom" ? this.practiceTarget(d.id) : null;
    document.getElementById("cmap-detail").innerHTML = `
      <div class="row between"><span class="small muted">${CM_KIND[d.kind]}</span>
        <span class="row"><span class="pill cm-pill state-${d.state}">${CM_STATE[d.state]}</span><button class="btn ghost icon-only small" data-close aria-label="Close">${icon("close")}</button></span></div>
      <h3 style="margin:4px 0 8px">${esc(d.title)}</h3>
      ${d.description ? `<div class="in-short"><div class="label">In short</div>${cmFmt(d.description)}
        ${d.sources.length ? `<div class="row" style="margin-top:6px">${sourceChips(d.sources)}</div>` : d.refs.length ? `<div class="small muted">${d.refs.map(esc).join(", ")}</div>` : ""}</div>` : ""}
      ${d.kind !== "atom" ? `<div class="small muted" style="margin-top:8px">${d.progress.mastered} of ${d.progress.total} building blocks mastered${d.progress.gaps ? ` · ${plural(d.progress.gaps, "gap")}` : ""}</div>` : ""}
      ${n.exam?.length ? `<div class="small" style="margin-top:6px"><strong>Needed in:</strong> ${n.exam.join(", ")}</div>` : ""}
      ${others.length ? `<div class="small" style="margin-top:6px"><strong>Also needed for:</strong> ${others.map((p) => `<button class="link" data-go="${p.id}">${esc(p.title)}</button>`).join(", ")}</div>` : ""}
      ${d.misconceptions.length ? `<div class="small" style="margin-top:10px"><strong>Typical mistakes</strong><ul>${d.misconceptions.map((m) => `<li>${cmFmt(m)}</li>`).join("")}</ul></div>` : ""}
      ${why && d.state === "gap" ? `<div class="small muted"><strong>Why it is marked:</strong> ${cmFmt(why.text)}</div>` : ""}
      ${d.state === "gap" ? `
        <form class="cm-form" data-form="reflect">
          <label class="small"><strong>Reflection:</strong> in one sentence, what did you get wrong?</label>
          <textarea name="text" rows="2" placeholder="e.g. I mixed up … with …">${esc(n.reflection || "")}</textarea>
          <button class="btn ghost small">Save reflection</button>
        </form>` : ""}
      ${d.check_question ? `
        <form class="cm-form" data-form="check">
          <label class="small"><strong>Check question</strong> ${d.state === "mastered" ? "(already mastered)" : d.state === "gap" ? "– answer it to close the gap" : ""}</label>
          <div class="check-q">${cmFmt(d.check_question)}</div>
          <input name="answer" autocomplete="off" placeholder="Your answer">
          <button class="btn small">Check</button>
          <div class="check-result"></div>
        </form>` : ""}
      ${!d.check_question && practice ? `<div class="practice-hint small">
          <div>Check questions sit on the small skills this builds on.</div>
          <button class="btn small" data-go="${practice.id}">${practice.state === "gap" ? "Close your gap" : "Practise"}: ${esc(practice.title)} →</button></div>` : ""}
      <div class="row" style="margin-top:12px"><button class="btn soft small" data-explain="${esc(d.title)}">✦ Explain this with the tutor</button></div>`;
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

  onDetailClick(ev) {
    if (ev.target.closest("[data-close]")) { this.reset(); return; }
    const chip = ev.target.closest(".source-chip");
    if (chip) { openSource(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    const go = ev.target.closest("[data-go]");
    if (go) { this.focus(Number(go.dataset.go)); return; }
    const ex = ev.target.closest("[data-explain]");
    if (ex) { Router.show("chat"); Tutor.send(`Explain ${ex.dataset.explain} step by step`, "deeper"); }
  },

  async onSubmit(ev) {
    ev.preventDefault();
    const form = ev.target, button = form.querySelector("button");
    const id = this.selected;
    await withBusy(button, async () => {
      if (form.dataset.form === "reflect") {
        await api(`/concepts/${id}/reflect`, { method: "POST", body: { text: form.text.value.trim() } });
        toast("Reflection saved");
        return;
      }
      const answer = form.answer.value.trim();
      if (!answer) { toast("Write an answer first", "error"); return; }
      const r = await api(`/concepts/${id}/check`, { method: "POST", body: { answer } });
      form.querySelector(".check-result").innerHTML = `
        <div class="feedback ${r.correct ? "correct" : "wrong"}"><strong>${r.correct ? "Correct – gap closed" : "Not yet"}</strong>
          <div>${cmFmt(r.feedback)}</div><div class="small muted">Model answer: ${cmFmt(r.model_answer)}</div>
          ${r.correct && r.next_gap ? `<button class="btn small" data-go="${r.next_gap.id}">Next gap: ${esc(r.next_gap.title)} →</button>` : ""}
          ${r.correct && !r.next_gap ? `<div class="small">No open gaps left. Try the next exam task.</div>` : ""}</div>`;
      if (r.correct) {
        const pill = document.querySelector("#cmap-detail .cm-pill");
        if (pill) { pill.className = `pill cm-pill state-${r.state}`; pill.textContent = CM_STATE[r.state]; }
        await this.load();
        this.render();
      }
    });
  },
};
