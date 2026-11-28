// Notification bell: approved material and replies from the teaching team.
const Notifications = {
  courseId: null,
  handlers: {},

  init(courseId, handlers = {}) {
    this.courseId = courseId;
    this.handlers = handlers;
    document.getElementById("notif-slot").innerHTML = `
      <span class="notif">
        <button class="btn secondary small" id="notif-btn" aria-label="Notifications">${icon("bell")}<span class="dot-count hidden" id="notif-count"></span></button>
        <div class="card popover hidden" id="notif-panel"></div>
      </span>`;
    document.getElementById("notif-btn").onclick = () => this.toggle();
    document.getElementById("notif-panel").addEventListener("click", (ev) => {
      const item = ev.target.closest("[data-note]");
      if (!item) return;
      if (item.dataset.question) this.handlers.onQuestion?.(Number(item.dataset.question));
      else if (item.dataset.material) this.handlers.onMaterial?.(Number(item.dataset.material));
      this.toggle(false);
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
      <li data-note data-material="${n.material_id ?? ""}" data-question="${n.question_id ?? ""}" class="${n.read ? "muted" : ""}" style="cursor:pointer">
        <div class="small">${n.question_id ? "💬 " : "✨ "}${esc(n.text)}</div><div class="tiny muted">${fmtDate(n.created_at)}</div></li>`).join("")}</ul>`
      : `<p class="empty small">No notifications.</p>`;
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
