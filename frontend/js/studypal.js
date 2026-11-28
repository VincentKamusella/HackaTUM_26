// Study Pal (chatbot_harness.md A6): the student explains a topic, a curious peer asks one question at a time.
// Lives inside the AI tutor view; the Tutor | Study Pal switch in the chat header toggles between the two.
// The server only sends the peer reply, the session state and a source hint; the analysis never reaches the client.
const StudyPal = {
  courseId: null,
  session: null,
  state: null,
  depth: "solid",
  mode: "tutor",
  busy: false,

  init(courseId) {
    this.courseId = courseId;
    segmented(document.getElementById("chat-mode"), (mode) => this.setMode(mode));
    segmented(document.getElementById("pal-depth"), (depth) => { this.depth = depth; });
    document.getElementById("pal-setup").addEventListener("submit", (ev) => { ev.preventDefault(); this.start(); });
    document.getElementById("pal-form").addEventListener("submit", (ev) => { ev.preventDefault(); this.send(); });
    document.getElementById("pal-end").addEventListener("click", () => this.end());
    document.getElementById("pal-mic").addEventListener("click", () => this.listen());
    const input = document.getElementById("pal-input");
    input.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); this.send(); }
    });
    input.addEventListener("input", () => {
      input.style.height = "auto"; input.style.height = `${Math.min(180, input.scrollHeight)}px`;
    });
    document.getElementById("pal").addEventListener("click", (ev) => {
      const chip = ev.target.closest("[data-doc]");
      if (chip) { Slides.open(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
      const act = ev.target.closest("[data-pal]");
      if (act?.dataset.pal === "again") this.reset();
      if (act?.dataset.pal === "tutor") this.switchTo("tutor");
    });
    api(`/courses/${courseId}/exercises/topics`).then((topics) => {
      document.getElementById("pal-topics").innerHTML = topics.map((t) => `<option value="${esc(t.name)}">`).join("");
    }).catch(() => {});
  },

  // --- mode switch -------------------------------------------------------------------------------
  setMode(mode) {
    this.mode = mode;
    const pal = mode === "study_pal";
    for (const id of ["chat", "chat-form", "chat-files", "voice-status", "chat-bottom"]) {
      const el = document.getElementById(id);
      if (!el) continue;
      if (pal) { el.dataset.palHidden = el.classList.contains("hidden") ? "1" : ""; el.classList.add("hidden"); }
      else if (el.dataset.palHidden !== undefined) { el.classList.toggle("hidden", el.dataset.palHidden === "1"); delete el.dataset.palHidden; }
    }
    document.getElementById("pal").classList.toggle("hidden", !pal);
    const title = document.getElementById("tchat-title");
    if (pal) { this.tutorTitle = title.textContent; title.textContent = "Study Pal"; }
    else if (this.tutorTitle) title.textContent = this.tutorTitle;
    document.getElementById("pal-slide-row").classList.toggle("hidden", !Slides.doc);
    if (pal && !this.session) document.getElementById("pal-topic").focus();
  },

  switchTo(mode) {
    document.querySelector(`#chat-mode button[data-value="${mode}"]`).click();
  },

  // --- session -----------------------------------------------------------------------------------
  async start() {
    const topic = document.getElementById("pal-topic").value.trim();
    if (topic.length < 2 || this.busy) return;
    const body = { topic, depth: this.depth, language: (navigator.language || "en").slice(0, 2).toLowerCase() };
    if (document.getElementById("pal-slide").checked && Slides.doc) Object.assign(body, { document_id: Slides.doc.id, page: Slides.page });
    if (!/^[a-z]{2}$/.test(body.language)) body.language = "en";
    this.busy = true;
    try {
      const turn = await api(`/courses/${this.courseId}/study-pal`, { method: "POST", body });
      this.session = turn.session_id;
      document.getElementById("pal-setup").classList.add("hidden");
      document.getElementById("pal-chat").innerHTML = "";
      document.getElementById("pal-chat").classList.remove("hidden");
      document.getElementById("pal-summary").classList.add("hidden");
      document.getElementById("tchat-title").textContent = `Study Pal · ${topic}`;
      this.bubble("assistant", turn.spoken_reply, turn.state === "ended" ? null : turn.source_hint);
      this.apply(turn);
      if (turn.state === "ended") this.ended(null, true);
    } catch (e) { toast(e.message, "error"); }
    finally { this.busy = false; }
  },

  async send() {
    const input = document.getElementById("pal-input");
    const text = input.value.trim();
    if (!text || !this.session || this.busy) return;
    input.value = ""; input.style.height = "auto";
    this.bubble("user", text);
    const thinking = this.bubble("assistant", "…", null, true);
    this.busy = true;
    try {
      const turn = await api(`/courses/${this.courseId}/study-pal/${this.session}`, { method: "POST", body: { text } });
      thinking.remove();
      this.bubble("assistant", turn.spoken_reply, turn.source_hint);
      this.apply(turn);
      if (turn.state === "wrap_up") await this.end();
    } catch (e) { thinking.remove(); toast(e.message, "error"); }
    finally { this.busy = false; input.focus(); }
  },

  apply(turn) {
    this.state = turn.state;
    document.getElementById("pal-form").classList.toggle("hidden", turn.state === "ended");
    if (turn.state !== "ended") document.getElementById("pal-input").focus();
  },

  async end() {
    if (!this.session) return;
    try {
      const summary = await api(`/courses/${this.courseId}/study-pal/${this.session}/end`, { method: "POST" });
      this.ended(summary);
    } catch (e) { toast(e.message, "error"); }
  },

  ended(summary, notFound = false) {
    this.state = "ended";
    document.getElementById("pal-form").classList.add("hidden");
    const el = document.getElementById("pal-summary");
    const again = `<button type="button" class="btn" data-pal="again">New session</button>
      <button type="button" class="btn secondary" data-pal="tutor">Try Tutor mode</button>`;
    if (notFound || !summary) {
      el.innerHTML = `<div class="row">${again}</div>`;
    } else {
      const list = (items, render) => items.length ? `<ul>${items.map(render).join("")}</ul>` : "";
      const chip = (s) => s ? `<button type="button" class="source-chip" data-doc="${s.document_id}" data-page="${s.page}">${esc(s.label)}</button>` : "";
      el.innerHTML = `
        <h3>What you explained about ${esc(summary.topic)}</h3>
        ${summary.key_epiphanies.length
          ? `<p class="small muted">Points where your explanation held up, in your own words:</p>${list(summary.key_epiphanies, (e) => `<li>${esc(e)}</li>`)}`
          : `<p class="muted">Nothing settled yet. That's fine: the next session builds on this one.</p>`}
        ${summary.remaining_gaps.length ? `<h4>Worth revisiting</h4>${list(summary.remaining_gaps, (g) => `<li>${esc(g.text)} ${chip(g.source)}</li>`)}` : ""}
        ${summary.reflection_question ? `<p class="pal-reflect"><strong>To think about:</strong> ${esc(summary.reflection_question)}</p>` : ""}
        ${summary.course_sources.length ? `<div class="pal-sources">${summary.course_sources.map((s) => chip(s)).join("")}</div>` : ""}
        <div class="row">${again}</div>`;
    }
    el.classList.remove("hidden");
    el.scrollIntoView({ behavior: "smooth", block: "nearest" });
  },

  reset() {
    this.session = null; this.state = null;
    document.getElementById("pal-chat").classList.add("hidden");
    document.getElementById("pal-summary").classList.add("hidden");
    document.getElementById("pal-form").classList.add("hidden");
    document.getElementById("pal-setup").classList.remove("hidden");
    document.getElementById("tchat-title").textContent = "Study Pal";
    document.getElementById("pal-topic").select();
  },

  // --- rendering & voice -------------------------------------------------------------------------
  bubble(role, text, hint, pending = false) {
    const chat = document.getElementById("pal-chat");
    const el = document.createElement("div");
    el.className = `msg ${role}${pending ? " pending" : ""}`;
    el.innerHTML = `<div class="msg-text">${esc(text)}</div>${hint
      ? `<div class="meta"><button type="button" class="source-chip" data-doc="${hint.document_id}" data-page="${hint.page}">Open ${esc(hint.label)}</button></div>` : ""}`;
    chat.appendChild(el);
    chat.scrollTop = chat.scrollHeight;
    return el;
  },

  async listen() {
    if (!Voice.canListen) { toast("This browser cannot record audio", "error"); return; }
    const mic = document.getElementById("pal-mic");
    try {
      const text = await Voice.listen({ onState: (s) => mic.classList.toggle("listening", s === "listening") });
      mic.classList.remove("listening");
      if (text) { const input = document.getElementById("pal-input"); input.value = `${input.value} ${text}`.trim(); input.focus(); }
    } catch (e) { mic.classList.remove("listening"); toast(e.message, "error"); }
  },
};
