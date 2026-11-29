// Slide popup: source chips anywhere open the cited lecture page; arrows page through the document.
const Slides = {
  doc: null,
  page: 1,
  highlight: [],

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

  async open(id, page = 1, highlight = []) {
    try {
      if (!this.doc || this.doc.id !== id) this.doc = await api(`/documents/${id}`);
    } catch (e) { toast(e.message, "error"); return; }
    this.page = Math.min(Math.max(1, page), this.doc.pages.length || 1);
    this.highlight = Array.isArray(highlight) ? highlight : [];
    const current = this.doc.pages.find((p) => p.page === this.page) || { heading: "", text: "" };
    document.getElementById("slide-title").textContent = this.doc.title;
    document.getElementById("page-indicator").textContent = `${this.page} / ${this.doc.pages.length}`;
    const marks = this.highlight.map(([x, y, w, h]) =>
      `<i class="source-highlight" style="left:${x * 100}%;top:${y * 100}%;width:${(w - x) * 100}%;height:${(h - y) * 100}%"></i>`
    ).join("");
    document.getElementById("viewer-page").innerHTML = this.doc.renderable
      ? `<div class="source-page"><img src="${API_BASE}/documents/${this.doc.id}/pages/${this.page}.png?token=${getToken()}" alt="${esc(current.heading)}">${marks}</div>`
      : `<div class="page-text">${esc(current.text)}</div>`;
    document.getElementById("slide-modal").classList.remove("hidden");
  },
};
