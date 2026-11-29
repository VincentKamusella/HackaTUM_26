// Knowledge base for lecturers and tutors: documents and generated materials in nested folders.
// Per document: is it in the knowledge base (the agents read and cite it) and may students see it.
// Per folder: is it shared with students (Exam practice tab). Materials are approved here (see review.js).
const DOC_KINDS = { slides: "Slides", script: "Script", exercise: "Exercise sheet", exam: "Old exam", recording: "Recording", other: "Other" };

const Knowledge = {
  course: null,
  folders: [],
  docs: [],
  mats: [],
  sel: "all", // "all" | "approval" | "unsorted" | folder id
  filter: "all", // "all" | "documents" | "materials"
  view: null, // null (overview) | { type: "folder" | "document" | "material", id }
  expanded: null,
  styleConfig: null,
  styleDraftId: undefined,

  init(course) {
    this.course = course;
    this.expanded = Folders.openSet(`staff.folders.open.${course.id}`);
    document.getElementById("folder-new").onclick = () => this.newFolder(null);
    segmented(document.getElementById("kb-filter"), (value) => { this.filter = value; this.renderList(); });
    const tree = document.getElementById("folder-tree");
    tree.addEventListener("click", (ev) => this.onTreeClick(ev));
    tree.addEventListener("keydown", (ev) => {
      if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches("[data-folder]")) { ev.preventDefault(); ev.target.click(); }
    });
    document.getElementById("kb-list").addEventListener("click", (ev) => {
      const li = ev.target.closest("[data-doc], [data-material]");
      if (!li) return;
      if (li.dataset.material) Review.open(Number(li.dataset.material));
      else this.openDoc(Number(li.dataset.doc));
    });
    const main = document.getElementById("kb-main");
    main.addEventListener("click", (ev) => this.onMainClick(ev));
    main.addEventListener("change", (ev) => {
      const sel = ev.target.closest("[data-add-to-folder]");
      if (sel && sel.value) this.fileInto(Number(sel.value), sel.dataset.kind, Number(sel.dataset.ref));
      if (ev.target.id === "style-source") {
        this.styleDraftId = ev.target.value ? Number(ev.target.value) : null;
        this.renderOverview();
      }
    });
    main.addEventListener("submit", (ev) => {
      if (ev.target.id === "kb-upload") { ev.preventDefault(); this.upload(ev.target, ev.submitter); }
      if (ev.target.id === "variant-form") { ev.preventDefault(); this.variants(ev.submitter); }
    });
  },

  // --- data ------------------------------------------------------------------------------------------------

  async loadList() {
    const [tree, docs, mats, styleConfig] = await Promise.all([
      Folders.load(this.course.id),
      api(`/courses/${this.course.id}/documents`),
      api(`/courses/${this.course.id}/materials`),
      api(`/courses/${this.course.id}/slide-style`).catch(() => null),
    ]);
    this.folders = tree.course;
    this.docs = docs;
    this.mats = mats;
    this.styleConfig = styleConfig;
    if (typeof this.sel === "number" && !this.folder(this.sel)) this.sel = "all";
    setNavCount("knowledge", mats.filter((m) => m.status === "draft").length);
    this.renderTree();
    this.renderList();
    const v = this.view;
    if (!v) this.renderOverview();
    else if (v.type === "folder") this.folder(v.id) ? this.renderFolder() : (this.view = null, this.renderOverview());
    else if (v.type === "document") this.doc(v.id) ? this.renderDoc() : (this.view = null, this.renderOverview());
  },

  folder(id) { return this.folders.find((f) => f.id === id); },
  doc(id) { return this.docs.find((d) => d.id === id); },
  mat(id) { return this.mats.find((m) => m.id === id); },

  foldersOf(kind, id) {
    return this.folders.filter((f) => f.items.some((i) => i.kind === kind && i.ref_id === id));
  },

  // --- tree ------------------------------------------------------------------------------------------------

  toggle(id, force) {
    const open = force ?? !this.expanded.has(id);
    if (open) this.expanded.add(id); else this.expanded.delete(id);
    this.expanded.save();
  },

  renderTree() {
    const sel = this.sel;
    const drafts = this.mats.filter((m) => m.status === "draft").length;
    const pseudo = (key, label, ico, count = "") => `
      <div class="ftree-row ${sel === key ? "active" : ""}" data-folder="${key}" role="button" tabindex="0">
        <span class="ftree-chevron invisible"></span>${icon(ico, "icon ftree-icon")}<span class="ftree-name">${label}</span>${count}</div>`;
    const meta = (f) => {
      const n = f.items.length;
      const parentHidden = f.visible && !f.shown;
      return `${n ? `<span class="ftree-count">${n}</span>` : ""}
        <span class="ftree-vis ${f.shown ? "on" : ""}" title="${f.shown ? "Shared with students" : parentHidden ? "Shared, but a parent folder is hidden" : "Hidden from students"}">${icon(f.shown ? "eye" : "eyeOff")}</span>`;
    };
    document.getElementById("folder-tree").innerHTML =
      pseudo("all", "Everything", "kb") +
      pseudo("approval", "Waiting for approval", "check", drafts ? `<span class="badge warn">${drafts}</span>` : "") +
      pseudo("unsorted", "Not in a folder", "inbox") +
      (this.folders.length ? Folders.tree(this.folders, { open: this.expanded, selected: sel, meta })
        : `<p class="ftree-empty">No folders yet. Create one to organise documents and share them in Exam practice.</p>`);
  },

  onTreeClick(ev) {
    const t = ev.target.closest("[data-ftoggle]");
    if (t) { ev.stopPropagation(); this.toggle(Number(t.dataset.ftoggle)); this.renderTree(); return; }
    const row = ev.target.closest("[data-folder]");
    if (!row) return;
    const key = row.dataset.folder;
    Review.current = null;
    if (["all", "approval", "unsorted"].includes(key)) {
      this.sel = key;
      this.view = null;
    } else {
      const id = Number(key);
      this.toggle(id, this.sel === id ? !this.expanded.has(id) : true);
      this.sel = id;
      this.view = { type: "folder", id };
    }
    this.loadList();
  },

  // --- list of the selection -------------------------------------------------------------------------------

  inSelection() {
    const filed = (kind) => new Set(this.folders.flatMap((f) => f.items.filter((i) => i.kind === kind).map((i) => i.ref_id)));
    let docs = this.docs, mats = this.mats.filter((m) => m.status !== "rejected" || this.sel !== "all");
    if (this.sel === "approval") return { docs: [], mats: this.mats.filter((m) => m.status === "draft") };
    if (this.sel === "unsorted") {
      const d = filed("document"), m = filed("material");
      docs = docs.filter((x) => !d.has(x.id));
      mats = mats.filter((x) => !m.has(x.id));
    } else if (typeof this.sel === "number") {
      const items = this.folder(this.sel).items;
      const d = new Set(items.filter((i) => i.kind === "document").map((i) => i.ref_id));
      const m = new Set(items.filter((i) => i.kind === "material").map((i) => i.ref_id));
      docs = docs.filter((x) => d.has(x.id));
      mats = this.mats.filter((x) => m.has(x.id));
    }
    return { docs, mats };
  },

  renderList() {
    let { docs, mats } = this.inSelection();
    if (this.filter === "documents") mats = [];
    if (this.filter === "materials") docs = [];
    const v = this.view || {};
    const docLi = (d) => `
      <li class="cluster-item ${v.type === "document" && v.id === d.id ? "active" : ""}" data-doc="${d.id}">
        <div class="cluster-title row nowrap" style="gap:6px">${icon("file", "icon kb-ico")}<span class="kb-title">${esc(d.title)}</span></div>
        <div class="small muted row"><span class="badge">${esc(DOC_KINDS[d.kind] || d.kind)}</span>
          ${this.flags(d)}${d.status !== "ready" ? `<span class="badge ${d.status === "failed" ? "danger" : ""}">${esc(d.status)}</span>` : ""}</div>
      </li>`;
    const matLi = (m) => `
      <li class="cluster-item ${v.type === "material" && v.id === m.id ? "active" : ""}" data-material="${m.id}">
        <div class="cluster-title row nowrap" style="gap:6px">${icon("materials", "icon kb-ico")}<span class="kb-title">${esc(m.title)}</span></div>
        <div class="small muted row"><span class="badge primary">${KIND_NAMES[m.kind] || m.kind}</span>
          <span class="badge ${m.status === "published" ? "success" : m.status === "rejected" ? "danger" : "warn"}">${m.status === "draft" ? "waiting for approval" : m.status}</span>
          <span>${fmtDate(m.created_at, { dateStyle: "medium" })}</span></div>
      </li>`;
    document.getElementById("kb-list").innerHTML = docs.length || mats.length
      ? docs.map(docLi).join("") + mats.map(matLi).join("")
      : `<li class="empty">${this.sel === "approval" ? "Nothing waiting for approval." : "Nothing here."}</li>`;
  },

  flags(d) {
    return `<span class="kb-flag ${d.in_knowledge_base ? "on" : ""}" title="${d.in_knowledge_base ? "In the knowledge base: the agents read it" : "Not in the knowledge base"}">${icon("sparkles")}</span>
      <span class="kb-flag ${d.visible_to_students ? "on" : ""}" title="${d.visible_to_students ? "Visible to students" : "Hidden from students"}">${icon(d.visible_to_students ? "eye" : "eyeOff")}</span>
      ${d.is_homework ? `<span class="badge warn">Homework</span>` : ""}`;
  },

  // --- right side ------------------------------------------------------------------------------------------

  uploadForm(folderId) {
    return `
      <form id="kb-upload" class="kb-upload" data-folder="${folderId || ""}">
        <input type="file" id="kb-file" accept=".pdf,.pptx,.txt,.md" required>
        <div class="grid grid-2" style="gap:8px">
          <div><label for="kb-title">Title</label><input id="kb-title" placeholder="from file name"></div>
          <div><label for="kb-kind">Type</label>
            <select id="kb-kind">${Object.entries(DOC_KINDS).map(([k, l]) =>
              `<option value="${k}" ${k === (folderId ? "exam" : "slides") ? "selected" : ""}>${k === "exam" ? "Old exam (becomes practice tasks)" : k === "recording" ? "Recording transcript" : l}</option>`).join("")}</select></div>
          <div><label for="kb-lecture">Lecture no.</label><input id="kb-lecture" type="number" min="1"></div>
          ${folderId ? "" : `<div><label for="kb-folder">Folder</label><select id="kb-folder"><option value="">No folder</option>${Folders.options(this.folders)}</select></div>`}
        </div>
        <div class="kb-checks">
          <label class="check"><input type="checkbox" id="kb-in-kb" checked> Knowledge base <span class="muted small">– the agents read and cite it</span></label>
          <label class="check"><input type="checkbox" id="kb-visible" checked> Visible to students</label>
          <label class="check"><input type="checkbox" id="kb-homework"> Graded homework <span class="muted small">– the tutor only gives hints</span></label>
        </div>
        <button class="btn" type="submit">${icon("upload")} Upload &amp; process</button>
      </form>`;
  },

  generators() {
    return `
      <div class="row" style="gap:8px">
        <button class="btn secondary small" data-act="gen-exam">📝 Mock exam</button>
        <button class="btn secondary small" data-act="gen-tutorial">👥 Tutorial sheet of the week</button>
      </div>
      <form class="row nowrap" id="variant-form" style="margin-top:8px">
        <select id="variant-task" aria-label="Old exam task for variants"><option value="">Loading tasks…</option></select>
        <button class="btn secondary small" type="submit">🔁 Variants</button>
      </form>`;
  },

  async fillVariantTasks() {
    const sel = document.getElementById("variant-task");
    if (!sel) return;
    this.examTasks ||= await api(`/courses/${this.course.id}/exam-tasks`).catch(() => []);
    sel.innerHTML = this.examTasks.length ? this.examTasks.map((t) =>
      `<option value="${t.chunk_id}">${esc(t.label)} – ${esc(t.heading)}${t.is_homework ? " (homework)" : ""}</option>`).join("")
      : `<option value="">No old exam tasks in the knowledge base</option>`;
  },

  renderStyle() {
    const p = this.course.style_profile;
    if (!p || !p.language) return `<p class="empty">No slides in the knowledge base yet.</p>`;
    const config = this.styleConfig || { decks: [], selection: {} };
    const selection = config.selection || {};
    const selectedId = this.styleDraftId === undefined ? selection.source_document_id : this.styleDraftId;
    const deck = (config.decks || []).find((item) => item.id === selectedId);
    const layout = deck?.layouts?.find((item) => item.index === selection.layout_index) || deck?.layouts?.find((item) => item.usable) || deck?.layouts?.[0];
    const fidelity = {
      template_native: "Template-native",
      visually_derived: "Visually derived",
      course_consistent: "Course-consistent",
    }[deck ? (deck.is_pptx ? "template_native" : "visually_derived") : "course_consistent"];
    return `
      <div class="grid grid-3" style="gap:8px">
        <div class="stat card flat"><div class="value">${esc(p.language.toUpperCase())}</div><div class="label">language</div></div>
        <div class="stat card flat"><div class="value">${p.avg_points_per_slide}</div><div class="label">points per slide</div></div>
        <div class="stat card flat"><div class="value">${p.avg_words_per_slide}</div><div class="label">words per slide</div></div>
      </div>
      <p class="small" style="margin-top:12px"><strong>Notation:</strong> ${(p.notation || []).map((n) => `<span class="badge">${esc(n)}</span>`).join(" ") || "–"}</p>
      <p class="small"><strong>Key terms:</strong> ${(p.key_terms || []).map((n) => `<span class="badge primary">${esc(n)}</span>`).join(" ")}</p>
      <p class="small"><strong>Addresses students as:</strong> ${esc(p.addresses_students_as)} · <strong>Examples:</strong> ${p.uses_examples ? "yes" : "no"}
        · <strong>PPTX template:</strong> ${p.template_document_id ? "available" : "none"}
        ${p.accent_color ? ` · <strong>Accent:</strong> <span class="badge" style="background:${esc(p.accent_color)};color:#fff">${esc(p.accent_color)}</span>` : ""}</p>
      <div class="style-source">
        <div><div class="eyebrow">Generated-slide style</div><p class="small muted">Choose one main course deck. Every new draft records this source and its fidelity.</p></div>
        <div class="style-source-fields">
          <label>Style source
            <select id="style-source"><option value="">No source deck — course-consistent</option>
              ${(config.decks || []).map((item) => `<option value="${item.id}" ${item.id === selectedId ? "selected" : ""}>${esc(item.title)}${item.is_pptx ? " · PPTX" : " · visually derived"}</option>`).join("")}
            </select>
          </label>
          ${deck?.is_pptx ? `<label>Slide layout
            <select id="style-layout">${deck.layouts.map((item) => `<option value="${item.index}" ${item.usable ? "" : "disabled"} ${item.index === (selection.source_document_id === deck.id ? selection.layout_index : layout?.index) ? "selected" : ""}>${esc(item.name)}${item.usable ? "" : " · not usable for generated content"}</option>`).join("")}</select>
          </label>` : ""}
          <button class="btn secondary small" data-act="save-style">Save style source</button>
        </div>
        <div class="small">${statusPill(deck?.is_pptx ? "approved" : "draft", fidelity)}
          <span class="muted">${deck ? (deck.is_pptx ? "PPTX exports use the selected master and layout." : "PDF source guides density and colour only; exported layouts remain approximate.") : "Terms, notation and course density are preserved; no visual deck is claimed."}</span></div>
      </div>
      ${p.description ? `<p class="small muted">${esc(p.description)}</p>` : ""}`;
  },

  renderOverview() {
    const inKb = this.docs.filter((d) => d.in_knowledge_base).length;
    const drafts = this.mats.filter((m) => m.status === "draft").length;
    document.getElementById("kb-main").innerHTML = `
      <div class="grid grid-3 kb-stats">
        <div class="stat card flat"><div class="value">${inKb}<small> / ${this.docs.length}</small></div><div class="label">documents the agents read</div></div>
        <div class="stat card flat"><div class="value">${this.docs.filter((d) => d.visible_to_students).length}</div><div class="label">documents students can open</div></div>
        <div class="stat card flat"><div class="value">${drafts}</div><div class="label">materials waiting for approval</div></div>
      </div>
      <h3 style="margin-top:18px">Upload</h3>
      <p class="hint-text">Slides, scripts, exercise sheets, old exams and recording transcripts (PDF, PPTX, TXT, MD). Page and slide references are kept; the style is learned from slides in the knowledge base.</p>
      ${this.uploadForm(null)}
      <h3 style="margin-top:20px">Generate with the teaching assistant</h3>
      <p class="hint-text">Drafts land in <em>Waiting for approval</em> and in the selected folder. Students only see them after you publish.</p>
      ${this.generators()}
      <h3 style="margin-top:20px">Learned style</h3>
      ${this.renderStyle()}`;
    this.fillVariantTasks();
  },

  async renderFolder() {
    const f = this.folder(this.view.id);
    const crumbs = Folders.path(this.folders, f.id).map((p) => esc(p.name)).join(' <span class="sep">/</span> ');
    const subs = Folders.children(this.folders, f.id);
    const has = (kind, id) => f.items.some((i) => i.kind === kind && i.ref_id === id);
    const parentHidden = f.visible && !f.shown;
    document.getElementById("kb-main").innerHTML = `
      <div class="folder-panel">
        <div class="card-head">
          <div><div class="small muted">Folder</div><h2 style="margin:2px 0 0">${crumbs}</h2></div>
          <div class="row">
            <button class="btn secondary small" data-act="new-sub">${icon("folder")} Subfolder</button>
            <button class="btn ghost small" data-act="rename">${icon("edit")} Rename</button>
            <button class="btn ghost small" data-act="delete-folder">${icon("trash")} Delete</button>
          </div>
        </div>
        <div class="vis-box ${f.shown ? "on" : ""}">
          ${icon(f.shown ? "eye" : "eyeOff")}
          <div><strong>${f.shown ? "Shared with students" : "Hidden from students"}</strong>
            <div class="small muted">${parentHidden ? "Shared, but a parent folder is hidden – share that one too."
              : f.visible ? "Students see this folder in Exam practice, with the documents marked visible and the published materials inside."
              : "Only the teaching team sees this folder."}</div></div>
          <button class="btn ${f.visible ? "secondary" : ""} small" data-act="folder-visibility">${f.visible ? "Hide" : "Share with students"}</button>
        </div>
        ${subs.length ? `<div class="folder-grid">${subs.map((s) => `
          <button class="folder-tile" data-goto="${s.id}">${icon("folder")}<span>${esc(s.name)}</span>
            <span class="ftree-vis ${s.shown ? "on" : ""}">${icon(s.shown ? "eye" : "eyeOff")}</span></button>`).join("")}</div>` : ""}
        <h4 style="margin:14px 0 6px">Contents</h4>
        ${f.items.length ? `<ul class="folder-files">${f.items.map((it) => {
          const d = it.kind === "document" ? this.doc(it.ref_id) : null;
          return `<li><button class="ftree-leaf" ${it.kind === "material" ? `data-open-material="${it.ref_id}"` : `data-open-doc="${it.ref_id}"`}>
              ${icon(it.kind === "material" ? "materials" : "file")}<span>${esc(it.title)}</span>
              ${d ? this.flags(d) : ""}
              <span class="badge ${it.kind === "material" ? "primary" : ""}">${esc(it.kind === "material" ? KIND_NAMES[it.material_kind] || it.material_kind : DOC_KINDS[it.doc_kind] || it.doc_kind)}</span>
              ${it.kind === "material" && it.status !== "published" ? `<span class="badge warn" title="Students only see published material">${esc(it.status)}</span>` : ""}</button>
            <button class="btn ghost small icon-only" data-remove="${it.id}" title="Remove from this folder" aria-label="Remove ${esc(it.title)}">${icon("close")}</button></li>`;
        }).join("")}</ul>` : `<p class="small muted">Empty. Upload a file or add existing documents and materials.</p>`}
        <h4 style="margin:16px 0 6px">Add existing</h4>
        <div class="folder-form">
          <select id="folder-add-doc" aria-label="Document"><option value="">Document…</option>
            ${this.docs.filter((d) => !has("document", d.id)).map((d) => `<option value="${d.id}">${esc(d.title)} (${esc(DOC_KINDS[d.kind] || d.kind)})</option>`).join("")}</select>
          <button class="btn secondary small" data-act="add-doc">Add</button>
        </div>
        <div class="folder-form">
          <select id="folder-add-material" aria-label="Material"><option value="">Material…</option>
            ${this.mats.filter((m) => !has("material", m.id) && m.status !== "rejected").map((m) => `<option value="${m.id}">${esc(m.title)} · ${esc(KIND_NAMES[m.kind] || m.kind)}${m.status === "draft" ? " (draft)" : ""}</option>`).join("")}</select>
          <button class="btn secondary small" data-act="add-material">Add</button>
        </div>
        <details class="kb-details" style="margin-top:14px"><summary><strong>Upload into this folder</strong></summary>${this.uploadForm(f.id)}</details>
        <details class="kb-details"><summary><strong>Generate into this folder</strong></summary><div style="margin-top:10px">${this.generators()}</div></details>
      </div>`;
    this.fillVariantTasks();
  },

  folderChips(kind, id, studentsCanSee) {
    const inside = this.foldersOf(kind, id);
    const others = this.folders.filter((f) => !inside.includes(f));
    return `<div class="row small material-folders">${icon("folder")}
      ${inside.length ? inside.map((f) => `<span class="badge ${f.shown ? "success" : ""}" title="${f.shown ? "Shared with students" : "Folder hidden from students"}">${esc(Folders.path(this.folders, f.id).map((p) => p.name).join(" / "))}</span>`).join("")
        : `<span class="muted">In no folder</span>`}
      ${others.length ? `<select data-add-to-folder data-kind="${kind}" data-ref="${id}" style="width:auto" aria-label="Add to folder"><option value="">Add to folder…</option>
        ${Folders.options(this.folders, { exclude: inside.map((f) => f.id) })}</select>` : ""}
      ${!studentsCanSee && inside.some((f) => f.shown) ? `<span class="muted">· students do not see it yet</span>` : ""}</div>`;
  },

  openDoc(id) {
    Review.current = null;
    this.view = { type: "document", id };
    this.renderList();
    this.renderDoc();
  },

  async renderDoc() {
    const d = this.doc(this.view.id);
    const el = document.getElementById("kb-main");
    const box = (on, ico, title, text, act, label) => `
      <div class="vis-box ${on ? "on" : ""}">${icon(ico)}
        <div><strong>${title}</strong><div class="small muted">${text}</div></div>
        <button class="btn ${on ? "secondary" : ""} small" data-act="${act}">${label}</button></div>`;
    const inShared = this.foldersOf("document", d.id).some((f) => f.shown);
    el.innerHTML = `
      <div class="card-head" style="flex-wrap:wrap;gap:10px">
        <div><div class="small muted">${esc(DOC_KINDS[d.kind] || d.kind)}${d.lecture_number ? ` · Lecture ${d.lecture_number}` : ""} · ${pages(d.page_count)} · ${esc(d.filename)}</div>
          <h2 style="margin:2px 0 0">${esc(d.title)}</h2></div>
        <div class="row">
          <a class="btn secondary small" href="${API_BASE}/documents/${d.id}/file?token=${getToken()}">Download</a>
          <button class="btn ghost small" data-act="delete-doc">${icon("trash")} Delete</button>
        </div>
      </div>
      ${d.error ? `<div class="feedback wrong">${esc(d.error)}</div>` : ""}
      ${this.folderChips("document", d.id, d.visible_to_students)}
      ${box(d.in_knowledge_base, "sparkles", d.in_knowledge_base ? "In the knowledge base" : "Not in the knowledge base",
        d.in_knowledge_base ? "The tutor and the other agents read, analyse and cite this document."
          : "The agents ignore it: no answers, citations, drafts or style learned from it. Practice tasks from an old exam still work.",
        "toggle-kb", d.in_knowledge_base ? "Remove from knowledge base" : "Add to knowledge base")}
      ${box(d.visible_to_students, d.visible_to_students ? "eye" : "eyeOff", d.visible_to_students ? "Visible to students" : "Hidden from students",
        d.visible_to_students ? (inShared ? "Students find it in Exam practice and can open cited pages." : "Students can open cited pages. To list it in Exam practice, put it in a shared folder.")
          : "Students cannot open it, and its practice tasks are hidden. The agents may still use it if it is in the knowledge base.",
        "toggle-visible", d.visible_to_students ? "Hide from students" : "Show to students")}
      <label class="check" style="margin:4px 0 12px"><input type="checkbox" data-act="toggle-homework" ${d.is_homework ? "checked" : ""}>
        Graded homework <span class="muted small">– the tutor only gives hints for it, never solutions</span></label>
      <h4 style="margin:10px 0 8px">Pages</h4>
      <div id="kb-pages" class="page-grid"><p class="small muted"><span class="spinner"></span> Loading…</p></div>`;
    try {
      const detail = await api(`/documents/${d.id}`);
      if (!this.view || this.view.type !== "document" || this.view.id !== d.id) return;
      document.getElementById("kb-pages").innerHTML = detail.pages.map((p) => `
        <figure class="page-thumb">
          ${detail.renderable ? `<img loading="lazy" src="${API_BASE}/documents/${d.id}/pages/${p.page}.png?token=${getToken()}" alt="Page ${p.page}">`
            : `<pre class="page-text">${esc(p.text)}</pre>`}
          <figcaption class="small muted">Page ${p.page} · ${esc(p.heading)}</figcaption>
        </figure>`).join("") || `<p class="small muted">No pages extracted.</p>`;
    } catch (e) { document.getElementById("kb-pages").innerHTML = `<p class="small muted">${esc(e.message)}</p>`; }
  },

  // --- actions ---------------------------------------------------------------------------------------------

  async onMainClick(ev) {
    if (this.view && this.view.type === "material") return; // the review editor handles its own buttons
    const b = ev.target.closest("[data-act], [data-goto], [data-remove], [data-open-material], [data-open-doc]");
    if (!b || b.disabled) return;
    if (b.dataset.openMaterial) { Review.open(Number(b.dataset.openMaterial)); return; }
    if (b.dataset.openDoc) { this.openDoc(Number(b.dataset.openDoc)); return; }
    if (b.dataset.goto) {
      this.toggle(this.view.id, true);
      this.sel = Number(b.dataset.goto);
      this.view = { type: "folder", id: this.sel };
      this.loadList();
      return;
    }
    const act = b.dataset.act;
    if (act === "gen-exam" || act === "gen-tutorial") { this.generate(b, act === "gen-exam" ? "exam" : "tutorial"); return; }
    if (act === "save-style") { this.saveStyle(b); return; }
    if (act === "toggle-homework") {
      const d = this.doc(this.view.id);
      await this.patchDoc(d, { is_homework: b.checked });
      return;
    }
    await withBusy(b, async () => {
      const f = this.view && this.view.type === "folder" ? this.folder(this.view.id) : null;
      const d = this.view && this.view.type === "document" ? this.doc(this.view.id) : null;
      if (b.dataset.remove && f) await Folders.removeItem(f.id, Number(b.dataset.remove));
      if (act === "new-sub") { await this.newFolder(f.id); return; }
      if (act === "folder-visibility") {
        await Folders.update(f.id, { visible: !f.visible });
        toast(f.visible ? "Folder hidden from students" : "Folder shared with students");
      }
      if (act === "rename") {
        const name = (prompt("New name", f.name) || "").trim();
        if (!name || name === f.name) return;
        await Folders.update(f.id, { name });
      }
      if (act === "delete-folder") {
        if (!confirm(`Delete "${f.name}" with all subfolders? Documents and materials stay in the knowledge base.`)) return;
        await Folders.remove(f.id);
        this.sel = f.parent_id || "all";
        this.view = f.parent_id ? { type: "folder", id: f.parent_id } : null;
      }
      if (act === "add-doc" || act === "add-material") {
        const sel = document.getElementById(act === "add-doc" ? "folder-add-doc" : "folder-add-material");
        if (!sel.value) { toast("Choose an entry first", "error"); return; }
        await Folders.addItem(f.id, act === "add-doc" ? "document" : "material", Number(sel.value));
      }
      if (act === "toggle-kb") {
        await this.patchDoc(d, { in_knowledge_base: !d.in_knowledge_base }, false);
        toast(d.in_knowledge_base ? "Removed from the knowledge base" : "Added to the knowledge base");
        if (d.kind === "slides" || d.kind === "script") this.course = { ...this.course, ...(await api(`/courses/${this.course.id}`)) };
        this.examTasks = null;
      }
      if (act === "toggle-visible") {
        await this.patchDoc(d, { visible_to_students: !d.visible_to_students }, false);
        toast(d.visible_to_students ? "Hidden from students" : "Visible to students");
      }
      if (act === "delete-doc") {
        if (!confirm(`Delete "${d.title}" for good? Its pages, practice tasks and student attempts go with it.`)) return;
        await api(`/documents/${d.id}`, { method: "DELETE" });
        this.view = typeof this.sel === "number" ? { type: "folder", id: this.sel } : null;
        this.examTasks = null;
        toast("Deleted");
      }
      await this.loadList();
    });
  },

  async patchDoc(d, body, reload = true) {
    try {
      await api(`/documents/${d.id}`, { method: "PATCH", body });
      if (reload) await this.loadList();
    } catch (e) { toast(e.message, "error"); }
  },

  async saveStyle(button) {
    const source = document.getElementById("style-source")?.value;
    const layout = document.getElementById("style-layout")?.value;
    await withBusy(button, async () => {
      this.styleConfig = await api(`/courses/${this.course.id}/slide-style`, {
        method: "PATCH",
        body: {
          source_document_id: source ? Number(source) : null,
          layout_index: layout === undefined || layout === "" ? null : Number(layout),
        },
      });
      this.course = { ...this.course, ...(await api(`/courses/${this.course.id}`)) };
      Review.course = this.course;
      this.styleDraftId = undefined;
      toast("Style source saved for future drafts");
      this.renderOverview();
    });
  },

  async fileInto(folderId, kind, refId) {
    try {
      await Folders.addItem(folderId, kind, refId);
      toast("Added to the folder");
      await this.loadList();
      if (kind === "material" && Review.current) Review.render();
    } catch (e) { toast(e.message, "error"); }
  },

  async newFolder(parentId) {
    const name = (prompt(parentId ? "Name of the subfolder" : "Name of the new folder") || "").trim();
    if (!name) return;
    try {
      const f = await Folders.create(this.course.id, { name, parent_id: parentId, scope: "course" });
      if (parentId) this.toggle(parentId, true);
      this.sel = f.id;
      this.view = { type: "folder", id: f.id };
      Review.current = null;
      toast("Folder created – hidden from students until you share it");
      await this.loadList();
    } catch (e) { toast(e.message, "error"); }
  },

  async upload(form, button) {
    const file = document.getElementById("kb-file").files[0];
    if (!file) return;
    const folderId = Number(form.dataset.folder) || Number((document.getElementById("kb-folder") || {}).value) || null;
    const data = new FormData();
    data.append("file", file);
    data.append("title", document.getElementById("kb-title").value.trim());
    data.append("kind", document.getElementById("kb-kind").value);
    const lecture = document.getElementById("kb-lecture").value;
    if (lecture) data.append("lecture_number", lecture);
    data.append("is_homework", document.getElementById("kb-homework").checked);
    data.append("in_knowledge_base", document.getElementById("kb-in-kb").checked);
    data.append("visible_to_students", document.getElementById("kb-visible").checked);
    await withBusy(button, async () => {
      const r = folderId
        ? await api(`/practice-folders/${folderId}/upload`, { method: "POST", form: data })
        : await api(`/courses/${this.course.id}/documents`, { method: "POST", form: data });
      const ok = r.status === "ready";
      toast(ok ? "Uploaded and processed" : `Stored, but processing failed: ${r.error || r.status}`, ok ? "info" : "error");
      this.course = { ...this.course, ...(await api(`/courses/${this.course.id}`)) };
      Review.course = this.course;
      this.examTasks = null;
      await this.loadList();
    });
  },

  async afterGenerate(m, label) {
    if (typeof this.sel === "number") await Folders.addItem(this.sel, "material", m.id).catch(() => {});
    toast(`${label} drafted – please review`);
    Review.open(m.id);
  },

  async generate(button, kind) {
    await withBusy(button, async () => {
      const m = await api(`/courses/${this.course.id}/materials/${kind}`, { method: "POST", body: kind === "exam" ? {} : undefined });
      await this.afterGenerate(m, kind === "exam" ? "Mock exam" : "Tutorial sheet");
    });
  },

  async variants(button) {
    const chunk = Number(document.getElementById("variant-task").value);
    if (!chunk) { toast("No task to vary", "error"); return; }
    await withBusy(button, async () => {
      const m = await api(`/courses/${this.course.id}/materials/variants`, { method: "POST", body: { chunk_id: chunk, count: 3 } });
      await this.afterGenerate(m, "Variants");
    });
  },
};
