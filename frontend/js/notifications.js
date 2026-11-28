// Notification bell for students: "Der Prof hat neues Material zu deiner Frage freigegeben".
const Notifications = {
  courseId: null,
  onOpen: null,

  init(courseId, { onOpen } = {}) {
    this.courseId = courseId;
    this.onOpen = onOpen;
    const slot = document.getElementById("notif-slot");
    slot.innerHTML = `
      <span class="notif">
        <button class="btn ghost small" id="notif-btn" aria-label="Benachrichtigungen">🔔 <span class="badge danger hidden" id="notif-count"></span></button>
        <div class="notif-panel card hidden" id="notif-panel"></div>
      </span>`;
    document.getElementById("notif-btn").onclick = () => this.toggle();
    document.getElementById("notif-panel").addEventListener("click", (ev) => {
      const item = ev.target.closest("[data-material]");
      if (item && this.onOpen) { this.onOpen(Number(item.dataset.material)); this.toggle(false); }
    });
    this.refresh();
  },

  async refresh() {
    const list = await api(`/courses/${this.courseId}/notifications`);
    const unread = list.filter((n) => !n.read).length;
    const count = document.getElementById("notif-count");
    count.textContent = unread;
    count.classList.toggle("hidden", !unread);
    document.getElementById("notif-panel").innerHTML = list.length ? `<ul class="list">${list.slice(0, 12).map((n) => `
      <li data-material="${n.material_id ?? ""}" class="${n.read ? "muted" : ""}" style="cursor:pointer">
        <div class="small">${esc(n.text)}</div><div class="small muted">${fmtDate(n.created_at)}</div></li>`).join("")}</ul>`
      : `<p class="empty small">Keine Benachrichtigungen.</p>`;
  },

  async toggle(force) {
    const panel = document.getElementById("notif-panel");
    const open = force ?? panel.classList.contains("hidden");
    panel.classList.toggle("hidden", !open);
    if (open) {
      await api(`/courses/${this.courseId}/notifications/read`, { method: "POST" });
      document.getElementById("notif-count").classList.add("hidden");
    }
  },
};
