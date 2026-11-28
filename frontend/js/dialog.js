// Feynman mode (explain to a confused peer) and oral exam simulator, with optional voice.
const Dialog = {
  courseId: null,
  session: null,
  mode: "feynman",

  async init(courseId) {
    this.courseId = courseId;
    const topics = await api(`/courses/${courseId}/exercises/topics`);
    document.getElementById("dialog-topic").innerHTML = topics.map((t) =>
      `<option value="${esc(t.name)}">${esc(t.chapter.replace(/^Lecture (\d+):.*/, "L$1"))} · ${esc(t.name)}</option>`).join("");
    segmented(document.getElementById("dialog-mode"), (mode) => {
      this.mode = mode;
      document.getElementById("dialog-intro").innerHTML = mode === "feynman"
        ? "Explain the topic to a confused fellow student. They keep asking until all key points are covered – that is how you find your gaps."
        : "Simulated oral exam: questions in the lecturer's style, every answer graded, a grade tendency at the end. Best done by voice.";
    });
    document.getElementById("dialog-start").onclick = (ev) => withBusy(ev.currentTarget, () => this.start());
    document.getElementById("dialog-form").addEventListener("submit", (ev) => { ev.preventDefault(); this.send(); });
    document.getElementById("dialog-input").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); this.send(); }
    });
    document.getElementById("dialog-finish").onclick = () => this.finish();
    const mic = document.getElementById("dialog-mic");
    mic.disabled = !Voice.canListen;
    mic.onclick = async () => {
      if (Voice.recording) { Voice.stopListening(); return; }
      mic.classList.add("listening");
      try {
        const text = await Voice.listen({ onInterim: (t) => { document.getElementById("dialog-input").value = t; } });
        if (text) await this.send(text);
      } catch (e) { toast(e.message, "error"); }
      finally { mic.classList.remove("listening"); }
    };
  },

  async start() {
    const topic = document.getElementById("dialog-topic").value;
    const res = await api(`/courses/${this.courseId}/dialog`, { method: "POST", body: { mode: this.mode, topic } });
    this.session = res.session;
    document.getElementById("dialog-chat").innerHTML = "";
    document.getElementById("dialog-summary").innerHTML = "";
    this.progress(0);
    this.render(res.message);
  },

  render(m) {
    const el = document.createElement("div");
    el.className = `msg ${m.role}`;
    el.innerHTML = m.role === "user" ? esc(m.content) : md(m.content);
    const meta = m.meta || {};
    if (m.role === "assistant" && meta.score !== undefined) {
      el.innerHTML += `<div class="meta"><span class="badge ${meta.score >= 0.5 ? "success" : "warn"}">Score ${Math.round(meta.score * 100)} %</span></div>`;
    }
    document.getElementById("dialog-chat").querySelector(".empty")?.remove();
    document.getElementById("dialog-chat").appendChild(el);
    el.scrollIntoView({ behavior: "smooth", block: "end" });
    if (m.role === "assistant" && document.getElementById("dialog-speak").checked) Voice.speak(m.content);
    if (meta.progress !== undefined) this.progress(meta.progress);
    if (meta.finished) this.finish();
  },

  progress(value) {
    const bar = document.getElementById("dialog-progress");
    bar.classList.toggle("hidden", this.mode !== "feynman");
    bar.querySelector("span").style.width = `${Math.round(value * 100)}%`;
    bar.title = `${Math.round(value * 100)} % of the key points explained`;
  },

  async send(textArg) {
    if (!this.session) { toast("Start a session first", "error"); return; }
    const input = document.getElementById("dialog-input");
    const text = (textArg ?? input.value).trim();
    if (!text) return;
    input.value = "";
    this.render({ role: "user", content: text });
    try {
      const reply = await api(`/courses/${this.courseId}/dialog/${this.session}`, { method: "POST", body: { text } });
      this.render(reply);
    } catch (e) { toast(e.message, "error"); }
  },

  async finish() {
    if (!this.session) return;
    const s = await api(`/courses/${this.courseId}/dialog/${this.session}/summary`);
    const el = document.getElementById("dialog-summary");
    el.innerHTML = s.mode === "feynman" ? `
      <h3>Summary: ${esc(s.topic)}</h3>
      <p>${Math.round(s.progress * 100)} % of the key points explained.</p>
      ${s.explained.length ? `<p class="small"><strong>Solid:</strong></p><ul class="small">${s.explained.map((p) => `<li>✓ ${esc(p)}</li>`).join("")}</ul>` : ""}
      ${s.gaps.length ? `<p class="small"><strong>Gaps:</strong></p><ul class="small">${s.gaps.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : ""}
      ${s.misconceptions.length ? `<p class="small"><strong>Misconceptions:</strong> ${s.misconceptions.map(esc).join("; ")}</p>` : ""}
      <p class="small muted">Read up: ${sourceChips(s.sources)}</p>` : `
      <h3>Exam result: ${esc(s.topic)}</h3>
      <div class="row"><div class="stat"><div class="value">${s.grade_estimate}</div><div class="label">grade tendency</div></div>
        <div class="stat"><div class="value">${Math.round(s.average * 100)} %</div><div class="label">avg. over ${s.questions} questions</div></div></div>
      <p class="small muted">Read up: ${sourceChips(s.sources)}</p>`;
    el.querySelectorAll(".source-chip").forEach((chip) => {
      chip.onclick = () => openSource(Number(chip.dataset.doc), Number(chip.dataset.page));
    });
  },
};
