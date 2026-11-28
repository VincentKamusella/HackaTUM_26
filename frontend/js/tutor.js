// Tutor chat: persona modes, source-grounded answers, "go deeper / simpler / example" follow-ups.
const PERSONA_LABELS = { tutor: "Tutor", friend: "Study buddy", strict: "Strict" };

const Tutor = {
  courseId: null,
  session: "default",
  persona: "tutor",
  suggestions: [],

  init(courseId) {
    this.courseId = courseId;
    try { this.persona = localStorage.getItem("persona") || "tutor"; } catch { /* default */ }
    const personaEl = document.getElementById("persona");
    personaEl.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.value === this.persona));
    segmented(personaEl, (value) => {
      this.persona = value;
      try { localStorage.setItem("persona", value); } catch { /* not remembered */ }
      toast(`Mode: ${PERSONA_LABELS[value]}`);
    });
    const input = document.getElementById("chat-input");
    document.getElementById("chat-form").addEventListener("submit", (ev) => { ev.preventDefault(); this.send(); });
    input.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); this.send(); }
    });
    input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = `${Math.min(180, input.scrollHeight)}px`; });
    document.getElementById("tutor-clear").onclick = async () => {
      await api(`/courses/${this.courseId}/tutor/history?session=${this.session}`, { method: "DELETE" });
      this.load();
    };
    document.getElementById("chat").addEventListener("click", (ev) => this.onClick(ev));
    this.load();
  },

  setSuggestions(list) {
    this.suggestions = list;
    const box = document.getElementById("chat-suggestions");
    if (box) box.innerHTML = this.suggestionHtml();
  },

  suggestionHtml() {
    const base = [
      { text: "When do I use memoization and when bottom-up?" },
      { text: "Why does Dijkstra not work with negative edges?" },
      { text: "How do I apply the master theorem?" },
    ];
    return [...this.suggestions, ...base].slice(0, 5).map((s) =>
      `<button class="suggestion ${s.focus ? "focus" : ""}" data-suggest="${esc(s.text)}" data-style="${s.style || ""}">${s.focus ? "📌 " : ""}${esc(s.text)}</button>`).join("");
  },

  async load() {
    const history = await api(`/courses/${this.courseId}/tutor/history?session=${this.session}`);
    const chat = document.getElementById("chat");
    chat.innerHTML = history.length ? "" : `
      <div class="welcome">
        <h3>Ask anything about the lecture</h3>
        <p class="muted">Answers come only from your course material, with the slide they are on. A second agent checks every answer.
          Open <strong>Slides</strong> to read along.</p>
        <div class="suggestions" id="chat-suggestions">${this.suggestionHtml()}</div>
      </div>`;
    let lastQuestion = "";
    history.forEach((m) => {
      if (m.role === "user") lastQuestion = m.content;
      this.render(m, lastQuestion);
    });
  },

  render(m, question = "") {
    const chat = document.getElementById("chat");
    chat.querySelector(".welcome")?.remove();
    const el = document.createElement("div");
    el.className = `msg ${m.role}`;
    if (m.role === "user") {
      el.textContent = m.content;
    } else {
      const meta = m.meta || {};
      const v = meta.verification;
      const badges = [
        meta.persona && meta.persona !== "tutor" ? `<span class="badge">${PERSONA_LABELS[meta.persona]}</span>` : "",
        meta.homework_mode ? `<span class="badge warn">Homework mode: hints only</span>` : "",
        meta.research_used ? `<span class="badge primary" title="Deeper explanation prepared by the research agent – only from the lecture">✦ Research note</span>` : "",
        meta.focus ? `<span class="badge warn" title="${esc(meta.focus)}">📌 Your focus topic</span>` : "",
        v ? (v.supported ? `<span class="badge success" title="A second agent checked the answer against the sources">✓ Verified</span>`
                         : `<span class="badge warn" title="${esc((v.unsupported_claims || []).join("; "))}">Partly unverified</span>`) : "",
        meta.engine === "offline" ? `<span class="badge" title="No API key: answer assembled directly from the slides">Offline</span>` : "",
      ].join("");
      const covered = meta.covered !== false;
      const actions = covered && question && !meta.homework_mode ? `
        <div class="actions">
          ${meta.style !== "deeper" ? `<button class="btn soft" data-again="deeper" title="Detailed explanation from the research agent">✦ Go deeper</button>` : ""}
          ${meta.style !== "simple" ? `<button class="btn secondary" data-again="simple">Simpler</button>` : ""}
          ${meta.style !== "example" ? `<button class="btn secondary" data-again="example">Show an example</button>` : ""}
          ${typeof Voice !== "undefined" && Voice.canSpeak ? `<button class="btn ghost" data-speak title="Read aloud">🔊</button>` : ""}
        </div>` : "";
      const forward = !covered && question
        ? `<div class="actions"><button class="btn soft" data-forward="${esc(question)}">🔒 Ask the teaching team privately</button></div>` : "";
      el.innerHTML = `${md(m.content)}<div class="meta">${sourceChips(m.sources)}${badges}</div>${actions}${forward}`;
      el.dataset.text = m.content;
      el.dataset.question = question;
    }
    chat.appendChild(el);
    chat.scrollTop = chat.scrollHeight;
    return el;
  },

  onClick(ev) {
    const chip = ev.target.closest(".source-chip");
    if (chip) { Slides.open(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    const suggest = ev.target.closest("[data-suggest]");
    if (suggest) { this.send(suggest.dataset.suggest, suggest.dataset.style || "standard"); return; }
    const again = ev.target.closest("[data-again]");
    if (again) { this.send(again.closest(".msg").dataset.question, again.dataset.again); return; }
    const fwd = ev.target.closest("[data-forward]");
    if (fwd) this.forward(fwd.dataset.forward, fwd);
    const speak = ev.target.closest("[data-speak]");
    if (speak) Voice.speak(speak.closest(".msg").dataset.text || "");
  },

  async send(text, style = "standard") {
    const input = document.getElementById("chat-input");
    const question = (text ?? input.value).trim();
    if (!question) return null;
    if (text === undefined) { input.value = ""; input.style.height = "auto"; }
    const labels = { deeper: "✦ Go deeper: ", simple: "Simpler please: ", example: "With an example: " };
    this.render({ role: "user", content: (labels[style] || "") + question });
    const pending = this.render({ role: "assistant", content: "", sources: [], meta: {} });
    pending.innerHTML = `<span class="typing"><i></i><i></i><i></i></span> <span class="muted small">${
      style === "deeper" ? "The research agent is preparing a deeper explanation…" : "Searching the course material…"}</span>`;
    try {
      const reply = await api(`/courses/${this.courseId}/tutor/ask`, {
        method: "POST", body: { question, session: this.session, style, persona: this.persona },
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
      button.outerHTML = `<span class="badge success">Sent privately to the teaching team – see Problem board</span>`;
    } catch (e) { toast(e.message, "error"); }
  },
};
