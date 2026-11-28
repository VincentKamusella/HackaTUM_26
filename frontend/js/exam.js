// Real exam practice: tasks from the old exam, per-subtask answers, feedback, hints and readiness.
const VERDICT_LABELS = { correct: "Correct", partial: "Partly correct", wrong: "Not yet" };

const Exam = {
  courseId: null,
  tasks: [],
  current: null,

  samples: {},
  diagnosis: null,

  init(courseId) {
    this.courseId = courseId;
    api(`/courses/${courseId}/concept-map/samples`).then((s) => { this.samples = s; }).catch(() => {});
    segmented(document.getElementById("exam-mode"), (mode) => {
      document.getElementById("exam-list").classList.toggle("hidden", mode !== "real");
      document.getElementById("topic-list").classList.toggle("hidden", mode !== "topic");
      if (mode === "topic") Exercises.show();
      else if (this.current) this.render();
      else this.placeholder();
    });
    document.getElementById("exam-list").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-task]");
      if (b) this.open(Number(b.dataset.task));
    });
    document.getElementById("exam-main").addEventListener("click", (ev) => { if (!Exercises.active()) this.onClick(ev); });
  },

  placeholder() {
    document.getElementById("exam-main").innerHTML =
      `<div class="card empty">${icon("exam")}Choose a task on the left. You answer subtask by subtask and get feedback like in a real correction.</div>`;
  },

  async loadList() {
    this.tasks = await api(`/courses/${this.courseId}/exam-practice`);
    document.getElementById("exam-list").innerHTML = this.tasks.length ? this.tasks.map((t) => {
      const ready = t.readiness.score;
      const tone = ready === null ? "" : ready >= 0.75 ? "success" : ready >= 0.4 ? "warn" : "danger";
      return `
        <button class="task-item ${this.current && this.current.id === t.id ? "active" : ""}" data-task="${t.id}">
          <div class="row between nowrap"><span class="title">Task ${t.number} · ${esc(t.title)}</span>
            <span class="badge">${t.points} pts</span></div>
          <div class="small muted">${plural(t.parts, "subtask")}${t.score !== null ? ` · your score ${t.score}/${t.points}` : ""}</div>
          <div class="meter ${tone}" title="Readiness"><span style="width:${ready === null ? 0 : Math.max(4, ready * 100)}%"></span></div>
        </button>`;
    }).join("") : `<p class="empty">No old exam has been uploaded for this course yet.</p>`;
  },

  async open(id) {
    document.querySelector('#exam-mode [data-value="real"]').click();
    this.current = await api(`/exam-tasks/${id}`);
    this.diagnosis = null;
    this.render();
    this.loadList();
  },

  render() {
    const t = this.current;
    const scored = t.parts.some((p) => p.feedback);
    const r = t.readiness;
    const el = document.getElementById("exam-main");
    el.innerHTML = `
      <div class="card">
        <div class="card-head">
          <div><h2 style="margin:0">Task ${t.number}: ${esc(t.title)}</h2>
            <div class="small muted">Old exam · ${t.points} points · ${plural(t.parts.length, "subtask")}
              <button class="source-chip" data-doc="${t.source.document_id}" data-page="${t.source.page}">${icon("slides")}Original page</button></div></div>
          ${scored ? `<span class="score-ring">${t.score}<small>/ ${t.points} pts</small></span>` : ""}
        </div>
        <div class="need-box">
          <div class="row between"><strong>What you need for this task</strong>
            <span class="small muted">checked by the analysing agent against your progress</span></div>
          ${r.topics.map((topic) => `
            <div class="need-topic">
              <span><span class="pill status-${topic.status}">${STATUS_LABELS[topic.status]}</span> ${esc(topic.name)}
                ${topic.problems.length ? `<span class="small muted"> – ${esc(topic.problems[0])}</span>` : ""}</span>
              <span class="row">
                <button class="source-chip" data-doc="${topic.document_id}" data-page="${topic.page}">${icon("slides")}${esc(topic.label)}</button>
                ${topic.status !== "ready" ? `<button class="btn soft small" data-explain="${esc(topic.name)}">✦ Explain</button>` : ""}
              </span>
            </div>`).join("")}
        </div>
        ${t.preamble ? `<div class="given"><strong>Given:</strong> ${esc(t.preamble)}</div>` : ""}
        ${t.parts.map((p) => this.partHtml(p)).join("")}
        <div class="row" style="margin-top:12px">
          <button class="btn" data-act="check-all">Check all answers</button>
          <span class="small muted">Feedback never reveals the official solution – unlock it per subtask after trying.</span>
        </div>
      </div>
      ${this.uploadHtml()}`;
  },

  uploadHtml() {
    const t = this.current, samples = this.samples[t.id] || [];
    return `
      <div class="card diag-card" style="margin-top:16px">
        <div class="card-head"><div><h3 style="margin:0">Solved it on paper? Upload your solution</h3>
          <div class="small muted">The AI finds the wrong step and follows it down the knowledge map to the skill that is actually missing.</div></div></div>
        <div class="row">
          <label class="small">Subtask <select id="diag-label"><option value="">whole task</option>
            ${t.parts.map((p) => `<option value="${p.label}">${p.label})</option>`).join("")}</select></label>
          <input type="file" id="diag-file" accept="image/jpeg,image/png,image/webp,application/pdf">
        </div>
        <textarea id="diag-text" rows="5" placeholder="…or paste your steps, one per line"></textarea>
        <div class="row" style="margin-top:8px">
          <button class="btn" data-act="diagnose">Analyse my solution</button>
          ${samples.length ? `<span class="small muted">Demo samples:</span>${samples.map((s, i) =>
            `<button class="btn ghost small" data-act="sample" data-sample="${i}">${esc(s.label)}</button>`).join("")}` : ""}
        </div>
        <div id="diag-result">${this.diagnosis ? this.diagnosisHtml(this.diagnosis) : ""}</div>
      </div>`;
  },

  diagnosisHtml(d) {
    const first = d.findings.find((f) => f.verdict === "wrong");
    const tone = d.status === "correct" ? "correct" : d.status === "unclear" ? "partial" : first?.error_type === "slip" ? "partial" : "wrong";
    const heads = { correct: "No error found", unclear: "Not sure", error: first?.error_type === "slip" ? "Calculation slip – no knowledge gap" : "Error found" };
    const types = { gap: "knowledge gap", misconception: "misconception", slip: "calculation slip", follow_on: "follow-on error" };
    return `
      <div class="feedback ${tone}" style="margin-top:12px">
        <div class="row between"><strong>${heads[d.status]}</strong>
          <span class="badge" title="${d.engine === "llm" ? "The analysing agent reads and judges the solution" : "Offline: matched against the typical mistakes the lecturer's map knows"}">${d.engine === "llm" ? "AI diagnosis" : "offline patterns"}</span></div>
        <div>${cmFmt(d.summary)}</div>
      </div>
      <ol class="diag-steps">${d.steps.map((s, i) => {
        const f = d.findings.find((x) => x.step === i + 1 && x.verdict === "wrong");
        return `<li class="${f ? "bad" : first && i + 1 > first.step ? "after" : ""}"><span>${cmFmt(s)}</span>
          ${f ? `<div class="small"><strong>${types[f.error_type] || "error"}:</strong> ${cmFmt(f.explanation)}${f.uncertain ? " <em>(uncertain – only marked at topic level)</em>" : ""}</div>` : ""}</li>`;
      }).join("")}</ol>
      ${first && first.path.length && !first.uncertain && first.error_type !== "slip" ? `
        <div class="root-cause"><div class="small muted">Where the cause sits on the map</div>
          <div class="crumbs">${first.path.map((p, i) => `<span class="crumb ${i === first.path.length - 1 ? "root" : ""}">${esc(p.title)}</span>`).join('<span class="sep">→</span>')}</div>
          <button class="btn small" data-act="show-map" data-node="${first.node_id}">Show on my knowledge map & close the gap →</button>
          <a class="btn secondary small" href="/pages/analysis.html?task=${this.current ? this.current.id : ""}" title="Step-by-step explanation on your example, verified and animated">Explain & animate</a></div>` : ""}`;
  },

  partHtml(p) {
    const fb = p.feedback;
    return `
      <div class="part" data-part="${p.label}">
        <div class="part-head">
          <div><span class="part-label">${p.label}</span>${esc(p.text)}</div>
          <span class="badge">${p.points} pts</span>
        </div>
        <textarea data-answer="${p.label}" placeholder="Your answer – write down your steps like in the exam…">${esc(p.answer || "")}</textarea>
        ${fb ? `<div class="feedback ${fb.verdict}">
            <div class="row between"><strong>${VERDICT_LABELS[fb.verdict]}</strong><strong>${fb.achieved} / ${fb.points} pts</strong></div>
            <div>${esc(fb.feedback)}</div>
            ${fb.gap ? `<div class="small" style="margin-top:4px">🎯 Added to your focus: ${esc(fb.gap)}</div>` : ""}
          </div>` : ""}
        ${p.hints.length ? `<div class="hints">${p.hints.map((h, i) => `<div class="hint"><strong>Hint ${i + 1}:</strong> ${esc(h.replace(/^[^:]+:\s*/, ""))}</div>`).join("")}</div>` : ""}
        ${p.solution ? `<div class="solution"><strong>Official solution:</strong> ${esc(p.solution)}</div>` : ""}
        <div class="row" style="margin-top:10px">
          <button class="btn secondary small" data-act="check" data-label="${p.label}">Check</button>
          <button class="btn ghost small" data-act="hint" data-label="${p.label}" ${p.hints_left ? "" : "disabled"}>💡 Hint (${p.hints_left} left)</button>
          <button class="btn ghost small" data-act="solution" data-label="${p.label}" ${p.solution || (!fb && p.hints_left) ? "disabled" : ""}
            title="Available after checking an answer or using all hints">Show official solution</button>
          ${typeof Voice !== "undefined" && Voice.canListen ? `<button class="btn ghost small mic" data-act="dictate" data-label="${p.label}">🎤 Dictate</button>` : ""}
        </div>
      </div>`;
  },

  answers(label) {
    const out = {};
    document.querySelectorAll("#exam-main [data-answer]").forEach((el) => {
      if ((!label || el.dataset.answer === label) && el.value.trim()) out[el.dataset.answer] = el.value;
    });
    return out;
  },

  async onClick(ev) {
    const chip = ev.target.closest(".source-chip");
    if (chip) { openSource(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    const explain = ev.target.closest("[data-explain]");
    if (explain) { Router.show("chat"); Tutor.send(`Explain ${explain.dataset.explain} again`, "deeper"); return; }
    const b = ev.target.closest("[data-act]");
    if (!b || b.disabled) return;
    const id = this.current.id, label = b.dataset.label;
    if (b.dataset.act === "sample") {
      const s = (this.samples[id] || [])[Number(b.dataset.sample)];
      document.getElementById("diag-text").value = s.text;
      document.getElementById("diag-label").value = s.part || "";
      document.getElementById("diag-file").value = "";
      return;
    }
    if (b.dataset.act === "show-map") { Router.show("map", { focus: Number(b.dataset.node) }); return; }
    if (b.dataset.act === "diagnose") {
      const form = new FormData();
      const file = document.getElementById("diag-file").files[0];
      const text = document.getElementById("diag-text").value.trim();
      if (!file && !text) { toast("Paste your steps or choose a file", "error"); return; }
      if (file) form.append("file", file);
      form.append("text", text);
      form.append("label", document.getElementById("diag-label").value);
      await withBusy(b, async () => {
        this.diagnosis = await api(`/exam-tasks/${id}/diagnose`, { method: "POST", form });
        document.getElementById("diag-result").innerHTML = this.diagnosisHtml(this.diagnosis);
        if (this.diagnosis.next_node) toast("Gap added to your knowledge map");
      });
      return;
    }
    if (b.dataset.act === "dictate") {
      const area = document.querySelector(`[data-answer="${label}"]`);
      const base = area.value ? area.value + " " : "";
      b.classList.add("listening");
      try { await Voice.listen({ onInterim: (t) => { area.value = base + t; } }); }
      catch (e) { toast(e.message, "error"); }
      finally { b.classList.remove("listening"); }
      return;
    }
    await withBusy(b, async () => {
      const drafts = this.answers();
      if (b.dataset.act === "check" || b.dataset.act === "check-all") {
        const answers = this.answers(b.dataset.act === "check" ? label : null);
        if (!Object.keys(answers).length) { toast("Write an answer first", "error"); return; }
        this.current = await api(`/exam-tasks/${id}/check`, { method: "POST", body: { answers } });
        const got = this.current.parts.filter((p) => answers[p.label]).map((p) => p.feedback);
        const pts = got.reduce((s, f) => s + f.achieved, 0), max = got.reduce((s, f) => s + f.points, 0);
        toast(`${pts} of ${max} points – ${got.some((f) => f.gap) ? "gaps added to your focus" : "well done!"}`);
      }
      if (b.dataset.act === "hint") this.current = { ...await api(`/exam-tasks/${id}/hint`, { method: "POST", body: { label } }), readiness: this.current.readiness };
      if (b.dataset.act === "solution") this.current = { ...await api(`/exam-tasks/${id}/solution`, { method: "POST", body: { label } }), readiness: this.current.readiness };
      this.current.parts.forEach((p) => { if (!p.answer && drafts[p.label]) p.answer = drafts[p.label]; }); // keep unsaved drafts
      this.render();
      this.loadList();
    });
  },
};
