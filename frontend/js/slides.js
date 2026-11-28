// Slide side panel next to the tutor chat: browse uploaded documents, search, jump to cited sources.
const Slides = {
  courseId: null,
  docs: [],
  doc: null,
  page: 1,

  async init(courseId) {
    this.courseId = courseId;
    this.docs = (await api(`/courses/${courseId}/documents`)).filter((d) => d.status === "ready" && !d.is_homework);
    const select = document.getElementById("doc-select");
    select.innerHTML = this.docs.map((d) => `<option value="${d.id}">${esc(d.title)}</option>`).join("");
    select.onchange = () => this.open(Number(select.value));
    document.getElementById("slides-toggle").onclick = () => this.toggle();
    document.getElementById("slides-close").onclick = () => this.toggle(false);
    document.getElementById("prev-page").onclick = () => this.doc && this.open(this.doc.id, this.page - 1);
    document.getElementById("next-page").onclick = () => this.doc && this.open(this.doc.id, this.page + 1);
    document.getElementById("lost-btn").onclick = (ev) => this.lost(ev.currentTarget);
    document.addEventListener("keydown", (ev) => {
      if (!this.isOpen() || ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
      if (ev.key === "ArrowLeft") this.open(this.doc.id, this.page - 1);
      if (ev.key === "ArrowRight") this.open(this.doc.id, this.page + 1);
    });
    let timer;
    document.getElementById("search").addEventListener("input", (ev) => {
      clearTimeout(timer);
      timer = setTimeout(() => this.search(ev.target.value).catch((e) => toast(e.message, "error")), 250);
    });
    document.getElementById("search-results").addEventListener("click", (ev) => {
      const chip = ev.target.closest(".source-chip");
      if (chip) this.open(Number(chip.dataset.doc), Number(chip.dataset.page));
    });
  },

  isOpen() { return !document.getElementById("slide-panel").classList.contains("hidden"); },

  toggle(force, { autoload = true } = {}) {
    const open = force ?? !this.isOpen();
    document.getElementById("slide-panel").classList.toggle("hidden", !open);
    document.getElementById("chat-layout").classList.toggle("with-slides", open);
    if (open && autoload && !this.doc && this.docs.length) {
      const first = this.docs.find((d) => d.kind === "slides") || this.docs[0];
      this.open(first.id);
    }
  },

  // Open a document page in the panel (used by source chips everywhere).
  async open(id, page = 1) {
    if (!this.isOpen()) this.toggle(true, { autoload: false });
    if (!this.doc || this.doc.id !== id) this.doc = await api(`/documents/${id}`);
    this.page = Math.min(Math.max(1, page), this.doc.pages.length || 1);
    document.getElementById("doc-select").value = String(id);
    const current = this.doc.pages.find((p) => p.page === this.page) || { heading: "", text: "" };
    document.getElementById("page-indicator").textContent = `${this.page} / ${this.doc.pages.length}`;
    document.getElementById("viewer-page").innerHTML = this.doc.renderable
      ? `<img src="/api/documents/${this.doc.id}/pages/${this.page}.png?token=${getToken()}" alt="${esc(current.heading)}">`
      : `<div class="page-text">${esc(current.text)}</div>`;
  },

  async search(q) {
    const el = document.getElementById("search-results");
    if (q.trim().length < 2) { el.innerHTML = ""; return; }
    const hits = await api(`/courses/${this.courseId}/search?q=${encodeURIComponent(q)}&k=5`);
    el.innerHTML = hits.length ? hits.map((h) => `
      <li>${sourceChips([h])}<div class="muted">${esc(h.kind === "recording" ? h.snippet.slice(0, 90) + "…" : h.heading)}</div></li>`).join("")
      : `<li class="muted">Nothing found in the course material.</li>`;
  },

  async lost(button) {
    try {
      const res = await api(`/courses/${this.courseId}/live/confusion`, {
        method: "POST", body: { document_id: this.doc?.id ?? null, page: this.doc ? this.page : null },
      });
      toast(res.accepted ? "Sent anonymously – the lecturer sees that people lost track." : "Already sent – please wait a moment.");
      button.disabled = true;
      setTimeout(() => { button.disabled = false; }, 30000);
    } catch (e) { toast(e.message, "error"); }
  },
};
