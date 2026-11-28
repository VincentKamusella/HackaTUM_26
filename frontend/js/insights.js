// Lecturer insights: aggregated misconceptions and the weekly digest.
const SOURCE_LABELS = { cluster: "aus Fragen", exercises: "aus Übungen", feynman: "aus Feynman-Modus" };

const Insights = {
  course: null,

  init(course) {
    this.course = course;
    document.querySelector('.tab[data-panel="panel-insights"]').addEventListener("click", () => this.load());
    document.getElementById("digest-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api(`/courses/${course.id}/digest/send`, { method: "POST", body: { to: document.getElementById("digest-to").value } });
        toast("Digest gesendet");
      } catch (e) { toast(e.message, "error"); }
    });
  },

  async load() {
    const items = await api(`/courses/${this.course.id}/misconceptions`);
    document.getElementById("misconceptions").innerHTML = items.length ? items.map((m) => `
      <li><div class="row between"><strong>${esc(m.topic)}</strong><span class="badge">${SOURCE_LABELS[m.source] || m.source}</span></div>
        <div>${esc(m.text)}</div><div class="small muted">${esc(m.evidence)}</div></li>`).join("")
      : `<li class="empty">Noch keine Denkfehler erkannt. Mit API-Key analysiert Claude jedes Cluster; offline zählen gescheiterte Übungen.</li>`;
    const url = `/api/courses/${this.course.id}/digest.html?token=${getToken()}`;
    document.getElementById("digest-frame").src = url;
    document.getElementById("digest-open").href = url;
  },
};
