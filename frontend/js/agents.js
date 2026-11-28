// Agent harnesses: what each agent may do (tools, guardrails, budget), recent traces, research notes.
const AGENT_ICONS = { tutor: "chat", research: "search", analyst: "target", assistant: "sparkles" };
const AGENT_NAMES = { tutor: "Tutor", research: "Research", analyst: "Analysing", assistant: "Teaching assistant" };

const Agents = {
  course: null,

  init(course) {
    this.course = course;
    document.getElementById("run-filter").onchange = () => this.loadRuns();
    document.getElementById("research-run").onclick = (ev) => withBusy(ev.currentTarget, async () => {
      const note = await api(`/courses/${course.id}/research`, { method: "POST", body: { topic: document.getElementById("research-topic").value } });
      this.renderNote(note);
      this.loadRuns();
      toast("Research agent finished");
    });
    document.getElementById("research-topic").onchange = async (ev) => {
      const note = await api(`/courses/${course.id}/research?topic=${encodeURIComponent(ev.target.value)}`);
      this.renderNote(note);
    };
    document.getElementById("runs").addEventListener("click", (ev) => {
      const row = ev.target.closest("[data-run]");
      if (row) document.getElementById(`run-${row.dataset.run}`)?.classList.toggle("hidden");
    });
  },

  async load() {
    const [specs, topics] = await Promise.all([api("/agents"), api(`/courses/${this.course.id}/research/topics`)]);
    document.getElementById("agent-cards").innerHTML = specs.agents.map((a) => `
      <article class="agent-card">
        <h3>${icon(AGENT_ICONS[a.name] || "agents")}${esc(a.title)}</h3>
        <p class="small">${esc(a.purpose)}</p>
        <div class="row small"><span class="badge primary">${specs.engine === "claude" ? esc(a.model) : "offline policy"}</span>
          <span class="badge">max ${a.max_steps} tool steps</span><span class="badge">effort ${esc(a.effort)}</span></div>
        <div class="label">Tools (read-only)</div>
        <ul>${a.tools.map((t) => `<li><code>${esc(t.name)}</code> – ${esc(t.description)}</li>`).join("")}</ul>
        <div class="label">Guardrails</div>
        <ul>${a.guardrails.map((g) => `<li><strong>${esc(g.name)}</strong> – ${esc(g.description)}</li>`).join("")}</ul>
        <details class="small"><summary class="muted">System prompt</summary><pre style="white-space:pre-wrap">${esc(a.system)}</pre></details>
      </article>`).join("");
    const select = document.getElementById("research-topic");
    const current = select.value;
    select.innerHTML = topics.map((t) => `<option value="${esc(t.name)}">${t.has_note ? "✓ " : ""}${esc(t.chapter.replace(/^Lecture (\d+):.*/, "L$1"))} · ${esc(t.name)}</option>`).join("");
    if (current) select.value = current;
    this.loadRuns();
  },

  async loadRuns() {
    const agent = document.getElementById("run-filter").value;
    const runs = await api(`/courses/${this.course.id}/agents/runs?limit=40${agent ? `&agent=${agent}` : ""}`);
    document.getElementById("runs").innerHTML = `<tr><th>When</th><th>Agent</th><th>Task</th><th>Engine</th><th>Tool calls</th><th>Guardrails</th><th>Time</th></tr>` +
      (runs.length ? runs.map((r) => {
        const failed = r.guardrails.filter((g) => !g.passed);
        return `
        <tr class="run-row" data-run="${r.id}" style="cursor:pointer">
          <td class="small">${fmtDate(r.created_at, { timeStyle: "short", dateStyle: "short" })}</td>
          <td>${esc(AGENT_NAMES[r.agent] || r.agent)}</td>
          <td class="small"><code>${esc(r.task)}</code>${r.summary ? `<div class="muted">${esc(r.summary)}</div>` : ""}</td>
          <td><span class="badge ${r.engine === "claude" ? "primary" : ""}">${r.engine}</span></td>
          <td>${r.steps.length}</td>
          <td>${failed.length ? `<span class="badge warn" title="${esc(failed.map((g) => `${g.name}: ${g.detail}`).join("; "))}">${failed.length} repaired</span>`
            : `<span class="badge success">${r.guardrails.length} passed</span>`}</td>
          <td class="small">${r.duration_ms} ms</td>
        </tr>
        <tr class="hidden" id="run-${r.id}"><td colspan="7"><div class="run-steps">
          ${r.steps.map((s) => `→ ${esc(s.tool)}(${esc(JSON.stringify(s.input))})`).join("<br>") || "no tool calls"}
          <br>${r.guardrails.map((g) => `${g.passed ? "✓" : "⚠"} ${esc(g.name)}: ${esc(g.detail)}`).join("<br>")}</div></td></tr>`;
      }).join("") : `<tr><td colspan="7" class="empty">No runs yet.</td></tr>`);
  },

  renderNote(note) {
    const c = note.content;
    const checks = (note.guardrails.checks || []).map((g) => `<span class="badge ${g.passed ? "success" : "warn"}" title="${esc(g.detail)}">${g.passed ? "✓" : "⚠"} ${esc(g.name)}</span>`).join(" ");
    document.getElementById("research-note").innerHTML = `
      <div class="card flat" style="background:var(--surface-2)">
        <div class="row between"><h3 style="margin:0">${esc(note.topic)}</h3><span class="badge">${note.engine}</span></div>
        <div class="row" style="margin:8px 0">${checks}</div>
        <p>${esc(c.summary)}</p>
        <ul>${c.key_ideas.map((i) => `<li>${i.title ? `<strong>${esc(i.title)}:</strong> ` : ""}${esc(i.explanation)} <span class="tiny muted">${esc(i.source_refs.join(", "))}</span></li>`).join("")}</ul>
        ${c.lecturer_says.length ? `<p class="small"><strong>Lecturer quotes:</strong></p><ul class="small">${c.lecturer_says.map((q) => `<li>"${esc(q.quote)}"</li>`).join("")}</ul>` : ""}
        ${c.worked_example ? `<p class="small"><strong>Worked example:</strong> ${esc(c.worked_example.problem)}</p>` : ""}
        ${c.pitfalls.length ? `<p class="small"><strong>Pitfalls:</strong> ${c.pitfalls.map((p) => esc(p.text)).join(" · ")}</p>` : ""}
        <p class="small muted">Sources: ${sourceChips(note.sources)}</p>
      </div>`;
  },
};
