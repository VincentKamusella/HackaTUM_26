// Student page: slide viewer, tutor and (later) questions, exercises, materials.
const State = { course: null, user: null, docs: [], doc: null, page: 1 };

async function loadDocs() {
  State.docs = await api(`/courses/${State.course.id}/documents`);
  document.getElementById("doc-list").innerHTML = State.docs.map((d) => `
    <li data-doc="${d.id}" class="${State.doc && State.doc.id === d.id ? "active" : ""}">
      <strong>${esc(d.title)}</strong>
      <div class="small muted">${d.page_count} Seiten ${d.is_homework ? '· <span class="badge warn">Hausaufgabe</span>' : ""}</div>
    </li>`).join("");
}

async function openDoc(id, page = 1) {
  if (!State.doc || State.doc.id !== id) State.doc = await api(`/documents/${id}`);
  State.page = Math.min(Math.max(1, page), State.doc.pages.length || 1);
  renderPage();
  loadDocs();
}

function currentPage() {
  return State.doc.pages.find((p) => p.page === State.page) || { page: State.page, heading: "", text: "" };
}

function renderPage() {
  const doc = State.doc;
  const page = currentPage();
  document.getElementById("viewer-title").textContent = doc.title;
  document.getElementById("page-indicator").textContent = `Seite ${State.page} / ${doc.pages.length}`;
  document.getElementById("viewer-page").innerHTML = doc.renderable
    ? `<img src="/api/documents/${doc.id}/pages/${State.page}.png?token=${getToken()}" alt="${esc(page.heading)}">`
    : `<div class="page-text">${esc(page.text)}</div>`;
  document.getElementById("viewer-actions").innerHTML = `
    <button class="btn danger small" id="lost-btn" title="Live in der Vorlesung: anonymes Signal an die Lehrenden">😵 Ich bin raus</button>
    <button class="btn warn small" id="mark-page">🤔 Hier verstehe ich nichts</button>
    <button class="btn secondary small" id="question-about-page">Frage zu dieser Folie</button>
    <button class="btn secondary small" id="ask-about-page">Tutor zu dieser Folie fragen</button>`;
  document.getElementById("lost-btn").onclick = (ev) => sendLostSignal(ev.currentTarget, doc.id, State.page);
  document.getElementById("mark-page").onclick = (ev) =>
    withBusy(ev.currentTarget, () => Questions.mark(doc.id, State.page));
  document.getElementById("question-about-page").onclick = () => {
    Questions.setAttach({ document_id: doc.id, page: State.page, heading: page.heading,
                          label: doc.kind === "slides" ? `Folie ${State.page}` : `Seite ${State.page}` });
    switchTab("panel-questions");
    document.getElementById("q-text").focus();
  };
  document.getElementById("ask-about-page").onclick = () => {
    switchTab("panel-tutor");
    const input = document.getElementById("chat-input");
    input.value = `Zu „${page.heading}“ (Seite ${State.page}): `;
    input.focus();
  };
  document.dispatchEvent(new CustomEvent("pagechange", { detail: { doc, page: State.page, heading: page.heading } }));
}

async function sendLostSignal(button, documentId, page) {
  try {
    const res = await api(`/courses/${State.course.id}/live/confusion`, {
      method: "POST", body: { document_id: documentId, page },
    });
    toast(res.accepted ? "Signal gesendet – anonym. Die Lehrperson sieht, dass es gerade hakt."
                       : "Schon gesendet – kurz warten.");
    button.disabled = true;
    setTimeout(() => { button.disabled = false; }, 30000);
  } catch (e) { toast(e.message, "error"); }
}

function switchTab(panelId) {
  document.querySelector(`.tab[data-panel="${panelId}"]`)?.click();
}

async function search(q) {
  const el = document.getElementById("search-results");
  if (q.trim().length < 2) { el.innerHTML = ""; return; }
  const hits = await api(`/courses/${State.course.id}/search?q=${encodeURIComponent(q)}&k=5`);
  el.innerHTML = hits.map((h) => `
    <li><button class="source-chip" data-doc="${h.document_id}" data-page="${h.page}">📄 ${esc(h.label)}</button>
      <div class="muted">${esc(h.heading)}</div></li>`).join("");
}

