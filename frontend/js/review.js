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
    if (m.kind === "slides") return `
      <label>Title of the sequence</label><input data-field="title" value="${esc(c.title || "")}">
      ${(c.slides || []).map((s, i) => `<fieldset class="slide-edit" data-slide="${i}" data-purpose="${esc(s.purpose || "")}">
        <legend>Slide ${i + 1} · ${esc(SLIDE_PURPOSE[s.purpose] || s.purpose || "")}</legend>
        <label>Title</label><input data-s="title" value="${esc(s.title || "")}">
        <label>Bullet points (one per line)</label><textarea data-s="bullets" rows="4">${esc((s.bullets || []).join("\n"))}</textarea>
        <label>Example</label><textarea data-s="example" rows="2">${esc(s.example || "")}</textarea>
        <label>Speaker notes</label><textarea data-s="speaker_notes" rows="2">${esc(s.speaker_notes || "")}</textarea>
      </fieldset>`).join("")}`;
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
    const slides = [...document.querySelectorAll("#kb-main [data-slide]")].map((fs) => {
      const v = (k) => fs.querySelector(`[data-s="${k}"]`).value;
      return { purpose: fs.dataset.purpose, title: v("title"), bullets: v("bullets").split("\n").map((t) => t.trim()).filter(Boolean),
        example: v("example"), speaker_notes: v("speaker_notes") };
    });
    if (slides.length) content.slides = slides;
    return content;
  },

  render() {
    const m = this.current;
    const el = document.getElementById("kb-main");
    const editable = m.status === "draft";
    el.innerHTML = `
      <div class="row between">
        <div><div class="eyebrow">${esc(KIND_NAMES[m.kind])}</div><h2 class="display">${esc(m.title)}</h2></div>
        ${statusPill(m.status, { draft: "Draft – waiting for approval", published: "Published", rejected: "Rejected" }[m.status])}
      </div>
      <p class="small muted">${m.content.engine === "llm" ? "Drafted by the teaching assistant agent from the course sources" : "Offline draft assembled from the course material"}
        · saves about ${m.minutes_saved} min</p>
      ${Knowledge.folderChips("material", m.id, m.status === "published")}
      <div class="${["exam", "tutorial"].includes(m.kind) ? "" : "grid grid-2"}" style="align-items:start">
        ${this.provenance(m)}
        <div class="material-card">${renderMaterialBody(m, this.accent())}
          <p class="small muted" style="margin-top:8px">Sources: ${sourceChips(m.sources)}</p>
          ${(m.content.questions || []).length ? `<details class="small"><summary>Underlying questions and comments (${m.content.questions.length})</summary>
            <ul>${m.content.questions.map((q) => `<li>${esc(q)}</li>`).join("")}</ul></details>` : ""}
        </div>
        <div>${editable ? this.editorFields(m) : ""}</div>
      </div>
      ${m.kind === "slides" ? `<p class="small muted" style="margin:14px 0 0">Publishing makes this material available to students; it does not close any knowledge-map gap. The map changes only after new student evidence.</p>` : ""}
      <div class="action-footer" id="review-actions">
        ${editable ? `<button class="btn success" data-act="publish">✓ Approve &amp; publish</button>
          <button class="btn secondary" data-act="save">Save changes</button>
          <button class="btn ghost" data-act="reject">Reject</button>` : ""}
        ${m.status === "published" ? `<button class="btn secondary" data-act="unpublish">Unpublish</button>` : ""}
        ${m.status === "rejected" ? `<button class="btn secondary" data-act="publish">Publish anyway</button>` : ""}
        ${["slide", "slides", "exercise", "faq", "exam", "tutorial"].includes(m.kind)
          ? `<a class="btn secondary" href="${API_BASE}/materials/${m.id}/export.pptx?token=${getToken()}">Export as PPTX</a>` : ""}
        <button class="btn ghost" data-act="delete">Delete</button>
      </div>`;
    el.querySelector("#review-actions").addEventListener("click", (ev) => this.act(ev));
    el.querySelectorAll(".source-chip").forEach((chip) => {
      chip.addEventListener("click", () => Slides.open(Number(chip.dataset.doc), Number(chip.dataset.page)));
    });
    document.dispatchEvent(new CustomEvent("materialrendered", { detail: m }));
  },

  provenance(m) {
    if (m.kind !== "slides") return "";
    const c = m.content || {};
    const style = c.style || {};
    const fidelity = {
      template_native: "Template-native",
      visually_derived: "Visually derived",
      course_consistent: "Course-consistent",
    }[style.fidelity] || "Course-consistent";
    const coverage = {
      covered: "Clearly explained",
      partly: "Mentioned but insufficient",
      not_covered: "No direct explanation found",
      uncertain: "Uncertain – needs review",
    }[c.coverage];
    return `<section class="insight material-provenance" style="grid-column:1/-1">
      <div class="eyebrow">Why this draft exists</div>
      <div class="row">${c.node_title ? `<strong>Knowledge-map node: ${esc(c.node_title)}</strong>` : ""}
        ${coverage ? statusPill(c.coverage, coverage) : ""}
        ${statusPill(style.fidelity === "template_native" ? "approved" : "draft", fidelity)}</div>
      ${c.misconception ? `<p class="why">Student pattern: ${esc(c.misconception)}</p>` : ""}
      <p class="small muted">${style.source_title ? `Style source: ${esc(style.source_title)}${style.layout_name ? ` · ${esc(style.layout_name)}` : ""}.` : "No visual source deck was selected; this draft follows course terminology and density only."}</p>
    </section>`;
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
