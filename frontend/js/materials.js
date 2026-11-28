// Rendering of generated material (slides, exercises, FAQ), shared by lecturer and student pages.
const BLOOM_DE = { remember: "Erinnern", understand: "Verstehen", apply: "Anwenden", analyze: "Analysieren", evaluate: "Bewerten", create: "Erschaffen" };
const KIND_NAMES = { slide: "Erklär-Folie", exercise: "Übungsaufgabe", faq: "FAQ", exam: "Probeklausur", tutorial: "Tutoriumsblatt" };

function slidePreview(content, accent) {
  return `
    <div class="slide-preview" style="--accent:${esc(accent || "#1f3b8a")}">
      <div class="slide-title">${esc(content.title)}</div>
      <ul>${(content.bullets || []).map((b) => `<li>${esc(b)}</li>`).join("")}</ul>
      ${content.example ? `<div class="slide-example"><strong>Beispiel:</strong> ${esc(content.example)}</div>` : ""}
    </div>`;
}

function renderMaterialBody(m, accent, { showSolution = true } = {}) {
  const c = m.content;
  if (m.kind === "slide") {
    return slidePreview(c, accent) +
      (c.speaker_notes && showSolution ? `<details class="small"><summary>Sprechernotizen</summary>${md(c.speaker_notes)}</details>` : "");
  }
  if (m.kind === "exercise") {
    return `<div class="exercise-statement">${md(c.statement)}</div>
      <ol class="hint-list">${(c.hints || []).map((h) => `<li>${esc(h)}</li>`).join("")}</ol>
      ${showSolution ? `<details><summary><strong>Lösung</strong></summary>${md(c.solution)}</details>` : ""}`;
  }
  if (m.kind === "faq") return `<p><strong>${esc(c.question)}</strong></p>${md(c.answer)}`;
  if (m.kind === "exam" || m.kind === "tutorial") return renderTaskCollection(m, showSolution);
  return `<pre>${esc(JSON.stringify(c, null, 2))}</pre>`;
}

function renderCoverage(cov) {
  if (!cov || !cov.objectives.length) return "";
  const levels = cov.levels;
  return `
    <h4 style="margin-top:14px">Abdeckungsmatrix: Lernziele × Bloom-Stufen</h4>
    <div style="overflow-x:auto"><table class="data coverage">
      <tr><th>Lernziel</th>${levels.map((l) => `<th title="${l}">${esc(cov.level_labels[l])}</th>`).join("")}</tr>
      ${cov.objectives.map((o, i) => {
        const row = cov.cells[String(i)] || {};
        return `<tr class="${row && Object.keys(row).length ? "" : "gap"}"><td>${esc(o)}</td>${levels.map((l) =>
          `<td class="cell">${row[l] ? row[l].map((n) => `<span class="badge primary">A${n}</span>`).join(" ") : ""}</td>`).join("")}</tr>`;
      }).join("")}
    </table></div>
    ${cov.uncovered.length ? `<p class="small"><span class="badge warn">${cov.uncovered.length} Lernziele nicht abgedeckt</span></p>` : ""}`;
}

function renderPlan(plan) {
  if (!plan) return "";
  return `<h4 style="margin-top:14px">Ablaufplan für das Tutorium</h4>
    <table class="data"><tr><th>Min.</th><th>Dauer</th><th>Aktivität</th></tr>
    ${plan.map((p) => `<tr><td>${p.start}</td><td>${p.minutes}′</td><td>${esc(p.activity)}</td></tr>`).join("")}</table>`;
}

function renderTaskCollection(m, showSolution) {
  const c = m.content;
  return `${c.intro ? md(c.intro) : ""}
    ${c.total_points ? `<p class="small muted">${c.tasks.length} Aufgaben · ${c.total_points} Punkte · ${c.duration_minutes} Minuten</p>` : ""}
    ${(c.tasks || []).map((t, i) => `
      <div class="task">
        <div class="row between"><strong>${esc(t.title || `Aufgabe ${i + 1}`)}</strong>
          <span class="small muted">${t.points ? `${t.points} P.` : ""} ${t.bloom_level ? `· ${esc(BLOOM_DE[t.bloom_level] || t.bloom_level)}` : ""}</span></div>
        ${md(t.statement)}
        ${t.misconception ? `<p class="small"><strong>Typischer Denkfehler:</strong> ${esc(t.misconception)}</p>` : ""}
        ${showSolution && t.hints ? `<details class="small"><summary>Tipps für Tutor:innen</summary><ol>${t.hints.map((h) => `<li>${esc(h)}</li>`).join("")}</ol></details>` : ""}
        ${showSolution && t.solution ? `<details class="small"><summary>Lösung</summary>${md(t.solution)}</details>` : ""}
      </div>`).join("")}
    ${showSolution ? renderCoverage(c.coverage) + renderPlan(c.plan) : ""}`;
}
