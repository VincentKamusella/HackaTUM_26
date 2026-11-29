// Rendering of generated material (slides, exercises, FAQ), shared by lecturer and student pages.
const BLOOM_NAMES = { remember: "Remember", understand: "Understand", apply: "Apply", analyze: "Analyse", evaluate: "Evaluate", create: "Create" };
const KIND_NAMES = { slide: "Explanatory slide", slides: "Clarification slides", exercise: "Exercise", faq: "FAQ", exam: "Mock exam", tutorial: "Tutorial sheet" };

function slidePreview(content, accent) {
  return `
    <div class="slide-preview" style="--accent-color:${esc(accent || "#1f3b8a")}">
      <div class="slide-title">${esc(content.title)}</div>
      <ul>${(content.bullets || []).map((b) => `<li>${esc(b)}</li>`).join("")}</ul>
      ${content.example ? `<div class="slide-example"><strong>Example:</strong> ${esc(content.example)}</div>` : ""}
    </div>`;
}

const SLIDE_PURPOSE = { misconception: "The misconception", explanation: "The missing step", example: "Worked example" };

function renderMaterialBody(m, accent, { showSolution = true } = {}) {
  const c = m.content;
  if (m.kind === "slides") { // a sequence of 2-3 slides made for a knowledge-map node
    return `${c.builds_on ? `<p class="small muted">Follows ${esc(c.builds_on)}${c.node_title ? ` · for “${esc(c.node_title)}”` : ""}</p>` : ""}
      ${(c.slides || []).map((s, i) => `<div class="slide-seq">
        <div class="small muted">${i + 1} / ${c.slides.length} · ${esc(SLIDE_PURPOSE[s.purpose] || s.purpose || "")}</div>
        ${slidePreview(s, accent)}
        ${s.speaker_notes && showSolution ? `<details class="small"><summary>Speaker notes</summary>${md(s.speaker_notes)}</details>` : ""}</div>`).join("")}`;
  }
  if (m.kind === "slide") {
    return slidePreview(c, accent) +
      (c.speaker_notes && showSolution ? `<details class="small"><summary>Speaker notes</summary>${md(c.speaker_notes)}</details>` : "");
  }
  if (m.kind === "exercise") {
    return `<div class="exercise-statement">${md(c.statement)}</div>
      <ol class="hint-list">${(c.hints || []).map((h) => `<li>${esc(h)}</li>`).join("")}</ol>
      ${showSolution ? `<details><summary><strong>Solution</strong></summary>${md(c.solution)}</details>` : ""}`;
  }
  if (m.kind === "faq") return `<p><strong>${esc(c.question)}</strong></p>${md(c.answer)}`;
  if (m.kind === "exam" || m.kind === "tutorial") return renderTaskCollection(m, showSolution);
  return `<pre>${esc(JSON.stringify(c, null, 2))}</pre>`;
}

function renderCoverage(cov) {
  if (!cov || !cov.objectives.length) return "";
  const levels = cov.levels;
  return `
    <h4 style="margin-top:14px">Coverage matrix: learning goals × Bloom levels</h4>
    <div style="overflow-x:auto"><table class="data coverage">
      <tr><th>Learning goal</th>${levels.map((l) => `<th title="${l}">${esc(cov.level_labels[l])}</th>`).join("")}</tr>
      ${cov.objectives.map((o, i) => {
        const row = cov.cells[String(i)] || {};
        return `<tr class="${row && Object.keys(row).length ? "" : "gap"}"><td>${esc(o)}</td>${levels.map((l) =>
          `<td class="cell">${row[l] ? row[l].map((n) => `<span class="badge primary">T${n}</span>`).join(" ") : ""}</td>`).join("")}</tr>`;
      }).join("")}
    </table></div>
    ${cov.uncovered.length ? `<p class="small"><span class="badge warn">${cov.uncovered.length} learning goals not covered</span></p>` : ""}`;
}

function renderPlan(plan) {
  if (!plan) return "";
  return `<h4 style="margin-top:14px">Run sheet for the tutorial</h4>
    <table class="data"><tr><th>Min.</th><th>Duration</th><th>Activity</th></tr>
    ${plan.map((p) => `<tr><td>${p.start}</td><td>${p.minutes}′</td><td>${esc(p.activity)}</td></tr>`).join("")}</table>`;
}

function renderTaskCollection(m, showSolution) {
  const c = m.content;
  return `${c.intro ? md(c.intro) : ""}
    ${c.total_points ? `<p class="small muted">${c.tasks.length} tasks · ${c.total_points} points · ${c.duration_minutes} minutes</p>` : ""}
    ${(c.tasks || []).map((t, i) => `
      <div class="task">
        <div class="row between"><strong>${esc(t.title || `Task ${i + 1}`)}</strong>
          <span class="small muted">${t.points ? `${t.points} pts` : ""} ${t.bloom_level ? `· ${esc(BLOOM_NAMES[t.bloom_level] || t.bloom_level)}` : ""}</span></div>
        ${md(t.statement)}
        ${t.misconception ? `<p class="small"><strong>Typical misconception:</strong> ${esc(t.misconception)}</p>` : ""}
        ${showSolution && t.hints ? `<details class="small"><summary>Hints for tutors</summary><ol>${t.hints.map((h) => `<li>${esc(h)}</li>`).join("")}</ol></details>` : ""}
        ${showSolution && t.solution ? `<details class="small"><summary>Solution</summary>${md(t.solution)}</details>` : ""}
      </div>`).join("")}
    ${showSolution ? renderCoverage(c.coverage) + renderPlan(c.plan) : ""}`;
}
