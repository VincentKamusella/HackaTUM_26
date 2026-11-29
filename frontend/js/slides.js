// Slide popup: source chips anywhere open the cited lecture page; arrows page through the document.
const Slides = {
  doc: null,
  page: 1,

  init() {
    const modal = document.getElementById("slide-modal");
    document.getElementById("slide-close").onclick = () => this.close();
    modal.addEventListener("click", (ev) => { if (ev.target === modal) this.close(); });
    document.getElementById("prev-page").onclick = () => this.doc && this.open(this.doc.id, this.page - 1);
    document.getElementById("next-page").onclick = () => this.doc && this.open(this.doc.id, this.page + 1);
    document.addEventListener("keydown", (ev) => {
      if (!this.isOpen()) return;
      if (ev.key === "Escape") this.close();
      if (ev.key === "ArrowLeft") this.open(this.doc.id, this.page - 1);
      if (ev.key === "ArrowRight") this.open(this.doc.id, this.page + 1);
    });
  },

  isOpen() { return !document.getElementById("slide-modal").classList.contains("hidden"); },

  close() { document.getElementById("slide-modal").classList.add("hidden"); },

  async open(id, page = 1) {
    try {
      if (!this.doc || this.doc.id !== id) this.doc = await api(`/documents/${id}`);
    } catch (e) { toast(e.message, "error"); return; }
    this.page = Math.min(Math.max(1, page), this.doc.pages.length || 1);
    const current = this.doc.pages.find((p) => p.page === this.page) || { heading: "", text: "" };
    document.getElementById("slide-title").textContent = this.doc.title;
    document.getElementById("page-indicator").textContent = `${this.page} / ${this.doc.pages.length}`;
    document.getElementById("viewer-page").innerHTML = this.doc.renderable
      ? `<img src="${API_BASE}/documents/${this.doc.id}/pages/${this.page}.png?token=${getToken()}" alt="${esc(current.heading)}">`
      : `<div class="page-text">${esc(current.text)}</div>`;
    document.getElementById("slide-modal").classList.remove("hidden");
  },
};
