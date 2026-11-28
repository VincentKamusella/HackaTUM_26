// Tutor chat: source-grounded answers with citations and verification badge.
const Tutor = {
  courseId: null,
  session: "default",
  onSourceClick: null,

  init(courseId, { onSourceClick } = {}) {
    this.courseId = courseId;
    this.onSourceClick = onSourceClick;
    const style = document.getElementById("tutor-style");
    style.onchange = () => document.getElementById("tutor-lang").classList.toggle("hidden", style.value !== "translate");
    document.getElementById("chat-form").addEventListener("submit", (ev) => { ev.preventDefault(); this.send(); });
    document.getElementById("chat-input").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); this.send(); }
    });
    document.getElementById("tutor-clear").onclick = async () => {
      await api(`/courses/${this.courseId}/tutor/history?session=${this.session}`, { method: "DELETE" });
      this.load();
    };
    document.getElementById("chat").addEventListener("click", (ev) => {
      const chip = ev.target.closest(".source-chip");
      if (chip && this.onSourceClick) this.onSourceClick(Number(chip.dataset.doc), Number(chip.dataset.page));
      const fwd = ev.target.closest("[data-forward]");
      if (fwd) this.forward(fwd.dataset.forward, fwd);
    });
    this.load();
  },

  async load() {
    const history = await api(`/courses/${this.courseId}/tutor/history?session=${this.session}`);
    const chat = document.getElementById("chat");
    chat.innerHTML = history.length ? "" : `<p class="empty">Stell deine erste Frage. Der Tutor zeigt dir, auf welcher Folie es steht.</p>`;
    let lastQuestion = "";
    history.forEach((m) => {
      if (m.role === "user") lastQuestion = m.content;
      this.render(m, lastQuestion);
    });
  },

  render(m, question = "") {
    const chat = document.getElementById("chat");
    chat.querySelector(".empty")?.remove();
    const el = document.createElement("div");
    el.className = `msg ${m.role}`;
    if (m.role === "user") {
      el.textContent = m.content;
    } else {
      const meta = m.meta || {};
      const v = meta.verification;
      const badges = [
        meta.homework_mode ? `<span class="badge warn">Hausaufgaben-Modus</span>` : "",
        v ? (v.supported ? `<span class="badge success" title="Zweiter Agent hat die Antwort gegen die Quellen geprüft">✓ geprüft</span>`
                         : `<span class="badge warn" title="${esc((v.unsupported_claims || []).join("; "))}">teilweise ungeprüft</span>`) : "",
        meta.engine === "offline" ? `<span class="badge" title="Kein API-Key: Antwort direkt aus den Folien">Offline</span>` : "",
      ].join("");
      const forward = meta.covered === false && question
        ? `<button class="btn secondary small" data-forward="${esc(question)}">Anonym an Lehrende senden</button>` : "";
      const speak = typeof Voice !== "undefined" && Voice.canSpeak
        ? `<button class="btn ghost small" data-speak title="Vorlesen">🔊</button>` : "";
      el.innerHTML = `${md(m.content)}<div class="meta">${sourceChips(m.sources)}${badges}${forward}${speak}</div>`;
      el.dataset.text = m.content;
    }
    chat.appendChild(el);
    chat.scrollTop = chat.scrollHeight;
    return el;
  },

  async send(text) {
    const input = document.getElementById("chat-input");
    const question = (text ?? input.value).trim();
    if (!question) return null;
    input.value = "";
    this.render({ role: "user", content: question });
    const pending = this.render({ role: "assistant", content: "…", sources: [], meta: {} });
    pending.innerHTML = `<span class="spinner"></span> <span class="muted small">sucht in den Folien…</span>`;
    try {
      const reply = await api(`/courses/${this.courseId}/tutor/ask`, {
        method: "POST",
        body: {
          question, session: this.session,
          style: document.getElementById("tutor-style").value,
          language: document.getElementById("tutor-lang").value || null,
        },
      });
      pending.remove();
      this.render(reply, question);
      return reply;
    } catch (e) {
      pending.remove();
      toast(e.message, "error");
      return null;
    }
  },

  async forward(question, button) {
    try {
      await api(`/courses/${this.courseId}/questions`, { method: "POST", body: { text: question, context: "general" } });
      button.outerHTML = `<span class="badge success">an Lehrende gesendet</span>`;
    } catch (e) { toast(e.message, "error"); }
  },
};
