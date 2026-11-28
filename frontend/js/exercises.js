// Exercise mode: pick a topic, practise with graduated hints, get graded, difficulty adapts.
const HINT_LABELS = ["Tipp 1: Richtung", "Tipp 2: Methode", "Tipp 3: Erster Schritt"];

const Exercises = {
  courseId: null,
  current: null,

  init(courseId) {
    this.courseId = courseId;
    document.getElementById("topic-list").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-topic]");
      if (b) withBusy(b, () => this.generate(b.dataset.topic, Number(b.dataset.doc), Number(b.dataset.page)));
    });
    document.getElementById("exercise-card").addEventListener("click", (ev) => this.onClick(ev));
    document.getElementById("exercise-card").addEventListener("change", (ev) => {
      if (ev.target.id === "photo-input" && ev.target.files[0]) this.checkPhoto(ev.target.files[0]);
    });
    this.loadTopics();
  },

  async loadTopics() {
    const topics = await api(`/courses/${this.courseId}/exercises/topics`);
    const byChapter = {};
    topics.forEach((t) => (byChapter[t.chapter] ||= []).push(t));
    document.getElementById("topic-list").innerHTML = Object.entries(byChapter).map(([chapter, list]) => `
      <h4 class="small muted" style="margin:12px 0 4px">${esc(chapter)}</h4>
      ${list.map((t) => `
        <button class="topic-btn" data-topic="${esc(t.name)}" data-doc="${t.document_id}" data-page="${t.page}">
          <span>${esc(t.name)}</span>
          <span class="row" style="gap:4px">
            <span class="badge ${t.exam_relevance >= 0.7 ? "warn" : ""}" title="Klausurrelevanz">K ${Math.round(t.exam_relevance * 100)}%</span>
            <span class="level-dots" title="Dein Niveau ${t.level.toFixed(1)} / 5">${this.dots(t.level)}</span>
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
    const el = document.getElementById("exercise-card");
    el.innerHTML = `
      <div class="row between">
        <h3>${esc(e.topic)}</h3>
        <span class="row small muted">Schwierigkeit ${"★".repeat(e.difficulty)}${"☆".repeat(5 - e.difficulty)}
          · Niveau <span class="level-dots">${this.dots(e.level)}</span></span>
      </div>
      <div class="exercise-statement">${md(e.statement)}</div>
      <div class="hint-steps">
        ${HINT_LABELS.map((label, i) => e.hints[i]
          ? `<div class="hint revealed"><strong>${label}</strong><div>${esc(e.hints[i].replace(/^[^:]+:\s*/, ""))}</div></div>`
          : `<div class="hint locked">${label}</div>`).join("")}
      </div>
      <div class="row between"><label for="exercise-answer">Deine Lösung</label>
        <span class="row">
          ${Voice.canSpeak ? `<button class="btn ghost small" data-voice="read" title="Aufgabe vorlesen">🔊 Vorlesen</button>` : ""}
          ${Voice.canListen ? `<button class="btn ghost small mic" data-voice="dictate" title="Antwort diktieren">🎤 Diktieren</button>` : ""}
        </span></div>
      <textarea id="exercise-answer" rows="4" placeholder="Schreib deinen Lösungsweg…">${esc(e.answer || "")}</textarea>
      ${e.feedback ? `<div class="feedback ${e.correct ? "ok" : "nok"}">${e.correct ? "✓ " : ""}${esc(e.feedback)}</div>` : ""}
      <div class="row" style="margin-top:10px">
        <button class="btn" data-act="check">Antwort prüfen</button>
        <button class="btn secondary" data-act="hint" ${e.hints.length >= e.hints_total || done ? "disabled" : ""}>
          Nächster Tipp (${Math.min(e.hints.length + 1, e.hints_total)}/${e.hints_total})</button>
        <button class="btn ghost" data-act="solution" ${done || (e.hints.length < e.hints_total && e.correct === null) ? "disabled" : ""}
          title="Erst nach allen Tipps oder einem Lösungsversuch">Lösung zeigen</button>
        <button class="btn ghost" data-act="again">Neue Aufgabe</button>
        <label class="btn ghost" title="Handschriftliche Lösung fotografieren: findet den ersten falschen Schritt">
          📷 Foto prüfen<input type="file" accept="image/*" capture="environment" id="photo-input" hidden></label>
      </div>
      <div id="photo-result"></div>
      ${done ? `<div class="solution"><strong>Musterlösung</strong>${md(e.solution)}</div>` : ""}
      <p class="small muted" style="margin-top:8px">Quellen: ${sourceChips(e.sources)}</p>`;
  },

  async checkPhoto(file) {
    const box = document.getElementById("photo-result");
    box.innerHTML = `<p class="small muted"><span class="spinner"></span> Foto wird analysiert…</p>`;
    const form = new FormData();
    form.append("file", file);
    try {
      const r = await api(`/exercises/${this.current.id}/photo`, { method: "POST", form });
      box.innerHTML = `<div class="feedback ${r.all_correct ? "ok" : "nok"}">
        ${r.all_correct ? "✓ Alle Schritte sehen richtig aus." : `<strong>Schritt ${r.first_error_step}:</strong> ${esc(r.error_description)}<br>💡 ${esc(r.hint)}`}
        <details class="small"><summary>Erkannte Schritte</summary>${md(r.transcription)}</details></div>`;
    } catch (e) {
      box.innerHTML = `<div class="feedback nok">${esc(e.message)}</div>`;
    }
  },

  async onClick(ev) {
    const chip = ev.target.closest(".source-chip");
    if (chip && window.openSource) { window.openSource(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    const b = ev.target.closest("[data-act]");
    if (!b || b.disabled) return;
    const id = this.current.id;
    await withBusy(b, async () => {
      if (b.dataset.act === "hint") this.current = await api(`/exercises/${id}/hint`, { method: "POST" });
      if (b.dataset.act === "solution") this.current = await api(`/exercises/${id}/solution`, { method: "POST" });
      if (b.dataset.act === "check") {
        const answer = document.getElementById("exercise-answer").value.trim();
        if (!answer) { toast("Schreib zuerst eine Antwort", "error"); return; }
        this.current = await api(`/exercises/${id}/check`, { method: "POST", body: { answer } });
      }
      if (b.dataset.act === "again") { await this.generate(this.current.topic); return; }
      this.render();
      this.loadTopics();
    });
  },
};
