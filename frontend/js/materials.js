// Rendering of generated material (slides, exercises, FAQ), shared by lecturer and student pages.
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

function renderTaskCollection(m, showSolution) {
  const c = m.content;
  return `${c.intro ? md(c.intro) : ""}
    ${(c.tasks || []).map((t, i) => `
      <div class="task">
        <div class="row between"><strong>${esc(t.title || `Aufgabe ${i + 1}`)}</strong>
          <span class="small muted">${t.points ? `${t.points} P.` : ""} ${t.bloom_level ? `· ${esc(t.bloom_level)}` : ""}</span></div>
        ${md(t.statement)}
        ${showSolution && t.solution ? `<details class="small"><summary>Lösung</summary>${md(t.solution)}</details>` : ""}
      </div>`).join("")}`;
}
