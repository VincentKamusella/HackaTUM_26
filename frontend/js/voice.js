// Voice mode via the browser's Web Speech API: dictation, read-aloud, and a hands-free
// "Sprechstunde" loop (listen -> ask tutor -> speak answer -> listen), interruptible at any time.
const Voice = {
  Recognition: window.SpeechRecognition || window.webkitSpeechRecognition,
  recognizer: null,
  conversation: false,
  lang: "de-DE",

  get canListen() { return Boolean(this.Recognition); },
  get canSpeak() { return "speechSynthesis" in window; },

  // Strip markdown and citation markers so the voice reads naturally.
  plain(text) {
    return text.replace(/\[S\d+\]/g, "").replace(/\*\*/g, "").replace(/`/g, "").replace(/^\s*[-•]\s*/gm, "").replace(/_{3,}/g, "Lücke");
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

  // Listen once; calls onInterim with partial text and resolves with the final transcript.
  listen({ onInterim } = {}) {
    return new Promise((resolve, reject) => {
      if (!this.canListen) { reject(new Error("Spracherkennung wird von diesem Browser nicht unterstützt (Chrome/Edge nutzen)")); return; }
      this.stopSpeaking(); // barge-in: talking interrupts the tutor
      this.recognizer?.abort();
      const rec = new this.Recognition();
      rec.lang = this.lang;
      rec.interimResults = true;
      rec.continuous = false;
      let finalText = "";
      rec.onresult = (ev) => {
        let interim = "";
        for (const result of ev.results) {
          if (result.isFinal) finalText += result[0].transcript;
          else interim += result[0].transcript;
        }
        onInterim && onInterim(finalText + interim);
      };
      rec.onspeechstart = () => this.stopSpeaking();
      rec.onerror = (ev) => reject(new Error(ev.error === "not-allowed" ? "Mikrofon nicht freigegeben" : ev.error));
      rec.onend = () => { this.recognizer = null; resolve(finalText.trim()); };
      this.recognizer = rec;
      rec.start();
    });
  },

  stopListening() { this.recognizer?.stop(); },
};

// Wire voice controls into the tutor chat.
function setupTutorVoice() {
  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");
  const mic = document.createElement("button");
  mic.type = "button";
  mic.className = "btn secondary mic";
  mic.title = Voice.canListen ? "Frage sprechen" : "Spracherkennung nicht verfügbar";
  mic.innerHTML = "🎤";
  mic.disabled = !Voice.canListen;
  form.insertBefore(mic, form.lastElementChild);

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "btn ghost small";
  toggle.id = "voice-mode";
  toggle.textContent = "🗣️ Sprechstunde starten";
  toggle.disabled = !Voice.canListen || !Voice.canSpeak;
  document.getElementById("tutor-clear").before(toggle);

  const status = document.createElement("div");
  status.className = "voice-status small muted hidden";
  form.before(status);

  async function listenAndAsk() {
    mic.classList.add("listening");
    status.classList.remove("hidden");
    status.textContent = "Ich höre zu …";
    try {
      const text = await Voice.listen({ onInterim: (t) => { input.value = t; } });
      mic.classList.remove("listening");
      if (!text) { if (Voice.conversation) stopConversation(); status.classList.add("hidden"); return; }
      status.textContent = "Tutor denkt nach …";
      const reply = await Tutor.send(text);
      if (reply && Voice.canSpeak) {
        status.textContent = "Tutor spricht – einfach reinreden oder 🎤 drücken zum Unterbrechen";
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
    toggle.textContent = "🗣️ Sprechstunde starten";
    Voice.stopListening();
    Voice.stopSpeaking();
  }

  mic.onclick = () => (Voice.recognizer ? Voice.stopListening() : listenAndAsk());
  toggle.onclick = () => {
    if (Voice.conversation) { stopConversation(); status.classList.add("hidden"); return; }
    Voice.conversation = true;
    toggle.textContent = "⏹ Sprechstunde beenden";
    listenAndAsk();
  };

  // Read-aloud button on every tutor answer (also an accessibility feature).
  document.getElementById("chat").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-speak]");
    if (b) Voice.speak(b.closest(".msg").dataset.text || "");
  });
}

// Dictation + read-aloud for the exercise card.
function setupExerciseVoice() {
  document.getElementById("exercise-card").addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-voice]");
    if (!b) return;
    if (b.dataset.voice === "read") Voice.speak(Exercises.current.statement);
    if (b.dataset.voice === "dictate") {
      const area = document.getElementById("exercise-answer");
      const base = area.value ? area.value + " " : "";
      b.classList.add("listening");
      try { await Voice.listen({ onInterim: (t) => { area.value = base + t; } }); }
      catch (e) { toast(e.message, "error"); }
      finally { b.classList.remove("listening"); }
    }
  });
}
