// Review of agent-drafted material inside the knowledge base: edit, preview, approve, export (human in the loop).
const Review = {
  course: null,
  current: null,

  init(course) {
    this.course = course;
  },

  // Kept for callers (live updates, router): the knowledge base owns the list now.
  loadList() { return Knowledge.loadList(); },

  accent() { return (this.course.style_profile || {}).accent_color; },

  async open(id) {
    if (Router.current !== "knowledge") Router.show("knowledge");
    const m = await api(`/materials/${id}`);
    this.current = m;
    Knowledge.view = { type: "material", id };
    await Knowledge.loadList();
    this.render();
  },

  editorFields(m) {
    const c = m.content;
    if (m.kind === "slide") return `
      <label>Title</label><input data-field="title" value="${esc(c.title)}">
      <label>Bullet points (one per line)</label><textarea data-field="bullets" rows="6">${esc((c.bullets || []).join("\n"))}</textarea>
      <label>Example</label><textarea data-field="example" rows="2">${esc(c.example || "")}</textarea>
      <label>Speaker notes</label><textarea data-field="speaker_notes" rows="3">${esc(c.speaker_notes || "")}</textarea>`;
    if (m.kind === "exercise") return `
      <label>Title</label><input data-field="title" value="${esc(c.title)}">
      <label>Statement</label><textarea data-field="statement" rows="6">${esc(c.statement)}</textarea>
      ${(c.hints || []).map((h, i) => `<label>Hint ${i + 1} (${["direction", "method", "first step"][i]})</label>
        <input data-hint="${i}" value="${esc(h)}">`).join("")}
      <label>Solution</label><textarea data-field="solution" rows="5">${esc(c.solution)}</textarea>
      <label>Difficulty (1–5)</label><input data-field="difficulty" type="number" min="1" max="5" value="${c.difficulty || 2}">`;
    if (m.kind === "faq") return `
      <label>Question</label><input data-field="question" value="${esc(c.question)}">
      <label>Answer</label><textarea data-field="answer" rows="6">${esc(c.answer)}</textarea>`;
    return `<p class="small muted">Only the preview is available for this type.</p>`;
  },

  collect() {
    const content = {};
    document.querySelectorAll("#kb-main [data-field]").forEach((el) => {
      const key = el.dataset.field;
      content[key] = key === "bullets" ? el.value.split("\n").map((s) => s.trim()).filter(Boolean)
        : key === "difficulty" ? Number(el.value) : el.value;
    });
    const hints = [...document.querySelectorAll("#kb-main [data-hint]")].map((el) => el.value);
    if (hints.length) content.hints = hints;
    return content;
  },

  render() {
    const m = this.current;
    const el = document.getElementById("kb-main");
    const editable = m.status === "draft";
    el.innerHTML = `
      <div class="row between">
        <h2>${esc(m.title)}</h2>
        <span class="badge ${m.status === "published" ? "success" : m.status === "rejected" ? "danger" : "warn"}">${
          { draft: "Draft – waiting for approval", published: "published", rejected: "rejected" }[m.status]}</span>
      </div>
      <p class="small muted">${KIND_NAMES[m.kind]} · ${m.content.engine === "llm" ? "drafted by the teaching assistant agent in the lecture's style" : "offline draft assembled from the slides"}
        · saves about ${m.minutes_saved} min</p>
      ${Knowledge.folderChips("material", m.id, m.status === "published")}
      <div class="${["exam", "tutorial"].includes(m.kind) ? "" : "grid grid-2"}" style="align-items:start">
        <div class="material-card">${renderMaterialBody(m, this.accent())}
          <p class="small muted" style="margin-top:8px">Sources: ${sourceChips(m.sources)}</p>
          ${(m.content.questions || []).length ? `<details class="small"><summary>Underlying questions and comments (${m.content.questions.length})</summary>
            <ul>${m.content.questions.map((q) => `<li>${esc(q)}</li>`).join("")}</ul></details>` : ""}
        </div>
        <div>${editable ? this.editorFields(m) : ""}</div>
      </div>
      <div class="row" style="margin-top:14px" id="review-actions">
        ${editable ? `<button class="btn success" data-act="publish">✓ Approve &amp; publish</button>
          <button class="btn secondary" data-act="save">Save changes</button>
          <button class="btn ghost" data-act="reject">Reject</button>` : ""}
        ${m.status === "published" ? `<button class="btn secondary" data-act="unpublish">Unpublish</button>` : ""}
        ${m.status === "rejected" ? `<button class="btn secondary" data-act="publish">Publish anyway</button>` : ""}
        ${["slide", "exercise", "faq", "exam", "tutorial"].includes(m.kind)
          ? `<a class="btn secondary" href="${API_BASE}/materials/${m.id}/export.pptx?token=${getToken()}">Export as PPTX</a>` : ""}
        <button class="btn ghost" data-act="delete">Delete</button>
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
        toast("Saved");
        this.render();
      }
      if (b.dataset.act === "publish") {
        if (m.status === "draft") {
          await api(`/materials/${m.id}`, { method: "PATCH", body: { content: this.collect() } });
        }
        this.current = await api(`/materials/${m.id}/publish`, { method: "POST" });
        toast("Published – students were notified");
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
      if (b.dataset.act === "delete" && confirm("Delete this material?")) {
        await api(`/materials/${m.id}`, { method: "DELETE" });
        this.current = null;
        Knowledge.view = null;
        toast("Deleted");
      }
      await Knowledge.loadList();
    });
  },
};
