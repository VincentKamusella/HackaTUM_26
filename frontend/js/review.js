// Lecturer review of generated material: edit, preview, export (human in the loop).
const Review = {
  course: null,
  status: "draft",
  current: null,

  init(course) {
    this.course = course;
    document.getElementById("material-filter").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-status]");
      if (!b) return;
      this.status = b.dataset.status;
      document.querySelectorAll("#material-filter .btn").forEach((x) => x.classList.toggle("active", x === b));
      this.loadList();
    });
    const generate = (path, label) => (ev) => withBusy(ev.currentTarget, async () => {
      const m = await api(`/courses/${this.course.id}/materials/${path}`, { method: "POST", body: path === "exam" ? {} : undefined });
      toast(`${label} erzeugt – bitte prüfen`);
      this.open(m.id);
    });
    document.getElementById("gen-exam").onclick = generate("exam", "Probeklausur");
    document.getElementById("gen-tutorial").onclick = generate("tutorial", "Tutoriumsblatt");
    api(`/courses/${this.course.id}/exam-tasks`).then((tasks) => {
      document.getElementById("variant-task").innerHTML = tasks.map((t) =>
        `<option value="${t.chunk_id}">${esc(t.label)} – ${esc(t.heading)}${t.is_homework ? " (Hausaufgabe)" : ""}</option>`).join("");
    });
    document.getElementById("variant-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      withBusy(ev.submitter, async () => {
        const m = await api(`/courses/${this.course.id}/materials/variants`, {
          method: "POST", body: { chunk_id: Number(document.getElementById("variant-task").value), count: 3 },
        });
        toast("Varianten erzeugt – bitte prüfen");
        this.open(m.id);
      });
    });
    document.getElementById("material-list").addEventListener("click", (ev) => {
      const li = ev.target.closest("[data-material]");
      if (li) this.open(Number(li.dataset.material));
    });
    this.loadList();
  },

  async loadList() {
    const [list, drafts] = await Promise.all([
      api(`/courses/${this.course.id}/materials?status=${this.status}`),
      api(`/courses/${this.course.id}/materials?status=draft`),
    ]);
    const badge = document.getElementById("pending-count");
    badge.textContent = drafts.length;
    badge.classList.toggle("hidden", !drafts.length);
    document.getElementById("material-list").innerHTML = list.length ? list.map((m) => `
      <li class="cluster-item ${this.current && this.current.id === m.id ? "active" : ""}" data-material="${m.id}">
        <div class="cluster-title">${esc(m.title)}</div>
        <div class="small muted row"><span class="badge primary">${KIND_NAMES[m.kind] || m.kind}</span>
          <span>${fmtDate(m.created_at)}</span>${m.content.engine === "offline" ? `<span class="badge">Offline-Entwurf</span>` : ""}</div>
      </li>`).join("") : `<li class="empty">Nichts hier.</li>`;
  },

  accent() { return (this.course.style_profile || {}).accent_color; },

  async open(id) {
    document.querySelector('.tab[data-panel="panel-materials"]').click();
    const m = await api(`/materials/${id}`);
    this.current = m;
    if (m.status !== this.status) {
      this.status = m.status;
      document.querySelectorAll("#material-filter .btn").forEach((x) => x.classList.toggle("active", x.dataset.status === m.status));
    }
    this.loadList();
    this.render();
  },

  editorFields(m) {
    const c = m.content;
    if (m.kind === "slide") return `
      <label>Titel</label><input data-field="title" value="${esc(c.title)}">
      <label>Stichpunkte (eine Zeile pro Punkt)</label><textarea data-field="bullets" rows="6">${esc((c.bullets || []).join("\n"))}</textarea>
      <label>Beispiel</label><textarea data-field="example" rows="2">${esc(c.example || "")}</textarea>
      <label>Sprechernotizen</label><textarea data-field="speaker_notes" rows="3">${esc(c.speaker_notes || "")}</textarea>`;
    if (m.kind === "exercise") return `
      <label>Titel</label><input data-field="title" value="${esc(c.title)}">
      <label>Aufgabenstellung</label><textarea data-field="statement" rows="6">${esc(c.statement)}</textarea>
      ${(c.hints || []).map((h, i) => `<label>Tipp ${i + 1} (${["Richtung", "Methode", "erster Schritt"][i]})</label>
        <input data-hint="${i}" value="${esc(h)}">`).join("")}
      <label>Lösung</label><textarea data-field="solution" rows="5">${esc(c.solution)}</textarea>
      <label>Schwierigkeit (1–5)</label><input data-field="difficulty" type="number" min="1" max="5" value="${c.difficulty || 2}">`;
    if (m.kind === "faq") return `
      <label>Frage</label><input data-field="question" value="${esc(c.question)}">
      <label>Antwort</label><textarea data-field="answer" rows="6">${esc(c.answer)}</textarea>`;
    return `<p class="small muted">Für diesen Typ ist nur die Vorschau verfügbar.</p>`;
  },

  collect() {
    const content = {};
    document.querySelectorAll("#material-editor [data-field]").forEach((el) => {
      const key = el.dataset.field;
      content[key] = key === "bullets" ? el.value.split("\n").map((s) => s.trim()).filter(Boolean)
        : key === "difficulty" ? Number(el.value) : el.value;
    });
    const hints = [...document.querySelectorAll("#material-editor [data-hint]")].map((el) => el.value);
    if (hints.length) content.hints = hints;
    return content;
  },

  render() {
    const m = this.current;
    const el = document.getElementById("material-editor");
    const editable = m.status === "draft";
    el.innerHTML = `
      <div class="row between">
        <h2>${esc(m.title)}</h2>
        <span class="badge ${m.status === "published" ? "success" : m.status === "rejected" ? "danger" : "warn"}">${
          { draft: "Entwurf – wartet auf Freigabe", published: "freigegeben", rejected: "verworfen" }[m.status]}</span>
      </div>
      <p class="small muted">${KIND_NAMES[m.kind]} · ${m.content.engine === "claude" ? "von Claude im Stil der Vorlesung erzeugt" : "Offline-Entwurf aus den Folien"}
        · spart ca. ${m.minutes_saved} Min.</p>
      <div class="${["exam", "tutorial"].includes(m.kind) ? "" : "grid grid-2"}" style="align-items:start">
        <div class="material-card">${renderMaterialBody(m, this.accent())}
          <p class="small muted" style="margin-top:8px">Quellen: ${sourceChips(m.sources)}</p>
          ${(m.content.questions || []).length ? `<details class="small"><summary>Zugrunde liegende Fragen (${m.content.questions.length})</summary>
            <ul>${m.content.questions.map((q) => `<li>${esc(q)}</li>`).join("")}</ul></details>` : ""}
        </div>
        <div>${editable ? this.editorFields(m) : ""}</div>
      </div>
      <div class="row" style="margin-top:14px" id="review-actions">
        ${editable ? `<button class="btn success" data-act="publish">✓ Freigeben</button>
          <button class="btn secondary" data-act="save">Änderungen speichern</button>
          <button class="btn ghost" data-act="reject">Verwerfen</button>` : ""}
        ${m.status === "published" ? `<button class="btn secondary" data-act="unpublish">Freigabe zurückziehen</button>` : ""}
        ${m.status === "rejected" ? `<button class="btn secondary" data-act="publish">Doch freigeben</button>` : ""}
        ${["slide", "exercise", "faq", "exam", "tutorial"].includes(m.kind)
          ? `<a class="btn secondary" href="/api/materials/${m.id}/export.pptx?token=${getToken()}">Als PPTX exportieren</a>` : ""}
        <button class="btn ghost" data-act="delete">Löschen</button>
      </div>`;
    el.querySelector("#review-actions").addEventListener("click", (ev) => this.act(ev));
    document.dispatchEvent(new CustomEvent("materialrendered", { detail: m }));
  },

  async act(ev) {
    const b = ev.target.closest("[data-act]");
    if (!b) return;
    const m = this.current;
    await withBusy(b, async () => {
      if (b.dataset.act === "save") {
        const content = this.collect();
        this.current = await api(`/materials/${m.id}`, { method: "PATCH", body: { title: content.title || content.question, content } });
        toast("Gespeichert");
        this.render();
      }
      if (b.dataset.act === "publish") {
        if (m.status === "draft") {
          await api(`/materials/${m.id}`, { method: "PATCH", body: { content: this.collect() } });
        }
        this.current = await api(`/materials/${m.id}/publish`, { method: "POST" });
        toast("Freigegeben – Studierende wurden benachrichtigt");
        this.render();
      }
      if (b.dataset.act === "reject") {
        this.current = await api(`/materials/${m.id}/reject`, { method: "POST" });
        this.render();
      }
      if (b.dataset.act === "unpublish") {
        this.current = await api(`/materials/${m.id}/unpublish`, { method: "POST" });
        this.render();
      }
      if (b.dataset.act === "delete" && confirm("Material löschen?")) {
        await api(`/materials/${m.id}`, { method: "DELETE" });
        this.current = null;
        document.getElementById("material-editor").innerHTML = `<p class="empty">Gelöscht.</p>`;
      }
      await this.loadList();
    });
  },
};
