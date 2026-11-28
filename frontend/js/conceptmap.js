// Focus map: the course on top, exam topics below; clicking a box unfolds what it builds on, one path at a time.
const CM_STATE = { gap: "Gap", affected: "Gap further down", mastered: "Mastered", unknown: "Not tested yet" };
const CM_KIND = { topic: "Exam topic", concept: "Concept", atom: "Atomic skill" };
// Text with formulas (Q_net, ∮ dU, c₁²/2): subscripts, fractions and Greek via KaTeX; plain escaping as fallback.
function cmFmt(text) {
  try { return typeof MathFmt !== "undefined" ? MathFmt.prose(text) : esc(text); } catch { return esc(text); }
}

const ConceptMap = {
  courseId: null,
  data: null,
  byId: {},
  children: {},
  openPath: [], // node ids from a topic downwards; each opens the next row
  selected: null,
  shownRows: 0,
  gapCursor: 0,

  init(courseId) {
    this.courseId = courseId;
    const canvas = document.getElementById("cmap");
    canvas.addEventListener("click", (ev) => {
      const box = ev.target.closest("[data-node]");
      if (box) this.open(Number(box.dataset.node));
      else if (ev.target.closest("[data-root]")) this.reset();
    });
    canvas.addEventListener("keydown", (ev) => {
      const box = ev.target.closest("[data-node]");
      if (box && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); this.open(Number(box.dataset.node)); }
    });
    document.getElementById("cmap-crumbs").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-depth]");
      if (!b) return;
      const depth = Number(b.dataset.depth);
      if (depth < 0) this.reset();
      else this.open(this.openPath[depth]);
    });
    document.getElementById("cmap-jump").addEventListener("click", () => this.jumpToGap());
    document.getElementById("cmap-detail").addEventListener("click", (ev) => this.onDetailClick(ev));
    document.getElementById("cmap-detail").addEventListener("submit", (ev) => this.onSubmit(ev));
    window.addEventListener("resize", () => { if (Router.current === "map") this.drawArrows(); });
  },

  async load() {
    this.data = await api(`/courses/${this.courseId}/concept-map`);
    this.byId = Object.fromEntries(this.data.nodes.map((n) => [n.id, n]));
    this.children = {};
    this.data.nodes.forEach((n) => { this.children[n.id] = []; });
    this.data.edges.forEach(([p, c]) => this.children[p].push(c));
    this.staff = this.data.nodes.some((n) => n.students_with_gap !== undefined);
  },

  async show({ focus } = {}) {
    await this.load();
    if (!this.data.nodes.length) {
      document.getElementById("cmap").innerHTML = `<p class="empty">${this.data.approved === false
        ? "The lecturer is still reviewing the map for this course."
        : "No concept map for this course yet."}</p>`;
      return;
    }
    const target = focus || this.selected;
    if (target) await this.focus(target);
    else { this.render(); this.detailPlaceholder(); }
  },

  // Open the path from the topic down to a node (used by "Show on map" and "Jump to my gaps").
  async focus(id) {
    const d = await api(`/concepts/${id}`);
    this.openPath = d.path.map((p) => p.id);
    this.selected = id;
    this.render();
    this.renderDetail(d);
    document.querySelector(`#cmap [data-node="${id}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  },

  async open(id) {
    // keep the path above the clicked box, replace everything from its row down
    const row = this.rowOf(id);
    this.openPath = [...this.openPath.slice(0, row), id];
    this.selected = id;
    this.render();
    this.renderDetail(await api(`/concepts/${id}`));
  },

  reset() {
    this.openPath = [];
    this.selected = null;
    this.render();
    this.detailPlaceholder();
  },

  rowOf(id) {
    for (let i = this.openPath.length - 1; i >= 0; i--) if (this.children[this.openPath[i]].includes(id)) return i + 1;
    return 0;
  },

  rows() {
    const rows = [{ parent: "root", ids: this.data.roots }];
    for (const id of this.openPath) {
      if (this.children[id]?.length) rows.push({ parent: id, ids: this.children[id] });
    }
    return rows;
  },

  subtreeGaps(id) { // staff: students with a gap anywhere under this node
    const seen = new Set([id]), todo = [id];
    while (todo.length) for (const c of this.children[todo.pop()]) if (!seen.has(c)) { seen.add(c); todo.push(c); }
    return [...seen].reduce((s, i) => s + (this.byId[i].students_with_gap || 0), 0);
  },

  status(n) {
    if (this.staff) {
      if (n.kind === "atom") return n.students_with_gap ? `${plural(n.students_with_gap, "student")} with this gap` : "No gaps reported";
      const g = this.subtreeGaps(n.id); // gaps, not distinct students: one student can have several
      return g ? `${plural(g, "open gap")} in here` : "No gaps reported";
    }
    const p = n.progress;
    if (n.state === "gap") return "Gap – start here";
    if (n.state === "affected") return `${plural(p.gaps, "gap")} further down`;
    if (n.state === "mastered") return "Mastered";
    return n.kind === "atom" ? "Not tested yet" : `${p.mastered} of ${p.total} mastered`;
  },

  boxHtml(n, onPath, dim) {
    const p = n.progress;
    const tone = this.staff ? ((n.kind === "atom" ? n.students_with_gap : this.subtreeGaps(n.id)) ? "gap" : "unknown") : n.state;
    const cls = `fm-box kind-${n.kind} state-${tone} ${onPath ? "is-path" : ""} ${dim ? "is-dim" : ""} ${this.selected === n.id ? "is-selected" : ""}`;
    const more = this.children[n.id].length;
    return `
      <div class="${cls}" data-node="${n.id}" tabindex="0" role="button" aria-expanded="${onPath && more ? "true" : "false"}"
        title="${esc(n.title)}">
        <i class="br tl"></i><i class="br tr"></i><i class="br bl"></i><i class="br br2"></i>
        <div class="fm-title">${esc(n.title)}</div>
        <div class="fm-status">${esc(this.status(n))}</div>
        ${n.kind !== "atom" && !this.staff ? `<div class="fm-bar"><span class="ok" style="width:${(p.mastered / p.total) * 100}%"></span><span class="bad" style="width:${(p.gaps / p.total) * 100}%"></span></div>` : ""}
        ${more ? `<div class="fm-more">${onPath ? "▾" : "▸"} ${more} ${n.kind === "topic" ? "building blocks" : "below"}</div>` : ""}
      </div>`;
  },

  render() {
    const c = this.data.course, rows = this.rows();
    let html = `<svg class="fm-arrows" aria-hidden="true"></svg>
      <div class="fm-row"><div class="fm-box fm-root" data-root="1" tabindex="0" role="button">
        <i class="br tl"></i><i class="br tr"></i><i class="br bl"></i><i class="br br2"></i>
        <div class="fm-title">${esc(c.title)}</div>
        <div class="fm-status">${this.staff
          ? `${plural(c.students_with_gap || 0, "open gap")} across the cohort`
          : `${c.total} skills · ${c.mastered} mastered · ${plural(c.gaps, "gap")}`}</div>
      </div></div>`;
    rows.forEach((row, r) => {
      const pathId = this.openPath[r];
      const enter = r >= this.shownRows ? "fm-enter" : "";
      html += `<div class="fm-row ${enter}" data-row="${r}" data-parent="${row.parent}">${row.ids.map((id) => {
        const onPath = id === pathId;
        return this.boxHtml(this.byId[id], onPath, pathId !== undefined && !onPath);
      }).join("")}</div>`;
    });
    this.shownRows = rows.length;
    document.getElementById("cmap").innerHTML = html;
    this.renderCrumbs();
    this.renderLegend();
    requestAnimationFrame(() => this.drawArrows());
    setTimeout(() => this.drawArrows(), 260); // again after the unfold animation
  },

  drawArrows() {
    const canvas = document.getElementById("cmap"), svg = canvas.querySelector(".fm-arrows");
    if (!svg) return;
    if (window.matchMedia("(max-width: 700px)").matches) { svg.innerHTML = ""; return; }
    const base = canvas.getBoundingClientRect();
    svg.setAttribute("width", canvas.scrollWidth);
    svg.setAttribute("height", canvas.scrollHeight);
    const box = (el) => {
      const r = el.getBoundingClientRect();
      return { x: r.left - base.left + r.width / 2, top: r.top - base.top, bottom: r.bottom - base.top };
    };
    let paths = "";
    canvas.querySelectorAll(".fm-row[data-row]").forEach((row) => {
      const parentEl = row.dataset.parent === "root"
        ? canvas.querySelector("[data-root]")
        : canvas.querySelector(`.fm-row [data-node="${row.dataset.parent}"]`);
      if (!parentEl) return;
      const p = box(parentEl);
      row.querySelectorAll("[data-node]").forEach((childEl) => {
        const ch = box(childEl), mid = p.bottom + (ch.top - p.bottom) / 2;
        const on = childEl.classList.contains("is-path") || childEl.classList.contains("is-selected");
        const bad = on && /state-(gap|affected)/.test(childEl.className);
        const cls = `fm-arrow ${on ? "on" : ""} ${bad ? "bad" : ""} ${childEl.classList.contains("is-dim") ? "dim" : ""}`;
        paths += `<path class="${cls}" d="M${p.x},${p.bottom} V${mid} H${ch.x} V${ch.top - 4}"/>
          <path class="${cls} head" d="M${ch.x - 4},${ch.top - 9} L${ch.x},${ch.top - 3} L${ch.x + 4},${ch.top - 9}"/>`;
      });
    });
    svg.innerHTML = paths;
  },

  renderCrumbs() {
    document.getElementById("cmap-crumbs").innerHTML =
      `<button class="crumb" data-depth="-1">${esc(this.data.course.title)}</button>` +
      this.openPath.map((id, i) =>
        `<span class="sep">›</span><button class="crumb ${i === this.openPath.length - 1 ? "current" : ""}" data-depth="${i}">${esc(this.byId[id].title)}</button>`).join("");
  },

  renderLegend() {
    const gaps = this.data.nodes.filter((n) => n.state === "gap").length;
    const jump = document.getElementById("cmap-jump");
    jump.classList.toggle("hidden", this.staff || !gaps);
    jump.textContent = gaps > 1 ? `Jump to my gaps (${gaps})` : "Jump to my gap";
    document.getElementById("cmap-legend").innerHTML = this.staff ? "" :
      ["gap", "affected", "mastered"].map((s) => `<span class="cm-legend state-${s}"><i></i>${CM_STATE[s]}</span>`).join("");
  },

  jumpToGap() {
    const gaps = this.data.nodes.filter((n) => n.state === "gap");
    if (!gaps.length) return;
    this.focus(gaps[this.gapCursor++ % gaps.length].id);
  },

  detailPlaceholder() {
    document.getElementById("cmap-detail").innerHTML = `
      <h3 style="margin-top:0">How to read the map</h3>
      <p class="small">Each exam topic builds on concepts, and those on small skills. Click a box to see what it builds on.</p>
      <p class="small">Upload a solution in <a href="#exam">Exam practice</a>: your mistake lands on the skill that is actually missing, and the path to it turns red.</p>`;
  },

  renderDetail(d) {
    const n = this.byId[d.id] || {};
    const others = (n.also_in || []).filter((p) => !this.openPath.includes(p.id));
    const why = (n.evidence || []).filter((e) => e.source === "exam upload").pop();
    const practice = d.kind !== "atom" ? this.practiceTarget(d.id) : null;
    document.getElementById("cmap-detail").innerHTML = `
      <div class="row between"><span class="small muted">${CM_KIND[d.kind]}</span><span class="pill cm-pill state-${d.state}">${CM_STATE[d.state]}</span></div>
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
