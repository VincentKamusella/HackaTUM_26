// Knowledge base management for lecturers and tutors.
const KIND_LABELS = {
  slides: "Folien", script: "Skript", exercise: "Übungsblatt", exam: "Altklausur", recording: "Aufzeichnung", other: "Sonstiges",
};
let COURSE;

async function loadDocs() {
  const docs = await api(`/courses/${COURSE.id}/documents`);
  const el = document.getElementById("docs");
  el.innerHTML = docs.length ? docs.map((d) => `
    <li class="row between">
      <div>
        <strong>${esc(d.title)}</strong>
        <div class="small muted">
          <span class="badge">${KIND_LABELS[d.kind] || d.kind}</span>
          ${d.lecture_number ? `<span class="badge">VL ${d.lecture_number}</span>` : ""}
          ${d.is_homework ? `<span class="badge warn">Hausaufgabe</span>` : ""}
          <span class="badge ${d.status === "ready" ? "success" : d.status === "failed" ? "danger" : ""}">${d.status}</span>
          ${pages(d.page_count)} · ${esc(d.filename)}
        </div>
        ${d.error ? `<div class="small" style="color:var(--danger)">${esc(d.error)}</div>` : ""}
      </div>
      <div class="row">
        <button class="btn secondary small" data-view="${d.id}">Ansehen</button>
        <button class="btn secondary small" data-homework="${d.id}" data-value="${!d.is_homework}">
          ${d.is_homework ? "Hausaufgabe aus" : "Als Hausaufgabe"}</button>
        <a class="btn secondary small" href="/api/documents/${d.id}/file?token=${getToken()}">Download</a>
        <button class="btn ghost small" data-delete="${d.id}">Löschen</button>
      </div>
    </li>`).join("") : `<li class="empty">Noch keine Materialien.</li>`;
}

function renderStyle(profile) {
  const el = document.getElementById("style");
  if (!profile || !profile.language) {
    el.innerHTML = `<p class="empty">Noch keine Folien hochgeladen.</p>`;
    return;
  }
  el.innerHTML = `
    <div class="grid grid-3" style="gap:8px">
      <div class="stat card"><div class="value">${profile.language.toUpperCase()}</div><div class="label">Sprache</div></div>
      <div class="stat card"><div class="value">${profile.avg_points_per_slide}</div><div class="label">Punkte pro Folie</div></div>
      <div class="stat card"><div class="value">${profile.avg_words_per_slide}</div><div class="label">Wörter pro Folie</div></div>
    </div>
    <p class="small" style="margin-top:12px"><strong>Notation:</strong> ${(profile.notation || []).map((n) => `<span class="badge">${esc(n)}</span>`).join(" ") || "–"}</p>
    <p class="small"><strong>Schlüsselbegriffe:</strong> ${(profile.key_terms || []).map((n) => `<span class="badge primary">${esc(n)}</span>`).join(" ")}</p>
    <p class="small"><strong>Ansprache:</strong> ${esc(profile.addresses_students_as)} · <strong>Beispiele:</strong> ${profile.uses_examples ? "ja" : "nein"}
      · <strong>PPTX-Vorlage:</strong> ${profile.template_document_id ? "vorhanden" : "keine"}</p>
    ${profile.description ? `<p class="small muted">${esc(profile.description)}</p>` : ""}`;
}

async function showPreview(id) {
  const doc = await api(`/documents/${id}`);
  document.getElementById("preview").classList.remove("hidden");
  document.getElementById("preview-title").textContent = doc.title;
  document.getElementById("preview-pages").innerHTML = doc.pages.map((p) => `
    <figure class="page-thumb">
      ${doc.renderable ? `<img loading="lazy" src="/api/documents/${doc.id}/pages/${p.page}.png?token=${getToken()}" alt="Seite ${p.page}">`
        : `<pre class="page-text">${esc(p.text)}</pre>`}
      <figcaption class="small muted">Seite ${p.page} · ${esc(p.heading)}</figcaption>
    </figure>`).join("");
  document.getElementById("preview").scrollIntoView({ behavior: "smooth" });
}

(async function init() {
  const { user, course } = await requireCourse();
  COURSE = course;
  if (course.my_role === "student") { location.href = homeFor("student"); return; }
  renderHeader(user, course, [{ href: "/pages/lecturer.html", label: "Dashboard" }, { href: "/pages/course.html", label: "Knowledge Base" }]);
  renderStyle(course.style_profile);
  await loadDocs();

  document.getElementById("upload-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    withBusy(document.getElementById("upload-btn"), async () => {
      const form = new FormData();
      form.append("file", document.getElementById("file").files[0]);
      form.append("title", document.getElementById("title").value);
      form.append("kind", document.getElementById("kind").value);
      const lecture = document.getElementById("lecture").value;
      if (lecture) form.append("lecture_number", lecture);
      form.append("is_homework", document.getElementById("homework").checked);
      const doc = await api(`/courses/${COURSE.id}/documents`, { method: "POST", form });
      toast(doc.status === "ready" ? `„${doc.title}“ verarbeitet (${pages(doc.page_count)})` : `Fehler: ${doc.error}`, doc.status === "ready" ? "info" : "error");
      ev.target.reset();
      await loadDocs();
      renderStyle((await api(`/courses/${COURSE.id}`)).style_profile);
    });
  });

  document.getElementById("docs").addEventListener("click", async (ev) => {
    const t = ev.target.closest("button");
    if (!t) return;
    try {
      if (t.dataset.view) await showPreview(t.dataset.view);
      if (t.dataset.homework) {
        await api(`/documents/${t.dataset.homework}`, { method: "PATCH", body: { is_homework: t.dataset.value === "true" } });
        await loadDocs();
      }
      if (t.dataset.delete && confirm("Dokument wirklich löschen?")) {
        await api(`/documents/${t.dataset.delete}`, { method: "DELETE" });
        await loadDocs();
      }
    } catch (e) { toast(e.message, "error"); }
  });
  document.getElementById("preview-close").onclick = () => document.getElementById("preview").classList.add("hidden");
})();
