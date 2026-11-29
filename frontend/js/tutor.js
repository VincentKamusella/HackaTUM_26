// The chatbot (Delia): several chats per course (list on the left, like ChatGPT), Delia as the avatar.
// One chatbot with selectable modes (backend: agents/chatbot.py, listed by GET /tutor/modes):
//   Tutor     – source-grounded answers, "go deeper / simpler / example" follow-ups,
//   Study Pal – the student explains, the chatbot asks one question at a time; ends with a summary.
// A chat can switch modes at any time; every turn of every mode lives in the same chat and history.
const Tutor = {
  courseId: null,
  session: null,
  chats: [],
  suggestions: [],
  modes: [],
  mode: "tutor",
  palActive: false, // a Study Pal round is running in this chat
  palTopic: "",
  palDepth: "solid",
  palTopics: [], // this course's topics (slide headings), for the "go deep" suggestions
  palPicking: false, // the setup strip is open during a running round to go deep on a topic

  init(courseId) {
    this.courseId = courseId;
    const input = document.getElementById("chat-input");
    document.getElementById("chat-form").addEventListener("submit", (ev) => { ev.preventDefault(); this.send(); });
    input.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); this.send(); }
    });
    input.addEventListener("input", () => {
      input.style.height = "auto"; input.style.height = `${Math.min(180, input.scrollHeight)}px`;
      this.listening(input.value.trim().length > 0);
    });
    input.addEventListener("blur", () => this.listening(false));
    document.getElementById("chat").addEventListener("click", (ev) => this.onClick(ev));
    this.setupFiles();
    this.setupModes();

    // chat list (tutor-chats.js): new, collapse; everything else lives in ChatList
    for (const id of ["tchat-new", "tchat-new-top", "tchat-new-head"]) {
      document.getElementById(id)?.addEventListener("click", () => this.newChat());
    }
    ChatList.init();
    const chatEl = document.getElementById("chat");
    const bottom = document.getElementById("chat-bottom");
    chatEl.addEventListener("scroll", () => {
      bottom.classList.toggle("hidden", chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 160);
    });
    bottom.addEventListener("click", () => chatEl.scrollTo({ top: chatEl.scrollHeight, behavior: "smooth" }));
    document.getElementById("tchats-collapse").addEventListener("click", () => this.setCollapsed(true));
    document.getElementById("tchats-open").addEventListener("click", () => this.setCollapsed(false));
    document.getElementById("tchat-menu").addEventListener("click", () => document.body.classList.toggle("nav-open"));
    const small = window.matchMedia("(max-width: 920px)").matches;
    this.setCollapsed(small || this.pref("tutor.collapsed") === "1", false);

    this.start();
  },

  pref(key, value) {
    try {
      if (value === undefined) return localStorage.getItem(key);
      localStorage.setItem(key, value);
    } catch { /* private mode: no preferences */ }
    return null;
  },

  setCollapsed(on, remember = true) {
    document.getElementById("tutor-app").classList.toggle("collapsed", on);
    if (remember && !window.matchMedia("(max-width: 920px)").matches) this.pref("tutor.collapsed", on ? "1" : "0");
  },

  // open the last chat of this course, else the newest one, else a new empty chat
  async start() {
    await ChatList.load();
    const last = this.pref(`tutor.chat.${this.courseId}`);
    const pick = this.chats.find((c) => c.id === last) || this.chats[0];
    if (pick) this.open(pick.id); else this.newChat();
  },

  refreshTitle() {
    const chat = ChatList.find(this.session);
    document.getElementById("tchat-title").textContent = chat ? chat.title : "New chat";
  },

  open(id) {
    this.session = id;
    this.pendingFolder = null;
    this.pref(`tutor.chat.${this.courseId}`, id);
    this.refreshTitle();
    ChatList.render();
    if (window.matchMedia("(max-width: 920px)").matches) this.setCollapsed(true, false);
    return this.load();
  },

  newChat() {
    const id = `c-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`;
    if (ChatList.view !== "list") { ChatList.view = "list"; document.getElementById("tchats-search").value = ""; }
    this.open(id);
    document.getElementById("chat-input").focus();
  },

  // Suggested questions are no longer shown in the chat; focus.js still calls this, so it stays as a no-op store.
  setSuggestions(list) {
    this.suggestions = list;
  },

  async load() {
    const session = this.session;
    const history = await api(`/courses/${this.courseId}/tutor/history?session=${encodeURIComponent(session)}`);
    if (session !== this.session) return; // the student switched chats meanwhile
    const chat = document.getElementById("chat");
    chat.innerHTML = history.length ? "" : this.welcomeHtml();
    let lastQuestion = "";
    history.forEach((m) => {
      if (m.role === "user") lastQuestion = m.content;
      this.render(m, lastQuestion);
    });
    // only a check on the chat's latest answer is still open; older unanswered ones were passed by
    const lastAnswer = [...history].reverse().find((m) => m.role === "assistant");
    const status = lastAnswer?.meta?.gap_check?.status;
    const live = status === "asked" || status === "offered" ? lastAnswer.id : null;
    if (this.checkData && this.checkData.id !== live) { this.bubbleClose(); this.checkData = null; }
    if (!this.checkData) this.bubbleClose(); // a bubble of the chat shown before
    this.setCheckOpen(status === "asked" ? lastAnswer.id : null);
    // the chat continues in the mode of its last turn while a Study Pal round is still running
    const last = history[history.length - 1];
    this.palActive = Boolean(last && last.mode === "study_pal" && last.meta.state !== "ended");
    if (this.palActive) { this.palTopic = last.meta.topic || this.palTopic; this.setMode("study_pal"); }
    else if (history.length) this.setMode("tutor");
    else this.setMode(this.mode);
    if (typeof Onboarding !== "undefined") Onboarding.offer(); // an empty map: Delia asks once what you can already do
  },

  welcomeHtml() {
    const pal = this.mode === "study_pal";
    const info = this.modeInfo(this.mode);
    this.delia("idle");
    return `<div class="welcome">
        <h3>${pal ? "Explain it to Study Pal" : "Ask Delia anything about the lecture"}</h3>
        <p class="muted">${pal ? esc(info?.description || "")
          : "Answers come only from your course material, with the slide they are on. A second agent checks every answer. Click a source to see the slide."}</p>
      </div>`;
  },

  // --- modes: one chatbot, selectable modes -------------------------------------------------------
  async setupModes() {
    const box = document.getElementById("chat-mode");
    try { this.modes = await api(`/courses/${this.courseId}/tutor/modes`); } catch { this.modes = [{ name: "tutor", label: "Tutor" }]; }
    // picker under the input (like a model picker): the button shows the current mode, the menu opens upwards
    const pick = document.getElementById("mode-pick"), menu = document.getElementById("mode-menu");
    menu.innerHTML = this.modes.map((m) => `<button type="button" role="option" data-value="${m.name}">
      <span class="mode-menu-label">${esc(m.label)}</span>
      <span class="mode-menu-desc">${esc(m.description || "")}</span></button>`).join("");
    box.classList.toggle("hidden", this.modes.length < 2);
    const toggle = (open) => { menu.classList.toggle("hidden", !open); pick.setAttribute("aria-expanded", open); };
    pick.addEventListener("click", () => toggle(menu.classList.contains("hidden")));
    menu.addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-value]");
      if (!b) return;
      toggle(false);
      this.setMode(b.dataset.value);
      if (!document.getElementById("chat-form").classList.contains("hidden")) document.getElementById("chat-input").focus();
    });
    document.addEventListener("click", (ev) => { if (!box.contains(ev.target)) toggle(false); });
    box.addEventListener("keydown", (ev) => { if (ev.key === "Escape") { toggle(false); pick.focus(); } });
    document.getElementById("mode-setup").addEventListener("submit", (ev) => { ev.preventDefault(); this.startPal(); });
    document.getElementById("chat-end").addEventListener("click", () => this.endPal());
    document.getElementById("pal-deepen").addEventListener("click", () => { this.palPicking = !this.palPicking; this.renderSetup(); });
    api(`/courses/${this.courseId}/exercises/topics`).then((topics) => {
      this.palTopics = topics.map((t) => t.name);
      document.getElementById("topic-list").innerHTML = topics.map((t) => `<option value="${esc(t.name)}">`).join("");
      this.renderSetup();
    }).catch(() => {});
    this.setMode(this.mode);
  },

  modeInfo(name) { return this.modes.find((m) => m.name === name); },

  setMode(mode, { topic } = {}) {
    if (!this.modeInfo(mode) && this.modes.length) mode = "tutor";
    this.mode = mode;
    if (topic) this.palTopic = topic;
    const pal = mode === "study_pal";
    document.querySelectorAll("#mode-menu button").forEach((b) => {
      b.classList.toggle("active", b.dataset.value === mode);
      b.setAttribute("aria-selected", b.dataset.value === mode);
    });
    const info = this.modeInfo(mode);
    document.getElementById("mode-pick").innerHTML = `${esc(info?.label || "Tutor")}
      <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>`;
    document.getElementById("chat-input").placeholder = info?.placeholder || "Ask Delia anything about the lecture…";
    document.getElementById("chat-attach").classList.toggle("hidden", pal);
    if (pal && this.files.length) this.clearFiles();
    document.getElementById("chat-end").classList.toggle("hidden", !(pal && this.palActive));
    if (!(pal && this.palActive)) this.palPicking = false;
    document.getElementById("pal-deepen").classList.toggle("hidden", !(pal && this.palActive));
    document.getElementById("chat-form").classList.toggle("hidden", pal && !this.palActive);
    const welcome = document.querySelector("#chat .welcome");
    if (welcome) welcome.outerHTML = this.welcomeHtml();
    this.renderSetup();
    if (typeof PalVoice !== "undefined") PalVoice.sync(); // Talk button; a voice session ends with its round
  },

  // The Study Pal strip. Before a round: start talking freely, a topic is optional. During a round
  // (palPicking): pick a topic of this course to go deep on; that starts a new round on it.
  renderSetup() {
    const form = document.getElementById("mode-setup");
    const picking = this.palActive && this.palPicking;
    const show = this.mode === "study_pal" && (!this.palActive || picking);
    form.classList.toggle("hidden", !show);
    if (!show) return;
    const typed = form.querySelector("input[name=topic]")?.value;
    const depths = this.modeInfo("study_pal")?.options?.depths || [];
    const voice = typeof PalVoice !== "undefined" && PalVoice.enabled;
    // one quiet row: topic, depth, start. Delia's line above already says what Study Pal does.
    const buttons = picking
      ? `<button class="btn" type="submit">Go deep on it</button><button class="btn ghost" type="button" id="pal-pick-cancel">Cancel</button>`
      : voice ? `<button class="btn" type="button" id="pal-start-talk" title="Talk to Study Pal">Start talking</button><button class="btn ghost small" type="submit" title="Type instead of talking">or type</button>`
        : `<button class="btn" type="submit">Start</button>`;
    form.innerHTML = `
      ${picking ? `<p class="mode-setup-lead"><strong>Go deep on one topic.</strong> It has to be part of this course.</p>` : ""}
      <div class="mode-setup-row">
        <input class="mode-setup-topic" name="topic" list="topic-list" ${picking ? "required minlength=\"2\"" : ""} autocomplete="off"
          aria-label="Topic" placeholder="${picking ? "Topic" : "Topic (optional)"}" value="${esc(typed || this.palTopic)}">
        <div class="segmented small" id="pal-depth" role="group" aria-label="How well do you know it?" title="How well do you know it?">
          ${depths.map((d) => `<button type="button" data-value="${d.name}" class="${d.name === this.palDepth ? "active" : ""}">${esc(d.label)}</button>`).join("")}
        </div>
        <div class="mode-setup-actions">${buttons}</div>
      </div>
      ${Slides.doc && !picking ? `<label class="mode-setup-slide"><input type="checkbox" name="slide"> From the open slide</label>` : ""}`;
    // the course's topics are suggestions of the input (datalist #topic-list), no chips
    segmented(form.querySelector("#pal-depth"), (d) => { this.palDepth = d; });
    const input = form.querySelector("input[name=topic]");
    form.querySelector("#pal-start-talk")?.addEventListener("click", () => this.startPal({ talk: true }));
    form.querySelector("#pal-pick-cancel")?.addEventListener("click", () => { this.palPicking = false; this.renderSetup(); });
    if (picking) input.focus();
  },

  async startPal({ talk = false } = {}) {
    const form = document.getElementById("mode-setup");
    const topic = form.querySelector("input[name=topic]").value.trim(); // empty: free round
    if (this.palPicking && topic.length < 2) return;
    if (this.palPicking && typeof PalVoice !== "undefined" && PalVoice.active) { talk = true; PalVoice.stop(); } // the voice goes on, on the new topic
    this.palTopic = topic;
    this.palPicking = false;
    const lang = "en"; // the round follows the language the student actually uses (study_pal.detect_language)
    const body = { session: this.session, topic, depth: this.palDepth, language: /^[a-z]{2}$/.test(lang) ? lang : "en" };
    if (form.querySelector("input[name=slide]")?.checked && Slides.doc) Object.assign(body, { document_id: Slides.doc.id, page: Slides.page });
    try {
      const msg = await api(`/courses/${this.courseId}/tutor/study-pal/start`, { method: "POST", body });
      this.render(msg);
      this.palActive = msg.meta.state !== "ended";
      this.setMode("study_pal");
      if (this.palActive && talk) PalVoice.start();
      else if (this.palActive) document.getElementById("chat-input").focus();
      ChatList.load().then(() => this.refreshTitle()).catch(() => {});
    } catch (e) { toast(e.message, "error"); }
  },

  async endPal() {
    if (typeof PalVoice !== "undefined") PalVoice.stop();
    try {
      const msg = await api(`/courses/${this.courseId}/tutor/study-pal/end`, { method: "POST", body: { session: this.session } });
      this.render(msg);
      this.palActive = false;
      this.setMode("study_pal"); // shows the setup for another round; the summary offers the way back to Tutor
    } catch (e) { toast(e.message, "error"); }
  },

  async sendPal(text) {
    const input = document.getElementById("chat-input");
    const typed = text === undefined;
    const explanation = (text ?? input.value).trim();
    if (!explanation) return null;
    if (!this.palActive) { this.renderSetup(); toast("Start Study Pal first"); return null; }
    if (typed) { input.value = ""; input.style.height = "auto"; }
    const asked = this.render({ role: "user", mode: "study_pal", content: explanation });
    const pending = this.render({ role: "assistant", content: "", sources: [], meta: {} });
    pending.innerHTML = `<span class="typing"><i></i><i></i><i></i></span> <span class="muted small">Study Pal is thinking about your explanation…</span>`;
    this.avatar(pending, "think");
    try {
      const reply = await api(`/courses/${this.courseId}/tutor/ask`, {
        method: "POST", body: { question: explanation, session: this.session, mode: "study_pal" },
      });
      pending.remove();
      if (reply.meta?.question_id && !asked.dataset.id) {
        asked.dataset.id = reply.meta.question_id;
        asked.insertAdjacentHTML("beforeend", this.toolsHtml("user"));
      }
      this.render(reply);
      this.announceNote(reply.meta?.map_note); // what this turn put on the knowledge map
      ChatList.load().then(() => this.refreshTitle()).catch(() => {});
      if (reply.meta.state === "wrap_up") await this.endPal();
      return reply;
    } catch (e) {
      pending.remove();
      toast(e.message, "error");
      return null;
    }
  },

  renderPal(m) {
    const chat = document.getElementById("chat");
    chat.querySelector(".welcome")?.remove();
    const meta = m.meta || {};
    const el = document.createElement("div");
    el.className = "msg assistant pal";
    if (m.id) el.dataset.id = m.id;
    const chip = (s, prefix = "") => s ? `<button type="button" class="source-chip" data-doc="${s.document_id}" data-page="${s.page}">${prefix}${esc(s.label)}</button>` : "";
    const s = meta.summary;
    const summary = s ? `
      <div class="pal-summary">
        <h4>Your explanation · ${esc(s.topic)}</h4>
        ${s.key_epiphanies.length ? `<ul>${s.key_epiphanies.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>`
          : `<p class="muted small">Nothing settled yet. That's fine: the next round builds on this one.</p>`}
        ${s.remaining_gaps.length ? `<h4>Worth revisiting</h4><ul>${s.remaining_gaps.map((g) => `<li>${esc(g.text)} ${chip(g.source)}</li>`).join("")}</ul>` : ""}
        ${s.reflection_question ? `<p class="pal-reflect"><strong>To think about:</strong> ${esc(s.reflection_question)}</p>` : ""}
        <div class="actions"><button type="button" class="btn soft" data-mode-switch="tutor">Back to Tutor</button></div>
      </div>` : "";
    el.innerHTML = `<div class="pal-label">Study Pal${meta.topic ? ` · ${esc(meta.topic)}` : ""}</div>
      <div class="msg-text"></div>
      ${!s && meta.source_hint ? `<div class="meta">${chip(meta.source_hint, "Open ")}</div>` : ""}${this.mapNoteHtml(meta.map_note, false)}${this.palWebHtml(meta.web)}${summary}
      ${m.id ? `<div class="msg-tools"><button type="button" class="mtool" data-copy title="Copy" aria-label="Copy"><svg class="icon" viewBox="0 0 24 24"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg></button></div>` : ""}`;
    const body = el.querySelector(".msg-text");
    if (m.content) { body.innerHTML = md(m.content); body.classList.add("md"); } // formulas in LaTeX render like in the tutor
    el.dataset.text = m.content;
    this.avatar(el, s ? "done" : meta.state === "repair" ? "explain" : "listen");
    chat.appendChild(el);
    chat.scrollTop = chat.scrollHeight;
    return el;
  },

  // What the research agent found on the web when the course material does not cover the topic: the explanation
  // (LaTeX like the tutor) and its sources, folded so it does not give the answer away while the student explains.
  palWebHtml(web) {
    if (!web?.summary) return "";
    const links = (web.sources || []).map((src) => `<li><a href="${esc(src.url)}" target="_blank" rel="noopener">${esc(src.title || src.url)}</a></li>`).join("");
    return `<details class="pal-web"><summary>Explanation and sources</summary>
      <div class="md">${md(web.summary)}</div>${links ? `<ul class="pal-web-src">${links}</ul>` : ""}</details>`;
  },

  render(m, question = "") {
    if (m.mode === "study_pal" && m.role === "assistant") return this.renderPal(m);
    if (m.role === "assistant" && m.meta?.check_feedback) return this.renderCheckFeedback(m);
    const chat = document.getElementById("chat");
    chat.querySelector(".welcome")?.remove();
    const el = document.createElement("div");
    el.className = `msg ${m.role}`;
    if (m.id) el.dataset.id = m.id;
    if (m.role === "user") {
      const files = (m.meta && m.meta.attachments) || m.localFiles || [];
      el.innerHTML = `${files.length ? `<div class="msg-files">${files.map((f) => this.fileHtml(f)).join("")}</div>` : ""}<div class="msg-text"></div>`;
      el.querySelector(".msg-text").textContent = m.content;
      if (m.id) el.insertAdjacentHTML("beforeend", this.toolsHtml("user"));
    } else {
      const meta = m.meta || {};
      const v = meta.verification;
      const badges = [
        meta.homework_mode ? `<span class="badge warn">Homework mode: hints only</span>` : "",
        meta.research_used ? `<span class="badge primary" title="Deeper explanation prepared by the research agent – only from the lecture">✦ Research note</span>` : "",
        meta.focus ? `<span class="badge warn" title="${esc(meta.focus)}">📌 Your focus topic</span>` : "",
        this.verifyBadge(meta),
        meta.covered === false && meta.engine === "llm" ? `<span class="badge" title="The uploaded course material does not cover this. Delia explained it from general knowledge: it may not be exam-relevant, and the lecture may use other notation.">Not from your course material</span>` : "",
        meta.engine === "offline" ? `<span class="badge" title="No API key: answer assembled directly from the slides">Offline</span>` : "",
        meta.attachments_read === false ? `<span class="badge warn" title="Photos can only be read with Claude; PDFs through their text">Attachment not read</span>` : "",
      ].join("");
      const covered = meta.covered !== false;
      const answered = covered || meta.engine === "llm"; // with a model every question gets a real answer
      const actions = answered && question && !meta.homework_mode ? `
        <div class="actions">
          ${meta.style !== "deeper" ? `<button class="btn soft" data-again="deeper" title="Detailed explanation from the research agent">✦ Go deeper</button>` : ""}
          ${meta.style !== "simple" ? `<button class="btn secondary" data-again="simple">Simpler</button>` : ""}
          ${meta.style !== "example" ? `<button class="btn secondary" data-again="example">Show an example</button>` : ""}
          ${meta.topic && this.modeInfo("study_pal") ? `<button class="btn soft" data-handoff="${esc(meta.topic)}" title="Test your understanding: explain it to Study Pal">🎓 Explain it back</button>` : ""}
          ${typeof Voice !== "undefined" && Voice.canSpeak ? `<button class="btn ghost" data-speak title="Read aloud">🔊</button>` : ""}
        </div>` : "";
      const forward = !covered && question
        ? `<div class="actions"><button class="btn soft" data-forward="${esc(question)}">🔒 Ask the teaching team privately</button></div>` : "";
      el.innerHTML = `${md(m.content)}<div class="meta">${sourceChips(m.sources)}${badges}</div>${this.adaptedHtml(meta.adapted)}${this.mapNoteHtml(meta.map_note, meta.map_note_pending)}${actions}${forward}${m.id ? this.toolsHtml("assistant", meta.feedback) : ""}`;
      if (m.id && meta.map_note_pending) this.awaitMapNote(m.id);
      if (m.id && meta.verification_pending) this.awaitVerification(m.id);
      el.dataset.text = m.content;
      el.dataset.question = question;
      // Delia's face follows the answer: unsure when the material does not cover it, explaining on follow-ups
      this.avatar(el, !answered ? "unsure" : ["deeper", "example", "simple"].includes(meta.style) ? "explain" : "idle");
    }
    chat.appendChild(el);
    if (m.role === "assistant" && m.id && m.meta?.gap_check) this.showCheck(el, m.id, m.meta.gap_check);
    chat.scrollTop = chat.scrollHeight;
    // only the newest answer can be regenerated
    chat.querySelectorAll("[data-regen]").forEach((b, i, all) => { b.hidden = i < all.length - 1; });
    return el;
  },

  // --- streaming: the answer appears while it is written --------------------------------------------------------
  // POST /tutor/ask-stream sends server-sent events: "delta" {text so far}, then "done" (the stored message) or "error".
  async askStream(body, onText) {
    const token = getToken();
    const res = await fetch(`${API_BASE}/courses/${this.courseId}/tutor/ask-stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify(body),
    });
    if (res.status === 401) { window.location.href = "/index.html"; throw new Error("Not signed in"); }
    if (!res.ok || !res.body) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch {}
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, cut);
        buffer = buffer.slice(cut + 2);
        const kind = (block.match(/^event: (.*)$/m) || [])[1];
        const data = JSON.parse((block.match(/^data: (.*)$/m) || [, "{}"])[1]);
        if (kind === "delta") onText(data.text);
        else if (kind === "done") return data;
        else if (kind === "error") throw new Error(data.detail || "Delia could not answer");
      }
    }
    throw new Error("The answer was interrupted");
  },

  // the pending bubble shows the answer so far (rendered at most once per frame)
  showPartial(el, text) {
    el._partial = text;
    if (el._frame) return;
    el._frame = requestAnimationFrame(() => {
      el._frame = null;
      if (!el.isConnected) return;
      let body = el.querySelector(":scope > .partial");
      if (!body) {
        el.querySelector(":scope > .typing")?.remove();
        el.querySelector(":scope > .muted")?.remove();
        el.insertAdjacentHTML("beforeend", `<div class="partial"></div>`);
        body = el.querySelector(":scope > .partial");
        this.avatar(el, "explain");
      }
      body.innerHTML = md(el._partial);
      const chat = document.getElementById("chat");
      if (chat.scrollHeight - chat.scrollTop - chat.clientHeight < 220) chat.scrollTop = chat.scrollHeight;
    });
  },

  // --- the answer check runs after the answer is shown --------------------------------------------------------
  verifyBadge(meta) {
    if (meta.verification_pending) {
      return `<span class="badge checking" data-verify title="A second agent is checking the cited statements against the slides">Checking…</span>`;
    }
    const v = meta.verification;
    if (!v) return "";
    const corrected = meta.corrected_after_check ? " · corrected" : "";
    return v.supported
      ? `<span class="badge success" data-verify title="A second agent checked the answer against the sources">✓ Verified</span>`
      : `<span class="badge warn" data-verify title="${esc((v.unsupported_claims || []).join("; "))}">Partly unverified${corrected}</span>`;
  },

  awaitVerification(id, tries = 0) {
    this.verifyTimers = this.verifyTimers || {};
    clearTimeout(this.verifyTimers[id]);
    this.verifyTimers[id] = setTimeout(async () => {
      try {
        const m = await api(`/courses/${this.courseId}/tutor/messages/${id}`);
        if (!m.meta.verification_pending || tries >= 6) { this.onVerification({ message_id: id, message: m }); return; }
      } catch { return; }
      this.awaitVerification(id, tries + 1);
    }, 4000);
  },

  // result of the background check (WebSocket "tutor.verification", or the poll above)
  async onVerification({ message_id, corrected, message }) {
    clearTimeout(this.verifyTimers?.[message_id]);
    const el = document.querySelector(`#chat .msg.assistant[data-id="${message_id}"]`);
    if (!el) return;
    try { message = message || await api(`/courses/${this.courseId}/tutor/messages/${message_id}`); } catch { return; }
    if (corrected || message.meta.corrected_after_check) {
      const fresh = this.render(message, el.dataset.question || ""); // re-render with the corrected text, in place
      el.replaceWith(fresh);
      return;
    }
    const badge = el.querySelector("[data-verify]");
    const html = this.verifyBadge(message.meta);
    if (badge) badge.outerHTML = html || "";
  },

  // --- Delia's speech bubble: she speaks from her place under the chat (#delia-dock) --------------------------
  // html: what she says; actions: [{ label, primary, run }] as buttons under it.
  // Which nodes of the student's map shaped this answer (backend: services/learner_profile.py). A click opens the node.
  adaptedHtml(list) {
    if (!list?.length) return "";
    const word = { mastered: "you can do this", partly: "partly known", gap: "new for you" };
    return `<div class="adapted"><span class="ad-label" title="Delia read your knowledge map before she answered">Adapted to your map</span>${list.map((a) =>
      `<button type="button" class="ad-chip ${esc(a.state)}" data-map-node="${Number(a.node_id)}" title="${esc(word[a.state] || a.state)}. Open on your map."><b>${esc(a.title)}</b>: ${esc(a.how)}</button>`).join("")}</div>`;
  },

  bubble(html, actions = []) {
    const el = document.getElementById("delia-bubble");
    if (!el) return;
    this.bubbleActs = actions;
    el.innerHTML = `<div class="db-text">${html}</div>${actions.length ? `<div class="db-actions">${actions.map((a, i) =>
      `<button type="button" class="btn small ${a.primary ? "" : "secondary"}" data-bubble="${i}">${esc(a.label)}</button>`).join("")}</div>` : ""}`;
    el.classList.remove("hidden");
    document.getElementById("delia-says").textContent = "";
    if (!el.dataset.bound) {
      el.dataset.bound = "1";
      el.addEventListener("click", (ev) => {
        const b = ev.target.closest("[data-bubble]");
        if (b) this.bubbleActs[Number(b.dataset.bubble)]?.run();
      });
    }
  },

  bubbleClose() {
    const el = document.getElementById("delia-bubble");
    if (!el || el.classList.contains("hidden")) return;
    el.classList.add("hidden");
    el.innerHTML = "";
    this.delia(this.deliaBase);
  },

  // --- Delia's check question: a suspected gap is tested before anything is filed -------------------------------
  // Delia first offers the test in her bubble ("offered"). Yes: the question appears in the bubble ("asked") and the
  // student answers in the chat; a wrong answer files the gap. No: skipped, the chat goes on. A finished check
  // stays in the chat as a small note under the answer it belonged to.
  checkHtml(id, check) {
    const done = { passed: "answered", partial: "answered", failed: "answered", skipped: "skipped" }[check.status] || "";
    const fmt = (t) => (typeof cmFmt === "function" ? cmFmt(t) : esc(t));
    return `<div class="delia-check done" data-check-for="${id}" role="note" aria-label="Delia's check question">
      <div class="dc-av">${this.hasDelia() ? Delia.svg("idle", { still: true, label: "Delia" }) : ""}</div>
      <div class="dc-bubble"><div class="dc-label">Quick check${done ? ` · ${done}` : ""}</div>
        <div class="dc-q">${fmt(check.question)}</div>
      </div></div>`;
  },

  showCheck(msgEl, id, check) {
    document.querySelector(`#chat [data-check-for="${id}"]`)?.remove();
    const fmt = (t) => (typeof cmFmt === "function" ? cmFmt(t) : esc(t));
    const de = this.looksGerman(check.question);
    if (check.status === "offered") {
      this.checkData = { id, check };
      this.setCheckOpen(null);
      this.delia("found", { base: false });
      this.bubble(esc(de ? "Hey, ich habe das Gefühl, hier hakt es noch ein bisschen. Willst du kurz testen, ob du das checkst?"
        : "Hey, I get the feeling this part isn't quite sitting yet. Want to quickly test whether you've got it?"), [
        { label: de ? "Ja, testen" : "Yes, test me", primary: true, run: () => this.acceptCheck(id) },
        { label: de ? "Nein, weiter" : "No, go on", run: () => this.skipCheck(id) },
      ]);
      return;
    }
    if (check.status === "asked") {
      this.checkData = { id, check };
      this.delia("listen", { base: false });
      this.bubble(`<div class="dc-label">Quick check</div><div class="dc-q">${fmt(check.question)}</div>
        <div class="small muted">${de ? "Antworte einfach im Chat." : "Just answer in the chat."}</div>`,
        [{ label: de ? "Überspringen" : "Skip", run: () => this.skipCheck(id) }]);
      this.setCheckOpen(id);
      document.getElementById("chat-input").focus();
      return;
    }
    if (this.checkData?.id === id) { this.bubbleClose(); this.checkData = null; this.setCheckOpen(null); }
    if (check.status !== "skipped") msgEl.insertAdjacentHTML("afterend", this.checkHtml(id, check)); // a declined offer leaves no trace
  },

  looksGerman(text) { return /[äöüß]|\b(der|die|das|und|ist|nicht|wie|was|warum|welche[rs]?|ein[e]?)\b/i.test(text || ""); },

  setCheckOpen(id) {
    this.openCheck = id;
    const input = document.getElementById("chat-input");
    if (this.mode !== "tutor") return;
    input.placeholder = id ? "Answer Delia's question (or ask something else)…" : (this.modeInfo("tutor")?.placeholder || "Ask Delia anything about the lecture…");
  },

  // The open offer or question is over: Delia's bubble closes; an answered question stays as a note in the chat.
  closeCheck(status) {
    const d = this.checkData;
    this.checkData = null;
    this.bubbleClose();
    this.setCheckOpen(null);
    if (!d || status === "skipped") return;
    const msg = document.querySelector(`#chat .msg[data-id="${d.id}"]`);
    if (msg && !document.querySelector(`#chat [data-check-for="${d.id}"]`)) msg.insertAdjacentHTML("afterend", this.checkHtml(d.id, { ...d.check, status: "passed" }));
  },

  async acceptCheck(id) {
    try {
      const check = await api(`/courses/${this.courseId}/tutor/messages/${id}/gap-check`, { method: "POST", body: { action: "accept" } });
      this.showCheck(document.querySelector(`#chat .msg[data-id="${id}"]`), id, check);
    } catch (e) { toast(e.message, "error"); }
  },

  async skipCheck(id) {
    try {
      await api(`/courses/${this.courseId}/tutor/messages/${id}/gap-check`, { method: "POST", body: { action: "skip" } });
      this.closeCheck("skipped");
    } catch (e) { toast(e.message, "error"); }
  },

  renderCheckFeedback(m) {
    const chat = document.getElementById("chat");
    const meta = m.meta || {};
    const fb = meta.check_feedback;
    if (this.checkData) this.closeCheck("answered");
    const el = document.createElement("div");
    el.className = `msg assistant delia-feedback ${fb.verdict}`;
    if (m.id) el.dataset.id = m.id;
    const mark = { correct: "✓", partly: "◐", wrong: "✗" }[fb.verdict] || "";
    const actions = fb.verdict === "wrong" && meta.topic && this.modeInfo("study_pal")
      ? `<div class="actions"><button class="btn soft" data-handoff="${esc(meta.topic)}" title="Work through it by explaining it to Study Pal">🎓 Explain it back</button></div>` : "";
    el.innerHTML = `<div class="dc-label">Quick check ${mark}</div>${md(m.content)}${this.mapNoteHtml(meta.map_note, false)}${actions}`;
    el.dataset.text = m.content;
    this.avatar(el, fb.verdict === "correct" ? "done" : fb.verdict === "wrong" ? "found" : "explain");
    chat.appendChild(el);
    chat.scrollTop = chat.scrollHeight;
    return el;
  },

  // --- knowledge map note: what the analysing agent filed after this answer, with the student's say ---------
  mapNoteHtml(note, pending) {
    if (!note) {
      return pending ? `<div class="map-note checking" data-map-note><span class="mn-dot"></span><span class="small muted">Checking whether this points to a gap on your knowledge map…</span></div>` : "";
    }
    const fmt = (t) => (typeof cmFmt === "function" ? cmFmt(t) : esc(t));
    const path = note.path.map((p, i) => `<span class="${i === note.path.length - 1 ? "mn-leaf" : ""}">${fmt(p.title)}</span>`).join(`<span class="mn-sep">›</span>`);
    const show = `<button type="button" class="btn ghost small" data-note="show">Show on my map →</button>`;
    let body, actions;
    if (note.status === "rejected") {
      body = `<div class="mn-text muted">Okay – I won't note “${fmt(note.title)}” on your knowledge map.</div>`;
      actions = "";
    } else if (note.status === "confirmed") {
      body = `${note.where ? `<div class="mn-quote"><span class="small muted">In your work</span>${fmt(note.where)}</div>` : ""}<div class="mn-text">${fmt(note.statement)}</div><div class="mn-where">On your map: ${path}</div>
        <div class="small muted">It stays open until you close it with one check question.</div>`;
      actions = show;
    } else {
      body = `<div class="mn-text">${fmt(note.statement)}</div>
        <div class="mn-where">${note.known ? "This is already open on your knowledge map:" : note.created ? "It is not on the knowledge map yet. If that's right, I'll add it for you under" : "If that's right, I'll note it on your knowledge map under"} ${path}</div>`;
      actions = `<span class="small muted">Is that right?</span>
        <button type="button" class="btn small" data-note="right">Yes, that's it</button>
        <button type="button" class="btn secondary small" data-note="wrong">No, not really</button>${note.node_id ? show : ""}`;
    }
    return `<div class="map-note ${note.status}" data-map-note data-node="${note.node_id}">
      <div class="mn-head"><svg class="icon" viewBox="0 0 24 24"><circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="6" r="2.5"/><circle cx="19" cy="18" r="2.5"/><path d="M7.4 11 16.6 7M7.4 13l9.2 4"/></svg>Knowledge map${note.proposed && note.status !== "rejected" ? `<span class="badge">new node</span>` : ""}</div>
      ${body}${actions ? `<div class="mn-actions">${actions}</div>` : ""}</div>`;
  },

  // the analysis runs after the answer; the note arrives over the WebSocket (or by asking once more)
  onMapNote({ message_id, note, check }) {
    const msg = document.querySelector(`#chat .msg[data-id="${message_id}"]`);
    if (!msg) return;
    clearTimeout(this.noteTimers?.[message_id]);
    if (check) this.showCheck(msg, message_id, check);
    const html = this.mapNoteHtml(note, false);
    const old = msg.querySelector("[data-map-note]");
    if (old) old.outerHTML = html;
    else if (html) (msg.querySelector(".meta") || msg).insertAdjacentHTML("afterend", html);
    if (note) document.getElementById("chat").scrollTop += 80;
    this.announceNote(note);
  },

  // Delia reacts to a fresh note. Filed without a test (the student said so outright, or was completely lost):
  // she says what she updated; it can be changed on the map.
  announceNote(note) {
    if (!note || note.status === "rejected") return;
    this.delia("found", { base: false, hold: 4000 });
    if (note.status !== "confirmed" || !note.direct) return;
    const de = this.looksGerman(note.statement);
    const fmt = (t) => (typeof cmFmt === "function" ? cmFmt(t) : esc(t));
    const found = note.where ? (de ? "Ich habe den Fehler in deiner Rechnung gefunden. " : "I found the mistake in your work. ") : "";
    this.bubble(de ? `${found}Ich habe „${fmt(note.title)}“ auf deiner Knowledge Map als Lücke eingetragen. Du kannst das dort noch ändern.`
      : `${found}I've marked “${fmt(note.title)}” as a gap on your knowledge map. You can still change it there.`, [
      { label: de ? "Auf der Map zeigen" : "Show on my map", primary: true, run: () => { this.bubbleClose(); Router.show("map", { focus: note.node_id }); } },
      { label: "OK", run: () => this.bubbleClose() },
    ]);
  },

  awaitMapNote(id, tries = 0) {
    this.noteTimers = this.noteTimers || {};
    clearTimeout(this.noteTimers[id]);
    this.noteTimers[id] = setTimeout(async () => {
      try {
        const m = await api(`/courses/${this.courseId}/tutor/messages/${id}`);
        if (m.meta.map_note || !m.meta.map_note_pending || tries >= 4) { this.onMapNote({ message_id: id, note: m.meta.map_note || null, check: m.meta.gap_check || null }); return; }
      } catch { this.onMapNote({ message_id: id, note: null }); return; }
      this.awaitMapNote(id, tries + 1);
    }, 6000);
  },

  async noteTool(ev) {
    const b = ev.target.closest("[data-note]");
    if (!b) return false;
    const card = b.closest("[data-map-note]"), msg = b.closest(".msg");
    if (b.dataset.note === "show") { Router.show("map", { focus: Number(card.dataset.node) }); return true; }
    await withBusy(b, async () => {
      const note = await api(`/courses/${this.courseId}/tutor/messages/${msg.dataset.id}/map-note`, { method: "POST", body: { verdict: b.dataset.note } });
      card.outerHTML = this.mapNoteHtml(note, false);
      toast(note.status === "confirmed" ? "Noted on your knowledge map" : "Okay, not noted");
    });
    return true;
  },

  toolsHtml(role, feedback) {
    const i = (d) => `<svg class="icon" viewBox="0 0 24 24">${d}</svg>`;
    const copy = `<button type="button" class="mtool" data-copy title="Copy" aria-label="Copy">${i('<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>')}</button>`;
    if (role === "user") {
      return `<div class="msg-tools">${copy}<button type="button" class="mtool" data-edit title="Edit and resend" aria-label="Edit">${i('<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>')}</button></div>`;
    }
    return `<div class="msg-tools">${copy}
      <button type="button" class="mtool ${feedback === "up" ? "on" : ""}" data-fb="up" title="Good answer" aria-label="Good answer" aria-pressed="${feedback === "up"}">${i('<path d="M7 10v11H3V10zM7 10l5-7a2 2 0 0 1 3 2l-1 5h6a2 2 0 0 1 2 2l-2 7a2 2 0 0 1-2 2H7"/>')}</button>
      <button type="button" class="mtool ${feedback === "down" ? "on" : ""}" data-fb="down" title="Bad answer" aria-label="Bad answer" aria-pressed="${feedback === "down"}">${i('<path d="M17 14V3h4v11zM17 14l-5 7a2 2 0 0 1-3-2l1-5H4a2 2 0 0 1-2-2l2-7a2 2 0 0 1 2-2h11"/>')}</button>
      <button type="button" class="mtool" data-regen title="Answer again" aria-label="Answer again">${i('<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>')}</button></div>`;
  },

  async messageTool(ev) {
    const b = ev.target.closest(".mtool");
    if (!b) return false;
    const msg = b.closest(".msg");
    const id = msg?.dataset.id;
    if ("copy" in b.dataset) {
      const text = msg.classList.contains("user") ? msg.querySelector(".msg-text")?.textContent : msg.dataset.text;
      try { await navigator.clipboard.writeText(text || ""); toast("Copied"); } catch { toast("Copy is not allowed here", "error"); }
    }
    if (b.dataset.fb && id) {
      const value = b.classList.contains("on") ? null : b.dataset.fb;
      try {
        await api(`/courses/${this.courseId}/tutor/messages/${id}/feedback`, { method: "PATCH", body: { value } });
        msg.querySelectorAll("[data-fb]").forEach((x) => { const on = x.dataset.fb === value; x.classList.toggle("on", on); x.setAttribute("aria-pressed", on); });
        if (value) toast(value === "up" ? "Thanks for the feedback" : "Thanks – this helps the teaching team improve the material");
        if (value === "up") this.delia("done", { base: false, hold: 3000 });
      } catch (e) { toast(e.message, "error"); }
    }
    if ("regen" in b.dataset && id) this.regenerate(msg, id);
    if ("edit" in b.dataset && id) this.editQuestion(msg, id);
    return true;
  },

  async regenerate(msg, id) {
    msg.innerHTML = `<span class="typing"><i></i><i></i><i></i></span> <span class="muted small">Delia is answering again…</span>`;
    this.avatar(msg, "think");
    try {
      const reply = await api(`/courses/${this.courseId}/tutor/messages/${id}/regenerate`, { method: "POST" });
      const question = msg.previousElementSibling?.querySelector(".msg-text")?.textContent || "";
      msg.remove();
      this.render(reply, question);
    } catch (e) { toast(e.message, "error"); this.load(); }
  },

  editQuestion(msg, id) {
    if (msg.querySelector(".medit")) return;
    const text = msg.querySelector(".msg-text")?.textContent || "";
    const later = [];
    for (let n = msg.nextElementSibling; n; n = n.nextElementSibling) later.push(n);
    msg.classList.add("editing");
    msg.insertAdjacentHTML("beforeend", `<div class="medit"><textarea rows="3" aria-label="Edit your question"></textarea>
      <div class="row" style="justify-content:flex-end;gap:6px"><button type="button" class="btn ghost small" data-cancel>Cancel</button>
      <button type="button" class="btn small" data-resend>Send</button></div></div>`);
    const box = msg.querySelector(".medit textarea");
    box.value = text;
    box.focus();
    msg.querySelector("[data-cancel]").onclick = () => { msg.querySelector(".medit").remove(); msg.classList.remove("editing"); };
    msg.querySelector("[data-resend]").onclick = async () => {
      const next = box.value.trim();
      if (!next) return;
      if (later.length && !confirm("Editing this question replaces it and every message after it. Continue?")) return;
      try {
        await api(`/courses/${this.courseId}/tutor/messages/${id}/truncate`, { method: "POST" });
        later.forEach((n) => n.remove());
        msg.remove();
        this.send(next);
      } catch (e) { toast(e.message, "error"); }
    };
  },

  onClick(ev) {
    if (ev.target.closest("[data-note]")) { this.noteTool(ev); return; }
    const skip = ev.target.closest("[data-check-skip]");
    if (skip) { this.skipCheck(Number(skip.dataset.checkSkip)); return; }
    if (ev.target.closest(".mtool")) { this.messageTool(ev); return; }
    const onMap = ev.target.closest("[data-map-node]");
    if (onMap) { Router.show("map", { focus: Number(onMap.dataset.mapNode) }); return; }
    const chip = ev.target.closest(".source-chip");
    if (chip) { Slides.open(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    const suggest = ev.target.closest("[data-suggest]");
    if (suggest) { this.send(suggest.dataset.suggest, suggest.dataset.style || "standard"); return; }
    const again = ev.target.closest("[data-again]");
    if (again) { this.send(again.closest(".msg").dataset.question, again.dataset.again); return; }
    const handoff = ev.target.closest("[data-handoff]");
    if (handoff) { this.palActive = false; this.setMode("study_pal", { topic: handoff.dataset.handoff }); return; }
    const switchTo = ev.target.closest("[data-mode-switch]");
    if (switchTo) { this.setMode(switchTo.dataset.modeSwitch); document.getElementById("chat-input").focus(); return; }
    const fwd = ev.target.closest("[data-forward]");
    if (fwd) this.forward(fwd.dataset.forward, fwd);
    const speak = ev.target.closest("[data-speak]");
    if (speak) Voice.speak(speak.closest(".msg").dataset.text || "");
  },

  async send(text, style = "standard") {
    if (this.mode === "study_pal") return this.sendPal(text);
    const input = document.getElementById("chat-input");
    const typed = text === undefined;
    const question = (text ?? input.value).trim();
    const files = typed ? this.files.slice() : [];
    if (!question && !files.length) return null;
    if (this.checkData?.check.status === "offered") this.closeCheck("skipped"); // the student goes on: the offer is over
    else if (!this.checkData) this.bubbleClose();
    if (typed) { input.value = ""; input.style.height = "auto"; this.clearFiles(); }
    const labels = { deeper: "✦ Go deeper: ", simple: "Simpler please: ", example: "With an example: " };
    const shown = question || "Please look at the attached file and explain it using the lecture.";
    const asked = this.render({
      role: "user", content: (labels[style] || "") + shown,
      localFiles: files.map((f) => ({ name: f.name, type: f.type, url: f.url })),
    });
    const pending = this.render({ role: "assistant", content: "", sources: [], meta: {} });
    pending.innerHTML = `<span class="typing"><i></i><i></i><i></i></span> <span class="muted small">${
      style === "deeper" ? "The research agent is preparing a deeper explanation…"
        : this.openCheck ? "Delia is reading your answer…" : "Delia is searching the course material…"}</span>`;
    this.avatar(pending, "think");
    try {
      let reply;
      if (files.length) {
        const form = new FormData();
        form.append("question", question);
        form.append("session", this.session);
        form.append("style", style);
        files.forEach((f) => form.append("files", f.file, f.name));
        reply = await api(`/courses/${this.courseId}/tutor/ask-files`, { method: "POST", form });
      } else {
        reply = await this.askStream({ question, session: this.session, style }, (text) => this.showPartial(pending, text));
      }
      pending.remove();
      if (reply.meta?.question_id && !asked.dataset.id) {
        asked.dataset.id = reply.meta.question_id;
        asked.insertAdjacentHTML("beforeend", this.toolsHtml("user"));
      }
      if (this.checkData && !reply.meta?.check_feedback) this.closeCheck("skipped"); // asked something else instead
      this.render(reply, question);
      // a new chat gets its title from the first question; the list moves it to the top
      const folder = this.pendingFolder;
      this.pendingFolder = null;
      (folder ? ChatList.patch(this.session, { folder_id: folder }) : ChatList.load())
        .then(() => this.refreshTitle()).catch(() => {});
      return reply;
    } catch (e) {
      pending.remove();
      this.delia("unsure", { says: "Something went wrong. Try again." });
      toast(e.message, "error");
      return null;
    }
  },

  // --- attachments: paperclip, drag and drop, paste ---------------------------------------------
  files: [],
  ACCEPT: ["image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf"],
  MAX_FILES: 4,
  MAX_BYTES: 8 * 1024 * 1024,

  setupFiles() {
    const picker = document.getElementById("chat-file");
    document.getElementById("chat-attach").addEventListener("click", () => picker.click());
    picker.addEventListener("change", () => { this.addFiles([...picker.files]); picker.value = ""; });
    document.getElementById("chat-files").addEventListener("click", (ev) => {
      const rm = ev.target.closest("[data-rm]");
      if (rm) this.removeFile(Number(rm.dataset.rm));
    });
    const pane = document.querySelector(".tmain");
    pane.addEventListener("dragover", (ev) => { if (ev.dataTransfer?.types.includes("Files")) { ev.preventDefault(); pane.classList.add("dropping"); } });
    pane.addEventListener("dragleave", (ev) => { if (ev.target === pane || !pane.contains(ev.relatedTarget)) pane.classList.remove("dropping"); });
    pane.addEventListener("drop", (ev) => {
      if (!ev.dataTransfer?.files.length) return;
      ev.preventDefault();
      pane.classList.remove("dropping");
      this.addFiles([...ev.dataTransfer.files]);
    });
    document.getElementById("chat-input").addEventListener("paste", (ev) => {
      const pasted = [...(ev.clipboardData?.files || [])];
      if (pasted.length) { ev.preventDefault(); this.addFiles(pasted); }
    });
  },

  addFiles(list) {
    for (const file of list) {
      if (!this.ACCEPT.includes(file.type)) { toast(`${file.name}: only photos and PDFs`, "error"); continue; }
      if (file.size > this.MAX_BYTES) { toast(`${file.name} is larger than 8 MB`, "error"); continue; }
      if (this.files.length >= this.MAX_FILES) { toast(`At most ${this.MAX_FILES} files per message`, "error"); break; }
      this.files.push({ file, name: file.name || "pasted image.png", type: file.type, url: URL.createObjectURL(file) });
    }
    this.renderFiles();
    document.getElementById("chat-input").focus();
  },

  removeFile(i) {
    const [f] = this.files.splice(i, 1);
    if (f) URL.revokeObjectURL(f.url);
    this.renderFiles();
  },

  clearFiles() {
    this.files = []; // object URLs stay alive: the sent message still shows the previews
    this.renderFiles();
  },

  renderFiles() {
    const box = document.getElementById("chat-files");
    box.classList.toggle("hidden", !this.files.length);
    box.innerHTML = this.files.map((f, i) => `<div class="tfile">${this.fileHtml(f, false)}
      <button type="button" class="tfile-rm" data-rm="${i}" aria-label="Remove ${esc(f.name)}" title="Remove">×</button></div>`).join("");
  },

  fileUrl(f) {
    return f.url || `${API_BASE}/courses/${this.courseId}/tutor/files/${f.id}?token=${encodeURIComponent(getToken() || "")}`;
  },

  fileHtml(f, link = true) {
    const url = this.fileUrl(f);
    const body = f.type.startsWith("image/")
      ? `<img src="${esc(url)}" alt="${esc(f.name)}" loading="lazy">`
      : `<span class="pdf-chip"><svg class="icon" viewBox="0 0 24 24"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/></svg>${esc(f.name)}</span>`;
    return link ? `<a class="msg-file" href="${esc(url)}" target="_blank" rel="noopener" title="${esc(f.name)}">${body}</a>` : `<span class="msg-file">${body}</span>`;
  },

  hasDelia() { return typeof Delia !== "undefined"; },

  // One Delia at the bottom of the chat (#delia-dock). Her state follows the phase:
  // idle · listen (student types) · think (agent works) · explain (answer streams) · unsure · found (map gap) · done.
  deliaBase: "idle", // the state she returns to after typing or a short reaction
  DELIA_SAYS: {
    tutor: { idle: "Ask me anything about the lecture.", listen: "Reading along…", think: "Searching your course material…",
      explain: "Writing the answer…", unsure: "Your course material does not cover this.", found: "That points to a gap on your knowledge map.",
      done: "Glad it helped!" },
    study_pal: { idle: "Pick a topic and explain it to me.", listen: "Listening to your explanation…", think: "Thinking about what you said…",
      explain: "Let's fix that part together.", unsure: "Hmm, I'm not sure about that.", found: "Found a spot worth revisiting.",
      done: "Round finished. Nicely explained!" },
  },

  // Sets the one Delia. `el` is unused: callers (also palvoice.js) still pass the message element.
  avatar(_el, state) { this.delia(state); },

  delia(state, { says, base = true, hold = 0 } = {}) {
    const dock = document.getElementById("delia-dock");
    if (!dock || !this.hasDelia()) return;
    clearTimeout(this.deliaTimer);
    if (base) this.deliaBase = state;
    if (hold) this.deliaTimer = setTimeout(() => this.delia(this.deliaBase), hold);
    const text = says || (this.DELIA_SAYS[this.mode] || this.DELIA_SAYS.tutor)[state] || "";
    const talking = !document.getElementById("delia-bubble")?.classList.contains("hidden"); // her bubble speaks
    document.getElementById("delia-says").textContent = talking ? "" : text;
    if (dock.dataset.delia === state) return; // same state: keep the running animation
    dock.dataset.delia = state;
    Delia.mount(document.getElementById("delia-main"), state, { label: `Delia, ${state}` });
  },

  // While the student types she reads along, then returns to the current phase.
  listening(on) {
    const busy = ["think", "explain"].includes(this.deliaBase);
    if (busy) return;
    this.delia(on ? "listen" : this.deliaBase, { base: false });
  },

  async forward(question, button) {
    try {
      await api(`/courses/${this.courseId}/questions`, { method: "POST", body: { text: question, context: "general" } });
      button.outerHTML = `<span class="badge success">Sent privately to the teaching team – see Problem board</span>`;
    } catch (e) { toast(e.message, "error"); }
  },
};
