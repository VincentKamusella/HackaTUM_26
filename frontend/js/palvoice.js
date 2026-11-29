// Spoken Study Pal: the browser talks to the OpenAI realtime model over WebRTC. The backend mints the short-lived
// secret (routes/pal_voice.py) and runs the silent check per spoken turn: the model calls its tool
// `check_explanation`, we relay it to /voice/turn, and the model phrases the move it gets back.
// Everything said lands in the normal chat (Tutor.render), so the round can go on by typing at any time.
// Both sides appear live, word by word: the student's words from the transcription deltas while they speak,
// Study Pal's from its audio transcript while it answers.
const PalVoice = {
  enabled: false, // the backend has an OpenAI key
  active: false,
  session: null, // chat the voice session belongs to
  pc: null,
  dc: null,
  stream: null,
  audio: null,
  saying: null, // { messageId, el, state }: the reply the model is speaking for the last checked turn
  closing: false,
  heard: new Map(), // item_id -> the student's live bubble, filled by the transcription deltas
  lastHeard: null, // the latest live bubble of the student, not yet handed to a check
  cur: null, // { el, text }: what Study Pal is saying right now outside a checked turn (a reply without the tool)
  filler: null, // { el, text }: what it said before calling the check ("Hm, okay"); the checked reply continues there
  opening: false, // its first response repeats the opener, which is already in the chat

  get supported() { return Boolean(window.RTCPeerConnection && navigator.mediaDevices?.getUserMedia); },
  base() { return `/courses/${Tutor.courseId}/tutor/study-pal/voice`; },

  async init() {
    try { this.enabled = (await api(this.base())).enabled && this.supported; } catch { this.enabled = false; }
    document.getElementById("chat-talk").addEventListener("click", () => (this.active ? this.stop() : this.start()));
    this.sync();
    if (this.enabled) Tutor.renderSetup(); // the setup strip gets its "Start talking" button
  },

  // Called whenever the chat or its mode changes: the Talk button only exists while a Study Pal round runs.
  sync() {
    const usable = this.enabled && Tutor.mode === "study_pal" && Tutor.palActive;
    if (this.active && (!usable || this.session !== Tutor.session)) this.stop();
    const btn = document.getElementById("chat-talk");
    if (!btn) return;
    btn.classList.toggle("hidden", !usable);
    btn.classList.toggle("live", this.active);
    btn.querySelector("span").textContent = this.active ? "Stop talking" : "Talk";
    btn.title = this.active ? "End the spoken conversation (the round goes on)" : "Talk to Study Pal instead of typing";
  },

  status(text) {
    const el = document.getElementById("voice-status");
    el.textContent = text || "";
    el.classList.toggle("hidden", !text);
  },

  async start() {
    if (this.active || !this.enabled) return;
    this.active = true; this.closing = false; this.session = Tutor.session;
    Voice.stopSpeaking?.();
    this.sync(); this.status("Connecting to Study Pal…");
    try {
      // ask for the mic first: without it there is no point in opening a paid session
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const grant = await api(`${this.base()}/session`, { method: "POST", body: { session: this.session } });
      if (!this.active) return this.teardown();
      const pc = (this.pc = new RTCPeerConnection());
      this.audio = new Audio(); this.audio.autoplay = true;
      pc.ontrack = (ev) => { this.audio.srcObject = ev.streams[0]; };
      pc.onconnectionstatechange = () => { if (["failed", "closed"].includes(pc.connectionState) && this.active) { toast("The voice connection dropped", "error"); this.stop(); } };
      pc.addTrack(this.stream.getTracks()[0], this.stream);
      const dc = (this.dc = pc.createDataChannel("oai-events"));
      dc.onmessage = (ev) => { try { this.onEvent(JSON.parse(ev.data)); } catch (e) { console.warn("voice event", e); } };
      dc.onopen = () => { this.opening = true; this.send({ type: "response.create" }); this.status("Study Pal is speaking…"); }; // it opens with its question
      await pc.setLocalDescription(await pc.createOffer());
      const res = await fetch(grant.sdp_url, {
        method: "POST", body: pc.localDescription.sdp,
        headers: { Authorization: `Bearer ${grant.client_secret}`, "Content-Type": "application/sdp" },
      });
      if (!res.ok) throw new Error(`OpenAI did not accept the voice connection (${res.status})`);
      await pc.setRemoteDescription({ type: "answer", sdp: await res.text() });
    } catch (e) {
      const denied = e.name === "NotAllowedError" || e.name === "NotFoundError";
      toast(denied ? "Allow the microphone to talk to Study Pal" : e.message, "error");
      this.stop();
    }
  },

  stop() {
    if (!this.active && !this.pc && !this.stream) return;
    this.active = false;
    this.teardown();
    if (this.saying) { this.finishSaying(""); }
    this.heard.clear(); this.lastHeard = null;
    this.saveFree(); this.filler = null; this.opening = false;
    this.status("");
    this.sync();
  },

  teardown() {
    try { this.dc?.close(); } catch { /* already closed */ }
    try { this.pc?.close(); } catch { /* already closed */ }
    this.stream?.getTracks().forEach((t) => t.stop());
    if (this.audio) { this.audio.srcObject = null; }
    this.pc = this.dc = this.stream = this.audio = null;
  },

  send(event) { if (this.dc?.readyState === "open") this.dc.send(JSON.stringify(event)); },

  onEvent(ev) {
    switch (ev.type) {
      case "input_audio_buffer.speech_started": this.status("Listening…"); this.hear(ev.item_id, ""); break;
      // the student's words, live
      case "conversation.item.input_audio_transcription.delta": this.hear(ev.item_id, ev.delta || ""); break;
      case "conversation.item.input_audio_transcription.completed": this.hear(ev.item_id, null, ev.transcript || ""); break;
      // Study Pal's words, live (GA and beta event names)
      case "response.output_audio_transcript.delta":
      case "response.audio_transcript.delta": this.speak(ev.delta || ""); break;
      case "input_audio_buffer.speech_stopped": this.status("…"); this.lastHeard?.classList.remove("live"); break;
      case "output_audio_buffer.started": this.status("Study Pal is speaking…"); break;
      case "output_audio_buffer.stopped":
        if (this.closing) { this.wrapUp(); break; }
        this.status("Your turn. Just talk.");
        break;
      case "response.done": this.onResponse(ev.response || {}); break;
      case "error": console.warn("realtime error", ev.error); if (ev.error?.message) toast(ev.error.message, "error"); break;
      default: break;
    }
  },

  // The student's live bubble for one spoken item: created when they start, filled delta by delta.
  hear(itemId, delta, final) {
    const key = itemId || "current";
    let el = this.heard.get(key);
    if (!el) {
      if (final === "" || (delta === "" && final === undefined && this.heard.has(key))) return;
      el = Tutor.render({ role: "user", mode: "study_pal", content: "" });
      el.classList.add("live");
      this.heard.set(key, el);
      this.lastHeard = el;
    }
    const text = el.querySelector(".msg-text");
    if (delta && el.dataset.paraphrase) { text.textContent = ""; delete el.dataset.paraphrase; } // the real words replace it
    if (final !== undefined && final !== null) { text.textContent = final.trim() || text.textContent; delete el.dataset.paraphrase; }
    else if (delta) text.textContent += delta; // deltas are append-only, spaces included
    if (final !== undefined && final !== null) {
      el.classList.remove("live");
      if (!text.textContent.trim()) { el.remove(); this.heard.delete(key); if (this.lastHeard === el) this.lastHeard = null; }
      else if (!el.dataset.id && !el.dataset.consumed) {
        // everything the student says lands in the chat history, also a greeting the check never sees
        el._note = api(`${this.base()}/note`, { method: "POST", body: { session: this.session, role: "user", text: text.textContent.trim() } })
          .then((msg) => { el.dataset.id = msg.id; return msg.id; }).catch(() => null);
      }
    }
    this.follow();
  },

  // Study Pal's reply to a checked turn, word by word in the bubble that waited for it.
  speak(delta) {
    if (!delta || this.opening) return; // the opener is already in the chat as text
    const say = this.saying;
    if (say) { // the reply to a checked turn: in the bubble that waited for it, after the filler words
      if (!say.live) {
        say.live = true;
        say.el.classList.add("pal", "live");
        say.el.innerHTML = `<div class="pal-label">Study Pal</div><div class="msg-text"></div>`;
        say.el.querySelector(".msg-text").textContent = say.prefix ? `${say.prefix} ` : "";
      }
      say.el.querySelector(".msg-text").textContent += delta;
    } else { // anything else it says, word by word in its own bubble
      if (!this.cur) {
        const el = Tutor.render({ role: "assistant", mode: "study_pal", content: "", meta: {} });
        el.classList.add("live");
        this.cur = { el, text: "" };
      }
      this.cur.text += delta;
      this.cur.el.querySelector(".msg-text").textContent = this.cur.text;
    }
    this.follow();
  },

  // A reply Study Pal gave without the check (e.g. to "how's it going?"): stored like the rest of the chat.
  async saveFree(spoken = "") {
    const cur = this.cur;
    this.cur = null;
    const words = (spoken || cur?.text || "").trim();
    if (!cur) return;
    cur.el.classList.remove("live");
    if (!words) { cur.el.remove(); return; }
    try {
      const msg = await api(`${this.base()}/note`, { method: "POST", body: { session: this.session, role: "assistant", text: words } });
      const stored = Tutor.render(msg);
      if (cur.el.isConnected) cur.el.replaceWith(stored); else stored.remove();
    } catch { /* it stays on screen; only the history misses it */ }
  },

  follow() {
    const chat = document.getElementById("chat");
    if (chat.scrollHeight - chat.scrollTop - chat.clientHeight < 220) chat.scrollTop = chat.scrollHeight;
  },

  onResponse(response) {
    const items = response.output || [];
    const calls = items.filter((i) => i.type === "function_call");
    const spoken = items.filter((i) => i.type === "message")
      .flatMap((i) => i.content || []).map((c) => c.transcript || c.text || "").join(" ").trim();
    if (this.opening) { this.opening = false; if (!calls.length) return; }
    if (calls.length) { // words before a call ("Hm, okay") stay: the checked reply continues in the same bubble
      if (this.cur) { this.filler = this.cur; this.cur = null; }
      calls.forEach((c) => this.onCall(c));
      return;
    }
    if (this.saying) this.finishSaying(spoken);
    else this.saveFree(spoken);
  },

  // The model's check_explanation call: show what the student said, run the silent check, hand back the move.
  async onCall(call) {
    let text = "";
    try { text = (JSON.parse(call.arguments || "{}").student_text || "").trim(); } catch { /* handled below */ }
    const answer = (output) => {
      this.send({ type: "conversation.item.create", item: { type: "function_call_output", call_id: call.call_id, output: JSON.stringify(output) } });
      this.send({ type: "response.create" });
    };
    // what the student really said (live transcript) beats the model's paraphrase in the tool call
    const live = this.lastHeard;
    const heardText = live?.querySelector(".msg-text")?.textContent.trim() || "";
    if (heardText) text = heardText;
    if (!text) return answer({ error: "nothing understood", how: "Ask the student to say it again." });
    if (this.saying) await this.finishSaying("");
    this.lastHeard = null;
    let questionId = null;
    if (live?._note) questionId = await live._note; // already stored when it was heard
    else if (live) live.dataset.consumed = "1"; // the check stores it (no second copy from /note)
    let asked = live;
    if (asked && !heardText) { // the check came before the first transcribed word: the paraphrase stands in
      asked.querySelector(".msg-text").textContent = text;
      asked.dataset.paraphrase = "1";
    }
    if (!asked) asked = Tutor.render({ role: "user", mode: "study_pal", content: text });
    const filler = this.filler;
    this.filler = null;
    const pending = filler?.el?.isConnected ? filler.el : Tutor.render({ role: "assistant", content: "", sources: [], meta: {} });
    const prefix = filler?.text?.trim() || "";
    if (prefix) {
      pending.classList.remove("live");
      pending.insertAdjacentHTML("beforeend", `<div class="pal-thinking"><span class="typing"><i></i><i></i><i></i></span></div>`);
    } else {
      pending.innerHTML = `<span class="typing"><i></i><i></i><i></i></span> <span class="muted small">Study Pal is thinking about your explanation…</span>`;
    }
    Tutor.avatar(pending, "think");
    this.status("Study Pal is thinking…");
    try {
      const turn = await api(`${this.base()}/turn`, { method: "POST", body: { session: this.session, text, question_id: questionId } });
      if (turn.question_id && !asked.dataset.id) { asked.dataset.id = turn.question_id; asked.insertAdjacentHTML("beforeend", Tutor.toolsHtml("user")); }
      this.saying = { messageId: turn.message_id, el: pending, state: turn.state, prefix };
      this.closing = turn.state === "wrap_up";
      if (!this.active) return this.finishSaying("");
      answer(turn.guide);
    } catch (e) {
      pending.remove();
      toast(e.message, "error");
      answer({ error: "the check failed", how: "Say briefly that something went wrong on your side and ask the student to repeat the last point." });
    }
  },

  // Store what was really said (empty: the stand-in text from the backend stays) and show it in the chat.
  async finishSaying(spoken) {
    const say = this.saying;
    if (!say) return;
    this.saying = null;
    try {
      const said = spoken ? [say.prefix, spoken].filter(Boolean).join(" ") : ""; // empty keeps the stand-in
      const msg = await api(`${this.base()}/said`, { method: "POST", body: { message_id: say.messageId, text: said } });
      const stored = Tutor.render(msg); // the stored reply takes the live bubble's place
      if (say.el.isConnected) say.el.replaceWith(stored); else say.el.remove();
      Tutor.announceNote(msg.meta?.map_note); // what this spoken turn put on the knowledge map
      ChatList.load().then(() => Tutor.refreshTitle()).catch(() => {});
    } catch (e) { say.el.remove(); toast(e.message, "error"); }
    if (this.closing) setTimeout(() => this.wrapUp(), 6000); // fallback if the "audio finished" event never comes
  },

  // Study Pal said its closing sentence: end the voice session and show the summary.
  async wrapUp() {
    if (!this.closing) return;
    this.closing = false;
    this.stop();
    await Tutor.endPal();
  },
};
