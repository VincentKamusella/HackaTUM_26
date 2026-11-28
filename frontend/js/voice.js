// Voice mode via the browser's Web Speech API: dictation, read-aloud, and a hands-free
// office-hour loop (listen -> ask tutor -> speak answer -> listen), interruptible at any time.
const Voice = {
  Recognition: window.SpeechRecognition || window.webkitSpeechRecognition,
  recognizer: null,
  conversation: false,
  lang: "en-US",

  get canListen() { return Boolean(this.Recognition); },
  get canSpeak() { return "speechSynthesis" in window; },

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

  // Listen once; calls onInterim with partial text and resolves with the final transcript.
  listen({ onInterim } = {}) {
    return new Promise((resolve, reject) => {
      if (!this.canListen) { reject(new Error("Speech recognition is not supported by this browser (use Chrome or Edge)")); return; }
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
      rec.onerror = (ev) => reject(new Error(ev.error === "not-allowed" ? "Microphone access was denied" : ev.error));
      rec.onend = () => { this.recognizer = null; resolve(finalText.trim()); };
      this.recognizer = rec;
      rec.start();
    });
  },

  stopListening() { this.recognizer?.stop(); },
};

// Wire voice controls into the tutor chat (mic button, hands-free voice mode, read-aloud).
function setupTutorVoice() {
  const input = document.getElementById("chat-input");
  const mic = document.getElementById("chat-mic");
  const toggle = document.getElementById("voice-mode");
  const status = document.getElementById("voice-status");
  mic.disabled = !Voice.canListen;
  mic.title = Voice.canListen ? "Speak your question" : "Speech recognition not available in this browser";
  toggle.disabled = !Voice.canListen || !Voice.canSpeak;
  toggle.title = "Hands-free: speak, listen to the answer, interrupt any time";

  async function listenAndAsk() {
    mic.classList.add("listening");
    status.classList.remove("hidden");
    status.textContent = "Listening …";
    try {
      const text = await Voice.listen({ onInterim: (t) => { input.value = t; } });
      mic.classList.remove("listening");
      if (!text) { if (Voice.conversation) stopConversation(); status.classList.add("hidden"); return; }
      input.value = "";
      status.textContent = "The tutor is thinking …";
      const reply = await Tutor.send(text);
      if (reply && Voice.canSpeak) {
        status.textContent = "The tutor is speaking – just talk or press 🎤 to interrupt";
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

  mic.onclick = () => (Voice.recognizer ? Voice.stopListening() : listenAndAsk());
  toggle.onclick = () => {
    if (Voice.conversation) { stopConversation(); status.classList.add("hidden"); return; }
    Voice.conversation = true;
    toggle.textContent = "⏹ Stop voice";
    listenAndAsk();
  };
}
