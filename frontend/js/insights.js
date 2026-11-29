// Insights: aggregated misconceptions and the weekly digest.
const SOURCE_LABELS = { cluster: "from questions", analyst: "analysing agent", exercises: "from practice", feynman: "from Feynman mode" };

const Insights = {
  course: null,

  init(course) {
    this.course = course;
    document.getElementById("digest-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api(`/courses/${course.id}/digest/send`, { method: "POST", body: { to: document.getElementById("digest-to").value } });
        toast("Digest sent");
      } catch (e) { toast(e.message, "error"); }
    });
  },

  async load() {
    const items = await api(`/courses/${this.course.id}/misconceptions`);
    document.getElementById("misconceptions").innerHTML = items.length ? items.map((m) => `
      <li><div class="row between"><strong>${esc(m.topic)}</strong><span class="badge">${SOURCE_LABELS[m.source] || m.source}</span></div>
        <div>${esc(m.text)}</div><div class="small muted insight-evidence">${esc(m.evidence)}</div></li>`).join("")
      : `<li>${emptyState("No recurring misconception yet", "Patterns become visible here only after enough anonymous evidence.", "idle")}</li>`;
    const url = `${API_BASE}/courses/${this.course.id}/digest.html?token=${getToken()}`;
    document.getElementById("digest-frame").src = url;
    document.getElementById("digest-open").href = url;
  },
};
