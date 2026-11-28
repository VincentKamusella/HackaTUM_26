// Home: the student's individual focus – tracked problems, exam readiness, next steps, new material.
const STATUS_LABELS = { ready: "Ready", shaky: "Shaky", missing: "Missing", unknown: "Not practised" };
const KIND_LABELS_PROBLEM = { gap: "Knowledge gap", misconception: "Misconception", struggle: "Struggling" };

const Focus = {
  course: null,
  user: null,
  data: null,
  showResolved: false,

  init(course, user) {
    this.course = course;
    this.user = user;
    document.getElementById("focus-problems").addEventListener("click", (ev) => this.onAction(ev));
    document.getElementById("next-steps").addEventListener("click", (ev) => this.onAction(ev));
    document.getElementById("focus-readiness").addEventListener("click", (ev) => {
      const item = ev.target.closest("[data-task]");
      if (item) { Router.show("exam"); Exam.open(Number(item.dataset.task)); }
    });
    document.getElementById("show-resolved").onclick = (ev) => {
      this.showResolved = !this.showResolved;
      ev.currentTarget.textContent = this.showResolved ? "Hide solved" : "Show solved";
      this.load();
    };
    document.getElementById("material-feed").addEventListener("click", (ev) => {
      const chip = ev.target.closest(".source-chip");
      if (chip) openSource(Number(chip.dataset.doc), Number(chip.dataset.page));
    });
  },

  async load() {
    const [data, all] = await Promise.all([
      api(`/courses/${this.course.id}/me/focus`),
      this.showResolved ? api(`/courses/${this.course.id}/me/problems?include_resolved=true`) : null,
    ]);
    this.data = data;
    this.renderHero(data);
    this.renderProblems(all || data.problems);
    this.renderReadiness(data.readiness);
    this.renderSteps(data.next_steps);
    Tutor.setSuggestions(data.problems.slice(0, 2).map((p) => ({ text: `Explain ${p.topic} again`, style: "deeper", focus: true })));
    loadMaterials();
  },

  renderHero(d) {
    const first = this.user.display_name.split(" ")[0];
    const open = d.problems.length;
    const exam = d.days_left !== null ? `${d.days_left} days until the exam` : "No exam date yet";
    document.getElementById("hero").innerHTML = `
      <h2>Hi ${esc(first)} 👋</h2>
      <p>${open ? `You have ${plural(open, "open topic")} to work on. ${exam} – let's close the gaps.` : `Nothing open right now. ${exam}.`}</p>
      <div class="hero-stats">
        <div class="hero-stat"><strong>${d.days_left ?? "–"}</strong><span>days to the exam</span></div>
        <div class="hero-stat"><strong>${open}</strong><span>open focus topics</span></div>
        <div class="hero-stat"><strong>${d.resolved}</strong><span>gaps closed</span></div>
        <div class="hero-stat"><strong>${d.flashcards.due}</strong><span>flashcards due</span></div>
      </div>`;
  },

  renderProblems(problems) {
    const el = document.getElementById("focus-problems");
    if (!problems.length) {
      el.innerHTML = `<div class="empty">${icon("check")}No open problems. Ask the tutor or try an exam task – gaps show up here.</div>`;
      return;
    }
    el.innerHTML = problems.map((p) => {
      const sev = Math.round(p.severity * 100);
      const tone = p.severity >= 0.7 ? "danger" : p.severity >= 0.5 ? "warn" : "";
      const resolved = p.status === "resolved";
      return `
        <div class="problem-card" style="${resolved ? "opacity:.6" : ""}">
          <div class="row between"><span class="topic">${esc(p.topic)}</span>
            <span class="badge ${p.kind === "misconception" ? "danger" : "warn"}">${KIND_LABELS_PROBLEM[p.kind] || p.kind}</span></div>
          <div class="desc">${esc(p.description)}</div>
          <div class="severity">Priority <div class="meter ${tone}"><span style="width:${sev}%"></span></div>
            <span>${plural(p.evidence_count, "signal")} · last ${fmtDate(p.last_seen, { dateStyle: "medium" })}</span></div>
          <div class="row" style="margin-top:10px">
            ${p.refs.length ? `<button class="btn secondary small" data-act="review" data-doc="${p.refs[0].document_id}" data-page="${p.refs[0].page}">${icon("slides")}Review slide</button>` : ""}
            <button class="btn soft small" data-act="ask" data-topic="${esc(p.topic)}">✦ Explain it to me</button>
            ${resolved ? `<button class="btn ghost small" data-act="reopen" data-id="${p.id}">Reopen</button>`
              : `<button class="btn ghost small" data-act="solve" data-id="${p.id}">${icon("check")}I've got it</button>`}
          </div>
        </div>`;
    }).join("");
  },

  renderReadiness(tasks) {
    const el = document.getElementById("focus-readiness");
    el.innerHTML = tasks.length ? tasks.map((t) => {
      const score = t.score;
      const pct = score === null ? 0 : Math.round(score * 100);
      const tone = score === null ? "" : score >= 0.75 ? "success" : score >= 0.4 ? "warn" : "danger";
      return `
        <div class="readiness-item" data-task="${t.task_id}" role="button" tabindex="0">
          <div><div class="title">Task ${t.number} · ${esc(t.title)}</div>
            <div class="small muted">${t.points} points · needs ${t.topics.map((x) => esc(x.name)).join(", ")}</div></div>
          <div class="small" style="text-align:right">${score === null ? `<span class="muted">not practised</span>` : `<strong>${pct}%</strong> ready`}</div>
          <div class="meter ${tone}"><span style="width:${Math.max(score === null ? 0 : 4, pct)}%"></span></div>
          ${t.missing.length ? `<div class="small" style="grid-column:1/-1">${t.missing.map((m) => `<span class="pill status-missing">${esc(m)}</span>`).join(" ")}</div>` : ""}
        </div>`;
    }).join("") : `<p class="empty">No old exam uploaded yet.</p>`;
  },

  renderSteps(steps) {
    const el = document.getElementById("next-steps");
    el.innerHTML = steps.length ? steps.map((s) => {
      if (s.kind === "review") return `<button class="btn secondary small" data-act="review" data-doc="${s.document_id}" data-page="${s.page}">${icon("slides")}Review: ${esc(s.topic)}</button>`;
      if (s.kind === "ask") return `<button class="btn soft small" data-act="ask" data-topic="${esc(s.topic)}">✦ Go deeper: ${esc(s.topic)}</button>`;
      if (s.kind === "exam") return `<button class="btn secondary small" data-act="exam" data-task="${s.task_id}">${icon("exam")}Practise task: ${esc(s.title)}</button>`;
      if (s.kind === "flashcards") return `<button class="btn secondary small" data-act="cards">${icon("study")}${plural(s.due, "flashcard")} due</button>`;
      return "";
    }).join("") : `<p class="muted small">Ask the tutor something or try an exam task to get personal next steps.</p>`;
  },

  async onAction(ev) {
    const b = ev.target.closest("[data-act]");
    if (!b) return;
    const act = b.dataset.act;
    if (act === "review") openSource(Number(b.dataset.doc), Number(b.dataset.page));
    if (act === "ask") { Router.show("chat"); Tutor.send(`Explain ${b.dataset.topic} again`, "deeper"); }
    if (act === "exam") { Router.show("exam"); Exam.open(Number(b.dataset.task)); }
    if (act === "cards") Router.show("study");
    if (act === "solve" || act === "reopen") {
      await api(`/problems/${b.dataset.id}/resolve${act === "reopen" ? "?reopen=true" : ""}`, { method: "POST" });
      toast(act === "solve" ? "Nice – marked as solved." : "Reopened.");
      this.load();
    }
  },
};

async function loadMaterials() {
  const list = await api(`/courses/${Focus.course.id}/materials`);
  const accent = (Focus.course.style_profile || {}).accent_color;
  document.getElementById("material-feed").innerHTML = list.length ? list.map((m) => `
    <article class="card flat material-card" id="material-${m.id}">
      <div class="meta"><span class="badge primary">${KIND_NAMES[m.kind] || m.kind}</span>
        <span class="small muted">published ${fmtDate(m.reviewed_at, { dateStyle: "medium" })}</span></div>
      <h3>${esc(m.title)}</h3>
      ${renderMaterialBody(m, accent, { showSolution: m.kind !== "slide" })}
      <p class="small muted" style="margin-top:8px">Sources: ${sourceChips(m.sources)}</p>
      ${m.kind === "slide" ? `<a class="btn secondary small" href="/api/materials/${m.id}/export.pptx?token=${getToken()}">Download PPTX</a>` : ""}
    </article>`).join("") : `<p class="empty">Nothing yet. When your lecturer approves material made from your questions, it shows up here.</p>`;
}
