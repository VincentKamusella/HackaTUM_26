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
    input.addEventListener("focus", () => { if (this.mode === "tutor" && !this.busy && !this.openCheck) this.setAgent("idle"); });
    document.getElementById("chat").addEventListener("click", (ev) => this.onClick(ev));
    this.setupFiles();
    this.setupModes();
    this.setupContext();
    this.setAgent("idle");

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
    this.ctxEl = null;
    this.renderContext();
    let lastQuestion = "";
    history.forEach((m) => {
      if (m.role === "user") lastQuestion = m.content;
      this.render(m, lastQuestion);
    });
    // only a check on the chat's latest answer is still open; older unanswered ones were passed by
    const lastAnswer = [...history].reverse().find((m) => m.role === "assistant");
    const open = lastAnswer?.meta?.gap_check?.status === "asked" ? lastAnswer.id : null;
    chat.querySelectorAll(".delia-check.open").forEach((b) => {
      if (Number(b.dataset.checkFor) === open) return;
      b.classList.replace("open", "done");
      b.querySelector(".dc-foot")?.remove();
      b.querySelector(".dc-label").textContent = "Quick check · skipped";
    });
    this.setCheckOpen(open);
    // the chat continues in the mode of its last turn while a Study Pal round is still running
    const last = history[history.length - 1];
    this.palActive = Boolean(last && last.mode === "study_pal" && last.meta.state !== "ended");
    if (this.palActive) { this.palTopic = last.meta.topic || this.palTopic; this.setMode("study_pal"); }
    else if (history.length) this.setMode("tutor");
    else this.setMode(this.mode);
  },

  welcomeHtml() {
    const pal = this.mode === "study_pal";
    const info = this.modeInfo(this.mode);
    return `<div class="welcome">
        ${this.hasDelia() ? `<div class="delia-hero" data-delia="${pal ? "listen" : "idle"}">${Delia.svg(pal ? "listen" : "idle", { drawn: true, label: "Delia" })}</div>` : ""}
        <h3>${pal ? "Explain it to Study Pal" : "Ask Delia anything about the lecture"}</h3>
        <p class="muted">${pal ? esc(info?.description || "")
          : "Answers come only from your course material, with the slide they are on. A second agent checks every answer. Click a source to see the slide."}</p>
      </div>`;
  },

  // --- modes: one chatbot, selectable modes -------------------------------------------------------
  async setupModes() {
    const box = document.getElementById("chat-mode");
    try { this.modes = await api(`/courses/${this.courseId}/tutor/modes`); } catch { this.modes = [{ name: "tutor", label: "Tutor" }]; }
    box.innerHTML = this.modes.map((m) => `<button type="button" data-value="${m.name}" title="${esc(m.description || "")}"
      class="${m.name === this.mode ? "active" : ""}">${esc(m.label)}</button>`).join("");
    box.classList.toggle("hidden", this.modes.length < 2);
    segmented(box, (mode) => this.setMode(mode));
    document.getElementById("mode-setup").addEventListener("submit", (ev) => { ev.preventDefault(); this.startPal(); });
    document.getElementById("chat-end").addEventListener("click", () => this.endPal());
    api(`/courses/${this.courseId}/exercises/topics`).then((topics) => {
      document.getElementById("topic-list").innerHTML = topics.map((t) => `<option value="${esc(t.name)}">`).join("");
    }).catch(() => {});
    this.setMode(this.mode);
  },

  modeInfo(name) { return this.modes.find((m) => m.name === name); },

  setMode(mode, { topic } = {}) {
    if (!this.modeInfo(mode) && this.modes.length) mode = "tutor";
    this.mode = mode;
    if (topic) this.palTopic = topic;
    const pal = mode === "study_pal";
    document.querySelectorAll("#chat-mode button").forEach((b) => b.classList.toggle("active", b.dataset.value === mode));
    const info = this.modeInfo(mode);
    document.getElementById("chat-input").placeholder = info?.placeholder || "Ask Delia anything about the lecture…";
    document.getElementById("chat-attach").classList.toggle("hidden", pal);
    if (pal && this.files.length) this.clearFiles();
    document.getElementById("chat-end").classList.toggle("hidden", !(pal && this.palActive));
    document.getElementById("chat-form").classList.toggle("hidden", pal && !this.palActive);
    const welcome = document.querySelector("#chat .welcome");
    if (welcome) welcome.outerHTML = this.welcomeHtml();
    this.renderSetup();
    if (!this.busy) this.setAgent(pal ? "listen" : "idle", pal ? (this.palActive ? "Study Pal is listening: keep explaining." : "Pick a topic, then explain it in your own words.") : undefined);
  },

  renderSetup() {
    const form = document.getElementById("mode-setup");
    const show = this.mode === "study_pal" && !this.palActive;
    form.classList.toggle("hidden", !show);
    if (!show) return;
    const depths = this.modeInfo("study_pal")?.options?.depths || [];
    form.innerHTML = `
      <div class="mode-setup-row">
        <label class="mode-setup-topic"><span>Topic</span>
          <input name="topic" list="topic-list" required minlength="2" autocomplete="off" placeholder="e.g. Bellman-Ford" value="${esc(this.palTopic)}"></label>
        <div class="mode-setup-depth"><span>How well do you know it?</span>
          <div class="segmented" id="pal-depth" role="group" aria-label="How well do you know it?">
            ${depths.map((d) => `<button type="button" data-value="${d.name}" class="${d.name === this.palDepth ? "active" : ""}">${esc(d.label)}</button>`).join("")}
          </div></div>
        <button class="btn" type="submit">Start explaining</button>
      </div>
      ${Slides.doc ? `<label class="mode-setup-slide"><input type="checkbox" name="slide"> Start from the slide I have open</label>` : ""}
      <p class="small muted">You explain; Study Pal asks one question at a time. It won't lecture.</p>`;
    segmented(form.querySelector("#pal-depth"), (d) => { this.palDepth = d; });
    form.querySelector("input[name=topic]").focus();
  },

  async startPal() {
    const form = document.getElementById("mode-setup");
    const topic = form.querySelector("input[name=topic]").value.trim();
    if (topic.length < 2) return;
    this.palTopic = topic;
    const lang = (navigator.language || "en").slice(0, 2).toLowerCase();
    const body = { session: this.session, topic, depth: this.palDepth, language: /^[a-z]{2}$/.test(lang) ? lang : "en" };
    if (form.querySelector("input[name=slide]")?.checked && Slides.doc) Object.assign(body, { document_id: Slides.doc.id, page: Slides.page });
    try {
      const msg = await api(`/courses/${this.courseId}/tutor/study-pal/start`, { method: "POST", body });
      this.render(msg);
      this.palActive = msg.meta.state !== "ended";
      this.setMode("study_pal");
      if (this.palActive) document.getElementById("chat-input").focus();
      ChatList.load().then(() => this.refreshTitle()).catch(() => {});
    } catch (e) { toast(e.message, "error"); }
  },

  async endPal() {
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
    if (!this.palActive) { this.renderSetup(); toast("Pick a topic and start Study Pal first"); return null; }
    if (typed) { input.value = ""; input.style.height = "auto"; }
    const asked = this.render({ role: "user", mode: "study_pal", content: explanation });
    const pending = this.render({ role: "assistant", content: "", sources: [], meta: {} });
    pending.innerHTML = `<span class="typing"><i></i><i></i><i></i></span> <span class="muted small">Study Pal is thinking about your explanation…</span>`;
    this.avatar(pending, "think");
    this.setAgent("think", "Thinking about your explanation…");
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
      this.setAgent("listen", "Study Pal is listening: keep explaining.");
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
      ${!s && meta.source_hint ? `<div class="meta">${chip(meta.source_hint, "Open ")}</div>` : ""}${summary}
      ${m.id ? `<div class="msg-tools"><button type="button" class="mtool" data-copy title="Copy" aria-label="Copy"><svg class="icon" viewBox="0 0 24 24"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg></button></div>` : ""}`;
    el.querySelector(".msg-text").textContent = m.content;
    el.dataset.text = m.content;
    this.avatar(el, s ? "done" : meta.state === "repair" ? "explain" : "listen");
    chat.appendChild(el);
    chat.scrollTop = chat.scrollHeight;
    return el;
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
        meta.research_used ? `<span class="badge primary" title="Deeper explanation prepared by the research agent – only from the lecture">Research note</span>` : "",
        meta.focus ? `<span class="badge warn" title="${esc(meta.focus)}">Your focus topic</span>` : "",
        this.verifyBadge(meta),
        meta.covered === false && meta.engine === "llm" ? `<span class="status caution" title="The uploaded course material does not cover this. Delia explained it from general knowledge: it may not be exam-relevant, and the lecture may use other notation.">${icon("help")}Not from your course material</span>` : "",
        meta.engine === "offline" ? `<span class="badge" title="No API key: answer assembled directly from the slides">Offline</span>` : "",
        meta.attachments_read === false ? `<span class="badge warn" title="Photos can only be read with Claude; PDFs through their text">Attachment not read</span>` : "",
      ].join("");
      const covered = meta.covered !== false;
      const answered = covered || meta.engine === "llm"; // with a model every question gets a real answer
      const actions = answered && question && !meta.homework_mode ? `
        <div class="actions">
          ${meta.style !== "deeper" ? `<button class="btn secondary" data-again="deeper" title="Detailed explanation from the research agent">Go deeper</button>` : ""}
          ${meta.style !== "simple" ? `<button class="btn secondary" data-again="simple">Simpler</button>` : ""}
          ${meta.style !== "example" ? `<button class="btn secondary" data-again="example">Show an example</button>` : ""}
          ${meta.topic && this.modeInfo("study_pal") ? `<button class="btn secondary" data-handoff="${esc(meta.topic)}" title="Test your understanding: explain it to Study Pal">Explain it back</button>` : ""}
          ${typeof Voice !== "undefined" && Voice.canSpeak ? `<button class="btn ghost" data-speak title="Read aloud" aria-label="Read aloud">Read aloud</button>` : ""}
        </div>` : "";
      const forward = !covered && question
        ? `<div class="actions"><button class="btn secondary" data-forward="${esc(question)}">${icon("lock")}Ask the teaching team privately</button></div>` : "";
      el.innerHTML = `${md(m.content)}<div class="meta">${sourceChips(m.sources)}${badges}</div>${this.mapNoteHtml(meta.map_note, meta.map_note_pending)}${actions}${forward}${m.id ? this.toolsHtml("assistant", meta.feedback) : ""}`;
      if (m.id && meta.map_note_pending) this.awaitMapNote(m.id);
      if (m.id && meta.verification_pending) this.awaitVerification(m.id);
      el.dataset.text = m.content;
      el.dataset.question = question;
      el._m = m;
      // Delia's face follows the answer: unsure when the material does not cover it, explaining on follow-ups
      this.avatar(el, !answered ? "unsure" : ["deeper", "example", "simple"].includes(meta.style) ? "explain" : "idle");
    }
    chat.appendChild(el);
    if (m.role === "assistant" && m.id && m.meta?.gap_check) this.showCheck(el, m.id, m.meta.gap_check);
    if (m.role === "assistant" && m.id) this.selectContext(el, { quiet: true });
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
        this.setAgent("explain", "Writing the answer from your slides…");
      }
      body.innerHTML = md(el._partial);
      const chat = document.getElementById("chat");
      if (chat.scrollHeight - chat.scrollTop - chat.clientHeight < 220) chat.scrollTop = chat.scrollHeight;
    });
  },

  // --- the answer check runs after the answer is shown --------------------------------------------------------
  verifyBadge(meta) {
    if (meta.verification_pending) {
      return `<span class="status neutral checking" data-verify title="A second agent is checking the cited statements against the slides">${icon("refresh")}Checking against the slides…</span>`;
    }
    const v = meta.verification;
    if (!v) return "";
    const corrected = meta.corrected_after_check ? " · corrected" : "";
    return v.supported
      ? `<span class="status resolved" data-verify title="A second agent checked the answer against the sources">${icon("check")}Checked against the slides</span>`
      : `<span class="status caution" data-verify title="${esc((v.unsupported_claims || []).join("; "))}">${icon("help")}Partly unverified${corrected}</span>`;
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
      this.selectContext(fresh, { quiet: true });
      return;
    }
    const badge = el.querySelector("[data-verify]");
    const html = this.verifyBadge(message.meta);
    if (badge) badge.outerHTML = html || "";
    el._m = { ...(el._m || {}), ...message };
    if (this.ctxEl === el) this.renderContext();
    if (el === this.lastAnswer() && !this.openCheck && !this.busy) this.agentAfter(message);
  },

  // --- Delia's check question: a suspected gap is tested before anything is filed -------------------------------
  // The bubble appears under the answer; the student just answers in the chat. A wrong answer files the gap.
  checkHtml(id, check) {
    const open = check.status === "asked";
    const done = { passed: "answered", partial: "answered", failed: "answered", skipped: "skipped" }[check.status] || "";
    const fmt = (t) => (typeof cmFmt === "function" ? cmFmt(t) : esc(t));
    return `<div class="delia-check ${open ? "open" : "done"}" data-check-for="${id}" role="note" aria-label="Delia's check question">
      <div class="dc-av">${this.hasDelia() ? Delia.svg(open ? "listen" : "idle", { still: !open, label: "Delia" }) : ""}</div>
      <div class="dc-bubble"><div class="dc-label">${open ? "Want to check one part of this idea?" : `Quick check${done ? ` · ${done}` : ""}`}</div>
        <div class="dc-q">${fmt(check.question)}</div>
        ${open ? `<div class="dc-foot small muted">Just answer in the chat. <button type="button" class="linklike" data-check-skip="${id}">Skip</button></div>` : ""}
      </div></div>`;
  },

  showCheck(msgEl, id, check) {
    document.querySelector(`#chat [data-check-for="${id}"]`)?.remove();
    msgEl.insertAdjacentHTML("afterend", this.checkHtml(id, check));
    this.setCheckOpen(check.status === "asked" ? id : null);
    if (check.status === "asked" && msgEl === this.lastAnswer()) this.setAgent("found", "One quick question about a part of this idea.");
    if (this.ctxEl === msgEl) this.renderContext();
    const chat = document.getElementById("chat");
    if (chat.scrollHeight - chat.scrollTop - chat.clientHeight < 260) chat.scrollTop = chat.scrollHeight;
  },

  setCheckOpen(id) {
    this.openCheck = id;
    if (this.ctxEl) this.renderContext();
    const input = document.getElementById("chat-input");
    if (this.mode !== "tutor") return;
    input.placeholder = id ? "Answer Delia's question (or ask something else)…" : (this.modeInfo("tutor")?.placeholder || "Ask Delia anything about the lecture…");
  },

  closeCheck(status) {
    if (!this.openCheck) return;
    const bubble = document.querySelector(`#chat [data-check-for="${this.openCheck}"]`);
    if (bubble) {
      bubble.classList.replace("open", "done");
      bubble.querySelector(".dc-foot")?.remove();
      bubble.querySelector(".dc-label").textContent = `Quick check · ${status}`;
    }
    this.setCheckOpen(null);
  },

  async skipCheck(id) {
    try {
      await api(`/courses/${this.courseId}/tutor/messages/${id}/gap-check`, { method: "POST", body: { action: "skip" } });
      this.closeCheck("skipped");
      this.setAgent("idle", "Okay, skipped. Nothing is noted.");
    } catch (e) { toast(e.message, "error"); }
  },

  renderCheckFeedback(m) {
    const chat = document.getElementById("chat");
    const meta = m.meta || {};
    const fb = meta.check_feedback;
    if (this.openCheck) this.closeCheck("answered");
    const el = document.createElement("div");
    el.className = `msg assistant delia-feedback ${fb.verdict}`;
    if (m.id) el.dataset.id = m.id;
    const mark = { correct: "✓", partly: "◐", wrong: "✗" }[fb.verdict] || "";
    const actions = fb.verdict === "wrong" && meta.topic && this.modeInfo("study_pal")
      ? `<div class="actions"><button class="btn secondary" data-handoff="${esc(meta.topic)}" title="Work through it by explaining it to Study Pal">Explain it back</button></div>` : "";
    const pill = { correct: statusPill("understood", "That holds"), partly: statusPill("practising", "Almost"), wrong: statusPill("gap", "Worth another look") }[fb.verdict] || "";
    el.innerHTML = `<div class="dc-label">Quick check <span class="sr-only">${mark}</span></div><div class="dc-verdict">${pill}</div>${md(m.content)}${this.mapNoteHtml(meta.map_note, false)}${actions}`;
    el.dataset.text = m.content;
    this.avatar(el, fb.verdict === "correct" ? "done" : fb.verdict === "wrong" ? "explain" : "explain");
    this.setAgent(fb.verdict === "correct" ? "done" : "explain",
      fb.verdict === "correct" ? "Gap closed: that part holds." : fb.verdict === "partly" ? "Almost there: one more look at the missing step." : "Here is the idea again, on your example.");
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
      body = `<div class="mn-text">${fmt(note.statement)}</div><div class="mn-where">On your map: ${path}</div>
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
    if (msg._m) msg._m = { ...msg._m, meta: { ...msg._m.meta, map_note: note, map_note_pending: false, gap_check: check || msg._m.meta.gap_check } };
    if (this.ctxEl === msg) this.renderContext();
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
    const answer = ev.target.closest(".msg.assistant[data-id]");
    if (answer && !ev.target.closest("button, a, input, textarea")) { this.selectContext(answer, { open: true }); return; }
    const skip = ev.target.closest("[data-check-skip]");
    if (skip) { this.skipCheck(Number(skip.dataset.checkSkip)); return; }
    if (ev.target.closest(".mtool")) { this.messageTool(ev); return; }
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
    if (typed) { input.value = ""; input.style.height = "auto"; this.clearFiles(); }
    const labels = { deeper: "✦ Go deeper: ", simple: "Simpler please: ", example: "With an example: " };
    const shown = question || "Please look at the attached file and explain it using the lecture.";
    const asked = this.render({
      role: "user", content: (labels[style] || "") + shown,
      localFiles: files.map((f) => ({ name: f.name, type: f.type, url: f.url })),
    });
    const pending = this.render({ role: "assistant", content: "", sources: [], meta: {} });
    const doing = style === "deeper" ? "The research agent is preparing a deeper explanation…"
      : this.openCheck ? "Reading your answer to the check question…" : "Searching your course material…";
    pending.innerHTML = `<span class="typing"><i></i><i></i><i></i></span> <span class="muted small">${doing}</span>`;
    this.avatar(pending, "think");
    this.busy = true;
    this.setAgent("think", doing);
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
      this.busy = false;
      this.render(reply, question);
      if (!reply.meta?.check_feedback && !this.openCheck) this.agentAfter(reply);
      // a new chat gets its title from the first question; the list moves it to the top
      const folder = this.pendingFolder;
      this.pendingFolder = null;
      (folder ? ChatList.patch(this.session, { folder_id: folder }) : ChatList.load())
        .then(() => this.refreshTitle()).catch(() => {});
      return reply;
    } catch (e) {
      pending.remove();
      this.busy = false;
      this.setAgent("unsure", "That did not work. Try again.");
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

  // --- agent state: Delia plus one plain line of what is really happening (composer bar) -------------------------
  AGENT_TEXT: {
    idle: "Ready when you are.",
    listen: "Reading along…",
    think: "Searching your course material…",
    explain: "Explaining…",
    found: "Found a possible issue: one quick question.",
    done: "Gap closed.",
    unsure: "Not sure: check the sources or ask the teaching team.",
  },

  setAgent(state, text) {
    const el = document.getElementById("agent-line");
    if (!el) return;
    const line = text || this.AGENT_TEXT[state] || "";
    if (el.dataset.state === state && el.dataset.text === line) return;
    el.dataset.state = state;
    el.dataset.text = line;
    el.innerHTML = agentState(state, line, { still: state === "idle" });
  },

  // after an answer: what the agents did with it
  agentAfter(m) {
    const meta = m.meta || {};
    if (meta.covered === false) return this.setAgent("unsure", meta.engine === "llm" ? "Not in your course material: answered from general knowledge." : "Not in your course material.");
    if (meta.verification_pending) return this.setAgent("think", "A second agent is checking the answer against the slides…");
    if (meta.verification && !meta.verification.supported) return this.setAgent("unsure", "Part of this could not be checked against the slides.");
    if (meta.verification) return this.setAgent("idle", "Checked against your slides.");
    this.setAgent("idle");
  },

  lastAnswer() {
    const all = document.querySelectorAll("#chat .msg.assistant[data-id]");
    return all[all.length - 1] || null;
  },

  // --- supporting panel: sources, answer check, related concept, possible gap ------------------------------------
  setupContext() {
    const app = document.getElementById("tutor-app");
    const pref = this.pref("tutor.ctx");
    this.ctxWanted = pref === null ? window.matchMedia("(min-width: 1360px)").matches : pref === "1";
    document.getElementById("ctx-toggle").addEventListener("click", () => this.toggleContext());
    document.getElementById("tctx-close").addEventListener("click", () => this.toggleContext(false));
    document.getElementById("tctx").addEventListener("click", (ev) => this.onContextClick(ev));
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && app.classList.contains("ctx-open") && !Slides.isOpen() && window.matchMedia("(max-width: 1279px)").matches) this.toggleContext(false);
    });
    this.applyContext();
  },

  toggleContext(on) {
    this.ctxWanted = on === undefined ? !this.ctxWanted : on;
    this.pref("tutor.ctx", this.ctxWanted ? "1" : "0");
    this.applyContext();
    if (this.ctxWanted) document.getElementById("tctx-close").focus();
    else document.getElementById("ctx-toggle").focus();
  },

  applyContext() {
    const open = Boolean(this.ctxWanted);
    document.getElementById("tutor-app").classList.toggle("ctx-open", open);
    const t = document.getElementById("ctx-toggle");
    t.setAttribute("aria-expanded", String(open));
    t.classList.toggle("on", open);
  },

  selectContext(el, { quiet = false, open = false } = {}) {
    document.querySelectorAll("#chat .msg.ctx-selected").forEach((x) => x.classList.remove("ctx-selected"));
    this.ctxEl = el;
    el.classList.add("ctx-selected");
    this.renderContext();
    if (open && !this.ctxWanted) this.toggleContext(true);
    if (!quiet) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  },

  renderContext() {
    const body = document.getElementById("tctx-body");
    const forEl = document.getElementById("tctx-for");
    const dot = document.getElementById("ctx-toggle");
    const el = this.ctxEl && this.ctxEl.isConnected ? this.ctxEl : null;
    const m = el?._m;
    if (!m) {
      forEl.textContent = "";
      dot.dataset.count = "";
      body.innerHTML = emptyState("Sources appear here", "Ask a question: the slides behind Delia's answer, the answer check and your map context show up here.");
      return;
    }
    const meta = m.meta || {};
    const latest = el === this.lastAnswer();
    forEl.textContent = latest ? "Latest answer" : "Selected answer";
    const token = encodeURIComponent(getToken() || "");
    const sources = m.sources || [];
    dot.dataset.count = sources.length || "";
    const first = sources[0];
    const thumb = first ? `<button type="button" class="tctx-thumb" data-doc="${first.document_id}" data-page="${first.page}" title="Open ${esc(first.label)}">
        <img loading="lazy" alt="${esc(first.heading || first.label)}" src="${API_BASE}/documents/${first.document_id}/pages/${first.page}.png?token=${token}" onerror="this.parentElement.remove()"></button>` : "";
    const srcHtml = sources.length
      ? thumb + sources.map((s) => evidenceRow({ label: s.heading || s.label, loc: s.label, excerpt: (s.snippet || "").slice(0, 220), doc: s.document_id, page: s.page })).join("")
      : meta.covered === false
        ? `<p class="small">${statusPill("uncertain", "Not in your course material")}</p><p class="small muted">Delia answered from general knowledge. It may not be exam-relevant, and your lecture may use other notation.</p>
           ${el.dataset.question ? `<button type="button" class="btn secondary small" data-ctx-forward>${icon("lock")}Ask the teaching team privately</button>` : ""}`
        : `<p class="small muted">No slide was cited for this answer.</p>`;
    const v = meta.verification;
    const check = meta.verification_pending ? agentState("think", "A second agent is checking the answer against the slides…")
      : v ? (v.supported ? `${statusPill("understood", "Checked against the slides")}<p class="small muted">Every cited statement was found on the slides.</p>`
        : `${statusPill("uncertain", "Partly unverified")}<ul class="small">${(v.unsupported_claims || []).slice(0, 3).map((c) => `<li>${esc(c)}</li>`).join("")}</ul><p class="small muted">Open the source and check these points yourself.</p>`)
      : `<p class="small muted">${meta.engine === "offline" ? "Assembled directly from the slides (offline mode)." : "No check for this answer."}</p>`;
    const fmt = (t) => (typeof cmFmt === "function" ? cmFmt(t) : esc(t));
    const note = meta.map_note;
    const concept = note && note.status !== "rejected"
      ? `<div class="tctx-path">${note.path.map((p) => `<span>${fmt(p.title)}</span>`).join(`<span class="sep">›</span>`)}</div>
         ${note.node_id ? `<button type="button" class="btn secondary small" data-ctx-map="${note.node_id}">${icon("map")}Open on my map</button>` : ""}`
      : meta.map_note_pending ? agentState("think", "Looking for this on your knowledge map…")
      : meta.topic ? `<p class="small"><strong>${fmt(meta.topic)}</strong></p><button type="button" class="btn ghost small" data-ctx-map="">${icon("map")}Open the knowledge map</button>`
      : `<p class="small muted">No map concept linked to this answer.</p>`;
    const gc = meta.gap_check;
    const gapOpen = gc && gc.status === "asked" && this.openCheck === m.id;
    const gap = gapOpen
      ? `<p class="small">Want to check one part of this idea?</p><div class="tctx-q">${fmt(gc.question)}</div>
         <div class="row"><button type="button" class="btn small" data-ctx-answer>Answer in the chat</button><button type="button" class="btn ghost small" data-ctx-skip="${m.id}">Skip</button></div>
         <p class="tiny muted">Nothing is noted anywhere unless a second signal confirms it.</p>`
      : note && note.status === "confirmed" ? `${statusPill("gap")}<p class="small">${fmt(note.statement)}</p><p class="tiny muted">It stays open until you close it with one check question.</p>`
      : gc && ["passed"].includes(gc.status) ? statusPill("understood", "Checked: that part holds")
      : `<p class="small muted">Nothing to check here.</p>`;
    body.innerHTML = `
      <section class="tctx-sec"><h3 class="eyebrow">Lecture sources</h3>${srcHtml}</section>
      <section class="tctx-sec"><h3 class="eyebrow">Answer check</h3>${check}</section>
      <section class="tctx-sec"><h3 class="eyebrow">Related concept</h3>${concept}</section>
      <section class="tctx-sec"><h3 class="eyebrow">Possible gap</h3>${gap}</section>`;
  },

  onContextClick(ev) {
    const src = ev.target.closest("[data-doc]");
    if (src) { Slides.open(Number(src.dataset.doc), Number(src.dataset.page)); return; }
    const map = ev.target.closest("[data-ctx-map]");
    if (map) { Router.show("map", map.dataset.ctxMap ? { focus: Number(map.dataset.ctxMap) } : {}); return; }
    if (ev.target.closest("[data-ctx-answer]")) { document.getElementById("chat-input").focus(); return; }
    const skip = ev.target.closest("[data-ctx-skip]");
    if (skip) { this.skipCheck(Number(skip.dataset.ctxSkip)); return; }
    const fwd = ev.target.closest("[data-ctx-forward]");
    if (fwd && this.ctxEl) this.forward(this.ctxEl.dataset.question, fwd);
  },

  hasDelia() { return typeof Delia !== "undefined"; },

  // Avatar beside an assistant bubble; only the newest one animates.
  avatar(el, state) {
    if (!this.hasDelia()) return;
    document.querySelectorAll("#chat .delia-av svg.d").forEach((s) => s.classList.add("still"));
    el.classList.add("with-delia");
    el.querySelector(":scope > .delia-av")?.remove();
    const av = document.createElement("div");
    av.className = "delia-av";
    av.dataset.delia = state;
    av.innerHTML = Delia.svg(state, { label: `Delia, ${state}` });
    el.prepend(av);
  },

  // While the student types, the newest Delia (or the welcome one) reads along.
  listening(on) {
    if (!this.hasDelia()) return;
    const avs = document.querySelectorAll("#chat .delia-av, #chat .delia-hero");
    const target = avs[avs.length - 1];
    if (!target) return;
    if (!this.busy && this.mode === "tutor" && !this.openCheck) this.setAgent(on ? "listen" : "idle");
    const want = on ? "listen" : target.dataset.delia || "idle";
    const svg = target.querySelector("svg.d");
    if (!svg || svg.classList.contains(`s-${want}`)) return;
    target.innerHTML = Delia.svg(want, { label: `Delia, ${want}` });
  },

  async forward(question, button) {
    try {
      await api(`/courses/${this.courseId}/questions`, { method: "POST", body: { text: question, context: "general" } });
      button.outerHTML = `<span class="badge success">Sent privately to the teaching team – see Problem board</span>`;
    } catch (e) { toast(e.message, "error"); }
  },
};