(async function init() {
  const { user, course } = await requireCourse();
  Object.assign(State, { user, course });
  if (course.my_role !== "student") {
    renderHeader(user, course, [{ href: "/pages/lecturer.html", label: "Dashboard" }]);
  } else {
    renderHeader(user, course);
  }
  setupTabs();
  await loadDocs();
  const firstSlides = State.docs.find((d) => d.kind === "slides");
  if (firstSlides) openDoc(firstSlides.id);

  document.getElementById("doc-list").addEventListener("click", (ev) => {
    const li = ev.target.closest("[data-doc]");
    if (li) openDoc(Number(li.dataset.doc));
  });
  document.getElementById("prev-page").onclick = () => State.doc && openDoc(State.doc.id, State.page - 1);
  document.getElementById("next-page").onclick = () => State.doc && openDoc(State.doc.id, State.page + 1);
  document.addEventListener("keydown", (ev) => {
    if (!State.doc || ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
    if (ev.key === "ArrowLeft") openDoc(State.doc.id, State.page - 1);
    if (ev.key === "ArrowRight") openDoc(State.doc.id, State.page + 1);
  });
  let timer;
  document.getElementById("search").addEventListener("input", (ev) => {
    clearTimeout(timer);
    timer = setTimeout(() => search(ev.target.value).catch((e) => toast(e.message, "error")), 250);
  });
  document.getElementById("search-results").addEventListener("click", (ev) => {
    const chip = ev.target.closest(".source-chip");
    if (chip) openDoc(Number(chip.dataset.doc), Number(chip.dataset.page));
  });

  window.openSource = (docId, page) => { switchTab("panel-slides"); openDoc(docId, page); };
  const openMaterial = async (id) => {
    switchTab("panel-materials");
    await loadMaterials();
    document.getElementById(`material-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  Notifications.init(course.id, { onOpen: openMaterial });
  loadMaterials();
  Tutor.init(course.id, { onSourceClick: window.openSource });
  setupTutorVoice();
  Questions.init(course.id);
  Exercises.init(course.id);
  setupExerciseVoice();
  Dialog.init(course.id);
  Learning.init(course.id);

  connectSocket(course.id, (msg) => {
    if (msg.event.startsWith("question.") && document.getElementById("panel-questions").classList.contains("active")) {
      Questions.load();
    }
    if (msg.event === "material.published") {
      toast(`Neues Material freigegeben: ${msg.data.title}`);
      Notifications.refresh();
      loadMaterials();
    }
    document.dispatchEvent(new CustomEvent("socket", { detail: msg }));
  });
  document.getElementById("material-feed").addEventListener("click", (ev) => {
    const chip = ev.target.closest(".source-chip");
    if (chip) window.openSource(Number(chip.dataset.doc), Number(chip.dataset.page));
  });
})();

async function loadMaterials() {
  const list = await api(`/courses/${State.course.id}/materials`);
  const accent = (State.course.style_profile || {}).accent_color;
  document.getElementById("material-feed").innerHTML = list.length ? list.map((m) => `
    <article class="card material-card" id="material-${m.id}">
      <div class="meta"><span class="badge primary">${KIND_NAMES[m.kind] || m.kind}</span>
        <span class="small muted">freigegeben ${fmtDate(m.reviewed_at)}</span></div>
      <h3>${esc(m.title)}</h3>
      ${renderMaterialBody(m, accent, { showSolution: m.kind !== "slide" })}
      <p class="small muted" style="margin-top:8px">Quellen: ${sourceChips(m.sources)}</p>
      ${m.kind === "slide" ? `<a class="btn secondary small" href="/api/materials/${m.id}/export.pptx?token=${getToken()}">PPTX herunterladen</a>` : ""}
    </article>`).join("") : `<p class="empty">Noch kein neues Material. Stell Fragen – daraus entsteht es.</p>`;
}
