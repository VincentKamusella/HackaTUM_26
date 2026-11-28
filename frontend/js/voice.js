// Voice: the mic records audio in the browser and the backend transcribes it with a local Whisper
// model (the browser's own speech recognition depends on vendor servers and often fails silently).
// Read-aloud uses speechSynthesis. Hands-free office-hour loop: listen -> ask -> speak -> listen.
const Voice = {
  courseId: null,
  recorder: null,
  pending: null,
  conversation: false,
  lang: "en-US",

  get canListen() { return Boolean(navigator.mediaDevices?.getUserMedia && window.MediaRecorder); },
  get canSpeak() { return "speechSynthesis" in window; },
  get recording() { return Boolean(this.recorder); },

  // Strip markdown and citation markers so the voice reads naturally.
  plain(text) {
    return text.replace(/\[S\d+\]/g, "").replace(/\*\*/g, "").replace(/`/g, "").replace(/^\s*[-•]\s*/gm, "").replace(/_{3,}/g, "blank");
  },

  speak(text, { onEnd } = {}) {
    if (!this.canSpeak) return;
    speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(this.plain(text));
    utterance.lang = this.lang;
    const voice = speechSynthesis.getVoices().find((v) => v.lang === this.lang);
    if (voice) utterance.voice = voice;
    utterance.rate = 1.05;
    utterance.onend = () => onEnd && onEnd();
    speechSynthesis.speak(utterance);
  },

  stopSpeaking() { if (this.canSpeak) speechSynthesis.cancel(); },

  // Record until stopListening() (a second click) or ~1.5 s of silence after speaking; then transcribe.
  // onInterim receives the final text (callers fill their textarea from it); onState gets "listening" / "transcribing".
  listen({ onInterim, onState } = {}) {
    if (this.recorder) { this.stopListening(); return this.pending; }
    this.stopSpeaking(); // barge-in: talking interrupts the tutor
    this.pending = this._record().then(async (blob) => {
      if (!blob || blob.size < 1500) return "";
      onState && onState("transcribing");
      const form = new FormData();
      form.append("audio", blob, blob.type.includes("mp4") ? "speech.mp4" : "speech.webm");
      const res = await api(`/courses/${this.courseId}/speech/transcribe`, { method: "POST", form });
      const text = (res.text || "").trim();
      if (text) onInterim && onInterim(text);
      return text;
    }).finally(() => { this.pending = null; });
    onState && onState("listening");
    return this.pending;
  },

  async _record() {
    if (!this.canListen) throw new Error("This browser cannot record audio");
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch (e) {
      throw new Error(e.name === "NotAllowedError" ? "Microphone access was denied – allow it in the browser and the system settings"
        : e.name === "NotFoundError" ? "No microphone found" : `Microphone error: ${e.message}`);
    }
    return new Promise((resolve, reject) => {
      const rec = new MediaRecorder(stream);
      const chunks = [];
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const analyser = ctx.createAnalyser();
      ctx.createMediaStreamSource(stream).connect(analyser);
      const buf = new Uint8Array(analyser.fftSize);
      const started = performance.now();
      let spoke = false, lastLoud = started, timer;
      const tick = () => {
        analyser.getByteTimeDomainData(buf);
        const rms = Math.sqrt(buf.reduce((a, v) => a + (v - 128) ** 2, 0) / buf.length);
        const now = performance.now();
        if (rms > 6) { lastLoud = now; if (!spoke && now - started > 250) { spoke = true; this.stopSpeaking(); } }
        if ((spoke && now - lastLoud > 1500) || now - started > 60000 || (!spoke && now - started > 10000)) this.stopListening();
        else timer = setTimeout(tick, 100);
      };
      rec.ondataavailable = (ev) => ev.data.size && chunks.push(ev.data);
      rec.onstop = () => {
        clearTimeout(timer);
        stream.getTracks().forEach((t) => t.stop());
        ctx.close();
        this.recorder = null;
        resolve(spoke || chunks.length ? new Blob(chunks, { type: rec.mimeType }) : null);
      };
      rec.onerror = (ev) => { this.recorder = null; reject(ev.error || new Error("Recording failed")); };
      this.recorder = rec;
      rec.start();
      tick();
    });
  },

  stopListening() { if (this.recorder && this.recorder.state !== "inactive") this.recorder.stop(); },
};

// Wire voice controls into the tutor chat (mic button, hands-free voice mode, read-aloud).
function setupTutorVoice() {
  const input = document.getElementById("chat-input");
  const mic = document.getElementById("chat-mic");
  const toggle = document.getElementById("voice-mode");
  const status = document.getElementById("voice-status");
  mic.disabled = !Voice.canListen;
  mic.title = Voice.canListen ? "Speak your question" : "This browser cannot record audio";
  toggle.disabled = !Voice.canListen || !Voice.canSpeak;
  toggle.title = "Hands-free: speak, listen to the answer, interrupt any time";

  async function listenAndAsk() {
    mic.classList.add("listening");
    status.classList.remove("hidden");
    status.textContent = "Listening …";
    try {
      const text = await Voice.listen({
        onInterim: (t) => { input.value = t; },
        onState: (st) => {
          status.textContent = st === "transcribing" ? "Transcribing …" : "Listening … click 🎤 again or pause to finish";
          if (st === "transcribing") mic.classList.remove("listening");
        },
      });
      mic.classList.remove("listening");
      if (!text) {
        if (Voice.conversation) stopConversation();
        status.classList.add("hidden");
        toast("Didn't catch anything – try again a bit closer to the mic");
        return;
      }
      input.value = "";
      status.textContent = "The tutor is thinking …";
      const reply = await Tutor.send(text);
      if (reply && Voice.canSpeak) {
        status.textContent = "The tutor is speaking – press 🎤 to interrupt";
        Voice.speak(reply.content, { onEnd: () => (Voice.conversation ? listenAndAsk() : status.classList.add("hidden")) });
      } else {
        status.classList.add("hidden");
      }
    } catch (e) {
      mic.classList.remove("listening");
      status.classList.add("hidden");
      stopConversation();
      toast(e.message, "error");
    }
  }

  function stopConversation() {
    Voice.conversation = false;
    toggle.textContent = "🗣️ Voice";
    Voice.stopListening();
    Voice.stopSpeaking();
  }

  mic.onclick = () => (Voice.recording ? Voice.stopListening() : listenAndAsk());
  toggle.onclick = () => {
    if (Voice.conversation) { stopConversation(); status.classList.add("hidden"); return; }
    Voice.conversation = true;
    toggle.textContent = "⏹ Stop voice";
    listenAndAsk();
  };
}
