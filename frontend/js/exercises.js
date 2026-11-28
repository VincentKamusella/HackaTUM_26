// Practise a topic: generated exam-style exercises with graduated hints and adaptive difficulty.
const HINT_LABELS = ["Hint 1: direction", "Hint 2: method", "Hint 3: first step"];

const Exercises = {
  courseId: null,
  current: null,
  loaded: false,

  init(courseId) {
    this.courseId = courseId;
    document.getElementById("topic-list").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-topic]");
      if (b) withBusy(b, () => this.generate(b.dataset.topic, Number(b.dataset.doc), Number(b.dataset.page)));
    });
    document.getElementById("exam-main").addEventListener("click", (ev) => { if (this.active()) this.onClick(ev); });
    document.getElementById("exam-main").addEventListener("change", (ev) => {
      if (ev.target.id === "photo-input" && ev.target.files[0]) this.checkPhoto(ev.target.files[0]);
    });
  },

  active() { return !document.getElementById("topic-list").classList.contains("hidden"); },

  async show() {
    if (!this.loaded) { await this.loadTopics(); this.loaded = true; }
    if (this.current) this.render();
    else document.getElementById("exam-main").innerHTML = `<div class="card empty">${icon("study")}Pick a topic. You get an exam-style exercise with graduated hints – the difficulty adapts to you.</div>`;
  },

  async loadTopics() {
    const topics = await api(`/courses/${this.courseId}/exercises/topics`);
    const byChapter = {};
    topics.forEach((t) => (byChapter[t.chapter] ||= []).push(t));
    document.getElementById("topic-list").innerHTML = `<p class="small muted">E = exam relevance from old exams · dots = your level</p>` +
      Object.entries(byChapter).map(([chapter, list]) => `
      <h4 class="small muted" style="margin:12px 0 4px">${esc(chapter)}</h4>
      ${list.map((t) => `
        <button class="topic-btn" data-topic="${esc(t.name)}" data-doc="${t.document_id}" data-page="${t.page}">
          <span>${esc(t.name)}</span>
          <span class="row nowrap" style="gap:4px">
            <span class="badge ${t.exam_relevance >= 0.7 ? "warn" : ""}" title="Exam relevance">E ${Math.round(t.exam_relevance * 100)}%</span>
            <span class="level-dots" title="Your level ${t.level.toFixed(1)} / 5">${this.dots(t.level)}</span>
          </span>
        </button>`).join("")}`).join("");
  },

  dots(level) {
    return [1, 2, 3, 4, 5].map((i) => `<i class="${level >= i - 0.25 ? "on" : ""}"></i>`).join("");
  },

  async generate(topic, documentId, page) {
    this.current = await api(`/courses/${this.courseId}/exercises`, {
      method: "POST", body: { topic, document_id: documentId || null, page: page || null },
    });
    this.render();
  },

  render() {
    const e = this.current;
    const done = e.solution !== null;
    document.getElementById("exam-main").innerHTML = `
      <div class="card">
        <div class="card-head">
          <h2 style="margin:0">${esc(e.topic)}</h2>
          <span class="row small muted">Difficulty ${"★".repeat(e.difficulty)}${"☆".repeat(5 - e.difficulty)}
            · level <span class="level-dots">${this.dots(e.level)}</span></span>
        </div>
        <div class="exercise-statement">${md(e.statement)}</div>
        <div class="hint-steps">
          ${HINT_LABELS.map((label, i) => e.hints[i]
            ? `<div class="hint revealed"><strong>${label}</strong><div>${esc(e.hints[i].replace(/^[^:]+:\s*/, ""))}</div></div>`
            : `<div class="hint locked">${label}</div>`).join("")}
        </div>
        <div class="row between"><label for="exercise-answer">Your solution</label>
          <span class="row">
            ${Voice.canSpeak ? `<button class="btn ghost small" data-voice="read" title="Read the task aloud">🔊 Read aloud</button>` : ""}
            ${Voice.canListen ? `<button class="btn ghost small mic" data-voice="dictate" title="Dictate your answer">🎤 Dictate</button>` : ""}
          </span></div>
        <textarea id="exercise-answer" rows="4" placeholder="Write your solution steps…">${esc(e.answer || "")}</textarea>
        ${e.feedback ? `<div class="feedback ${e.correct ? "ok" : "nok"}">${e.correct ? "✓ " : ""}${esc(e.feedback)}</div>` : ""}
        <div class="row" style="margin-top:10px">
          <button class="btn" data-act="check">Check answer</button>
          <button class="btn secondary" data-act="hint" ${e.hints.length >= e.hints_total || done ? "disabled" : ""}>
            Next hint (${Math.min(e.hints.length + 1, e.hints_total)}/${e.hints_total})</button>
          <button class="btn ghost" data-act="solution" ${done || (e.hints.length < e.hints_total && e.correct === null) ? "disabled" : ""}
            title="Only after all hints or an attempt">Show solution</button>
          <button class="btn ghost" data-act="again">New exercise</button>
          <label class="btn ghost" title="Photograph a handwritten solution: finds the first wrong step">
            📷 Check photo<input type="file" accept="image/*" capture="environment" id="photo-input" hidden></label>
        </div>
        <div id="photo-result"></div>
        ${done ? `<div class="solution"><strong>Model solution</strong>${md(e.solution)}</div>` : ""}
        <p class="small muted" style="margin-top:8px">Sources: ${sourceChips(e.sources)}</p>
      </div>`;
  },

  async checkPhoto(file) {
    const box = document.getElementById("photo-result");
    box.innerHTML = `<p class="small muted"><span class="spinner"></span> Analysing the photo…</p>`;
    const form = new FormData();
    form.append("file", file);
    try {
      const r = await api(`/exercises/${this.current.id}/photo`, { method: "POST", form });
      box.innerHTML = `<div class="feedback ${r.all_correct ? "ok" : "nok"}">
        ${r.all_correct ? "✓ All steps look right." : `<strong>Step ${r.first_error_step}:</strong> ${esc(r.error_description)}<br>💡 ${esc(r.hint)}`}
        <details class="small"><summary>Recognised steps</summary>${md(r.transcription)}</details></div>`;
    } catch (e) {
      box.innerHTML = `<div class="feedback nok">${esc(e.message)}</div>`;
    }
  },

  async onClick(ev) {
    const chip = ev.target.closest(".source-chip");
    if (chip) { openSource(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    const voice = ev.target.closest("[data-voice]");
    if (voice) { this.voice(voice); return; }
    const b = ev.target.closest("[data-act]");
    if (!b || b.disabled) return;
    const id = this.current.id;
    await withBusy(b, async () => {
      if (b.dataset.act === "hint") this.current = await api(`/exercises/${id}/hint`, { method: "POST" });
      if (b.dataset.act === "solution") this.current = await api(`/exercises/${id}/solution`, { method: "POST" });
      if (b.dataset.act === "check") {
        const answer = document.getElementById("exercise-answer").value.trim();
        if (!answer) { toast("Write an answer first", "error"); return; }
        this.current = await api(`/exercises/${id}/check`, { method: "POST", body: { answer } });
      }
      if (b.dataset.act === "again") { await this.generate(this.current.topic); return; }
      this.render();
      this.loadTopics();
    });
  },

  async voice(b) {
    if (b.dataset.voice === "read") { Voice.speak(this.current.statement); return; }
    const area = document.getElementById("exercise-answer");
    const base = area.value ? area.value + " " : "";
    b.classList.add("listening");
    try { await Voice.listen({ onInterim: (t) => { area.value = base + t; } }); }
    catch (e) { toast(e.message, "error"); }
    finally { b.classList.remove("listening"); }
  },
};
