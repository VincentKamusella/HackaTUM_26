// Tutor chat: several chats per course (list on the left, like ChatGPT), source-grounded answers,
// "go deeper / simpler / example" follow-ups, Delia as the avatar.
const Tutor = {
  courseId: null,
  session: null,
  chats: [],
  suggestions: [],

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
    chat.innerHTML = history.length ? "" : `
      <div class="welcome">
        ${this.hasDelia() ? `<div class="delia-hero" data-delia="idle">${Delia.svg("idle", { drawn: true, label: "Delia, your tutor" })}</div>` : ""}
        <h3>Ask Delia anything about the lecture</h3>
        <p class="muted">Answers come only from your course material, with the slide they are on. A second agent checks every answer.
          Click a source to see the slide.</p>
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
        v ? (v.supported ? `<span class="badge success" title="A second agent checked the answer against the sources">✓ Verified</span>`
                         : `<span class="badge warn" title="${esc((v.unsupported_claims || []).join("; "))}">Partly unverified</span>`) : "",
        meta.engine === "offline" ? `<span class="badge" title="No API key: answer assembled directly from the slides">Offline</span>` : "",
        meta.attachments_read === false ? `<span class="badge warn" title="Photos can only be read with Claude; PDFs through their text">Attachment not read</span>` : "",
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
      el.innerHTML = `${md(m.content)}<div class="meta">${sourceChips(m.sources)}${badges}</div>${this.mapNoteHtml(meta.map_note, meta.map_note_pending)}${actions}${forward}${m.id ? this.toolsHtml("assistant", meta.feedback) : ""}`;
      if (m.id && meta.map_note_pending) this.awaitMapNote(m.id);
      el.dataset.text = m.content;
      el.dataset.question = question;
      // Delia's face follows the answer: unsure when the material does not cover it, explaining on follow-ups
      this.avatar(el, !covered ? "unsure" : ["deeper", "example", "simple"].includes(meta.style) ? "explain" : "idle");
    }
    chat.appendChild(el);
    chat.scrollTop = chat.scrollHeight;
    // only the newest answer can be regenerated
    chat.querySelectorAll("[data-regen]").forEach((b, i, all) => { b.hidden = i < all.length - 1; });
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
      body = `<div class="mn-text muted">Okay – I took “${fmt(note.title)}” off your knowledge map again.</div>`;
      actions = "";
    } else if (note.status === "confirmed") {
      body = `<div class="mn-text">${fmt(note.statement)}</div><div class="mn-where">On your map: ${path}</div>
        <div class="small muted">It stays open until you close it with one check question.</div>`;
      actions = show;
    } else {
      body = `<div class="mn-text">${fmt(note.statement)}</div>
        <div class="mn-where">${note.known ? "This is still open on your knowledge map:" : note.created ? "This was not on the knowledge map yet. I added it for you under" : "I put it on your knowledge map under"} ${path}</div>`;
      actions = `<span class="small muted">Is that right?</span>
        <button type="button" class="btn small" data-note="right">Yes, that's it</button>
        <button type="button" class="btn secondary small" data-note="wrong">No, not really</button>${show}`;
    }
    return `<div class="map-note ${note.status}" data-map-note data-node="${note.node_id}">
      <div class="mn-head"><svg class="icon" viewBox="0 0 24 24"><circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="6" r="2.5"/><circle cx="19" cy="18" r="2.5"/><path d="M7.4 11 16.6 7M7.4 13l9.2 4"/></svg>Knowledge map${note.proposed && note.status !== "rejected" ? `<span class="badge">new node</span>` : ""}</div>
      ${body}${actions ? `<div class="mn-actions">${actions}</div>` : ""}</div>`;
  },

  // the analysis runs after the answer; the note arrives over the WebSocket (or by asking once more)
  onMapNote({ message_id, note }) {
    const msg = document.querySelector(`#chat .msg[data-id="${message_id}"]`);
    if (!msg) return;
    clearTimeout(this.noteTimers?.[message_id]);
    const html = this.mapNoteHtml(note, false);
    const old = msg.querySelector("[data-map-note]");
    if (old) old.outerHTML = html;
    else if (html) (msg.querySelector(".meta") || msg).insertAdjacentHTML("afterend", html);
    if (note) document.getElementById("chat").scrollTop += 80;
  },

  awaitMapNote(id, tries = 0) {
    this.noteTimers = this.noteTimers || {};
    clearTimeout(this.noteTimers[id]);
    this.noteTimers[id] = setTimeout(async () => {
      try {
        const m = await api(`/courses/${this.courseId}/tutor/messages/${id}`);
        if (m.meta.map_note || !m.meta.map_note_pending || tries >= 4) { this.onMapNote({ message_id: id, note: m.meta.map_note || null }); return; }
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
      toast(note.status === "confirmed" ? "Noted on your knowledge map" : "Removed from your knowledge map");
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
    if (ev.target.closest(".mtool")) { this.messageTool(ev); return; }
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
    pending.innerHTML = `<span class="typing"><i></i><i></i><i></i></span> <span class="muted small">${
      style === "deeper" ? "The research agent is preparing a deeper explanation…" : "Delia is searching the course material…"}</span>`;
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
        reply = await api(`/courses/${this.courseId}/tutor/ask`, {
          method: "POST", body: { question, session: this.session, style },
        });
      }
      pending.remove();
      if (reply.meta?.question_id && !asked.dataset.id) {
        asked.dataset.id = reply.meta.question_id;
        asked.insertAdjacentHTML("beforeend", this.toolsHtml("user"));
      }
      this.render(reply, question);
      // a new chat gets its title from the first question; the list moves it to the top
      const folder = this.pendingFolder;
      this.pendingFolder = null;
      (folder ? ChatList.patch(this.session, { folder_id: folder }) : ChatList.load())
        .then(() => this.refreshTitle()).catch(() => {});
      return reply;
    } catch (e) {
      pending.remove();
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
    return f.url || `/api/courses/${this.courseId}/tutor/files/${f.id}?token=${encodeURIComponent(getToken() || "")}`;
  },

  fileHtml(f, link = true) {
    const url = this.fileUrl(f);
    const body = f.type.startsWith("image/")
      ? `<img src="${esc(url)}" alt="${esc(f.name)}" loading="lazy">`
      : `<span class="pdf-chip"><svg class="icon" viewBox="0 0 24 24"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/></svg>${esc(f.name)}</span>`;
    return link ? `<a class="msg-file" href="${esc(url)}" target="_blank" rel="noopener" title="${esc(f.name)}">${body}</a>` : `<span class="msg-file">${body}</span>`;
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
