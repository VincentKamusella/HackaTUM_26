// Real exam practice: tasks from the old exam, per-subtask answers, feedback, hints and readiness.
const VERDICT_LABELS = { correct: "Correct", partial: "Partly correct", wrong: "Not yet" };
const TOPIC_STATUS_LABELS = { ready: "Ready", shaky: "Shaky", missing: "Missing", unknown: "Not practised" };

const Exam = {
  courseId: null,
  course: null,
  tasks: [],
  current: null,
  folders: { course: [], mine: [] },
  expanded: null, // expanded folder ids
  view: null, // { type: "task" | "folder" | "file" | "material", id }

  samples: {},
  diagnosis: null,

  init(courseId, course) {
    this.courseId = courseId;
    this.course = course || null;
    this.expanded = Folders.openSet(`exam.folders.open.${courseId}`);
    api(`/courses/${courseId}/concept-map/samples`).then((s) => { this.samples = s; }).catch(() => {});
    document.getElementById("exam-tree").addEventListener("click", (ev) => this.onTreeClick(ev));
    document.getElementById("exam-tree").addEventListener("keydown", (ev) => {
      if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches("[data-folder]")) { ev.preventDefault(); ev.target.click(); }
    });
    document.getElementById("exam-main").addEventListener("click", (ev) => {
      if (this.view && this.view.type === "task") this.onClick(ev);
      else this.onPanelClick(ev);
    });
    document.getElementById("exam-main").addEventListener("change", (ev) => {
      if (ev.target.id === "folder-file" && ev.target.files.length) this.uploadFiles([...ev.target.files]);
    });
  },

  placeholder() {
    this.view = null;
    document.getElementById("exam-main").innerHTML =
      `<div class="card">${emptyState("Pick a task to practise", "Choose a task from a folder. You answer subtask by subtask and get feedback like in a real correction. Under My folders you keep your own files: only you see them.")}</div>`;
  },

  allFolders() { return [...this.folders.course, ...this.folders.mine]; },
  folder(id) { return this.allFolders().find((f) => f.id === id); },

  // Kept under its old name: the router and the focus page call it.
  async loadList() {
    const [folders, tasks] = await Promise.all([Folders.load(this.courseId), api(`/courses/${this.courseId}/exam-practice`)]);
    this.folders = folders;
    this.tasks = tasks;
    this.renderTree();
    if (!this.view) this.placeholder();
    else if (this.view.type === "folder" && this.folder(this.view.id)) this.renderFolder();
    else if (this.view.type === "folder") this.placeholder();
  },

  renderTree() {
    const selected = this.view && this.view.type === "folder" ? this.view.id : null;
    const course = this.folders.course;
    const mine = this.folders.mine;
    document.getElementById("exam-tree").innerHTML = `
      <div class="ftree-section"><span>Course</span></div>
      <div class="ftree">${course.length
        ? Folders.tree(course, { open: this.expanded, selected, meta: (f) => this.countBadge(course, f), inner: (f) => this.courseItems(f) })
        : `<p class="ftree-empty">Your lecturer has not shared any folders yet.</p>`}</div>
      <div class="ftree-section"><span>My folders</span>
        <button class="btn ghost small" data-act="new-root" title="New private folder">${icon("plus")} New</button></div>
      <div class="ftree">${mine.length
        ? Folders.tree(mine, { open: this.expanded, selected, meta: (f) => this.countBadge(mine, f), inner: (f) => this.mineItems(f) })
        : `<p class="ftree-empty">Private folders for your own notes and solutions. Only you see them.</p>`}</div>`;
  },

  countBadge(folders, f) {
    const n = Folders.descendants(folders, f.id).reduce((s, id) => s + (folders.find((x) => x.id === id)?.items.length || 0), 0);
    return n ? `<span class="ftree-count">${n}</span>` : "";
  },

  taskItem(t) {
    const ready = t.readiness.score;
    const tone = ready === null ? "" : ready >= 0.75 ? "success" : ready >= 0.4 ? "warn" : "danger";
    const active = this.view && this.view.type === "task" && this.current && this.current.id === t.id;
    return `
      <button class="task-item ${active ? "active" : ""}" data-task="${t.id}">
        <div class="row between nowrap"><span class="title">Task ${t.number} · ${esc(t.title)}</span>
          <span class="badge">${t.points} pts</span></div>
        <div class="small muted">${plural(t.parts, "subtask")}${t.score !== null ? ` · your score ${t.score}/${t.points}` : ""}</div>
        <div class="meter ${tone}" title="Readiness"><span style="width:${ready === null ? 0 : Math.max(4, ready * 100)}%"></span></div>
      </button>`;
  },

  courseItems(f) {
    return f.items.map((it) => {
      if (it.kind === "document") {
        const tasks = this.tasks.filter((t) => t.document_id === it.ref_id);
        if (tasks.length) {
          return `<div class="ftree-doc">
            <button class="ftree-leaf" data-doc="${it.ref_id}" ${it.renderable ? "" : "disabled"} title="Open the original">${icon("file")}<span>${esc(it.title)}</span></button>
            ${tasks.map((t) => this.taskItem(t)).join("")}</div>`;
        }
        return `<button class="ftree-leaf" data-doc="${it.ref_id}" ${it.renderable ? "" : "disabled"}>${icon("file")}<span>${esc(it.title)}</span>
          ${it.status !== "ready" ? `<span class="badge">${esc(it.status)}</span>` : ""}</button>`;
      }
      if (it.kind === "material") {
        const active = this.view && this.view.type === "material" && this.view.id === it.ref_id;
        return `<button class="ftree-leaf ${active ? "active" : ""}" data-material="${it.ref_id}">${icon("materials")}<span>${esc(it.title)}</span>
          <span class="badge primary">${esc(KIND_NAMES[it.material_kind] || it.material_kind)}</span></button>`;
      }
      return "";
    }).join("");
  },

  mineItems(f) {
    return f.items.filter((it) => it.kind === "file").map((it) => {
      const active = this.view && this.view.type === "file" && this.view.id === it.ref_id;
      return `<button class="ftree-leaf ${active ? "active" : ""}" data-file="${it.ref_id}" data-folder-of="${f.id}">${icon("file")}<span>${esc(it.title)}</span></button>`;
    }).join("");
  },

  toggle(id, force) {
    const open = force ?? !this.expanded.has(id);
    if (open) this.expanded.add(id); else this.expanded.delete(id);
    this.expanded.save();
  },

  onTreeClick(ev) {
    const b = ev.target.closest("[data-act], [data-ftoggle], [data-task], [data-doc], [data-material], [data-file], [data-folder]");
    if (!b || b.disabled) return;
    if (b.dataset.act === "new-root") { this.newFolder(null); return; }
    if (b.dataset.ftoggle) { ev.stopPropagation(); this.toggle(Number(b.dataset.ftoggle)); this.renderTree(); return; }
    if (b.dataset.task) { this.open(Number(b.dataset.task)); return; }
    if (b.dataset.doc) { openSource(Number(b.dataset.doc), 1); return; }
    if (b.dataset.material) { this.openMaterial(Number(b.dataset.material)); return; }
    if (b.dataset.file) { this.openFile(Number(b.dataset.file), Number(b.dataset.folderOf)); return; }
    if (b.dataset.folder) {
      const id = Number(b.dataset.folder);
      const already = this.view && this.view.type === "folder" && this.view.id === id;
      this.toggle(id, already ? !this.expanded.has(id) : true);
      this.view = { type: "folder", id };
      this.renderTree();
      this.renderFolder();
    }
  },

  // --- folder panel (right side) ---------------------------------------------------------------------------

  renderFolder() {
    const f = this.folder(this.view.id);
    const own = this.folders.mine.includes(f);
    const list = own ? this.folders.mine : this.folders.course;
    const crumbs = Folders.path(list, f.id).map((p) => esc(p.name)).join(' <span class="sep">/</span> ');
    const subs = Folders.children(list, f.id);
    const files = f.items.filter((it) => it.kind === "file");
    document.getElementById("exam-main").innerHTML = `
      <div class="card folder-panel">
        <div class="card-head">
          <div><div class="small muted">${own ? `${icon("lock")} My folders – only you see this` : "Course folder from your lecturer"}</div>
            <h2 style="margin:2px 0 0">${crumbs}</h2></div>
          ${own ? `<div class="row">
            <label class="btn small">${icon("upload")} Upload<input type="file" id="folder-file" multiple hidden
              accept="application/pdf,image/png,image/jpeg,image/webp,text/plain,.md"></label>
            <button class="btn secondary small" data-act="new-sub">${icon("folder")} Subfolder</button>
            <button class="btn ghost small" data-act="rename">${icon("edit")} Rename</button>
            <button class="btn ghost small" data-act="delete">${icon("trash")} Delete</button></div>` : ""}
        </div>
        ${subs.length ? `<div class="folder-grid">${subs.map((s) => `
          <button class="folder-tile" data-goto="${s.id}">${icon("folder")}<span>${esc(s.name)}</span></button>`).join("")}</div>` : ""}
        ${own ? (files.length ? `<ul class="folder-files">${files.map((it) => `
          <li><button class="ftree-leaf" data-file="${it.ref_id}">${icon("file")}<span>${esc(it.title)}</span>
            <span class="small muted">${esc(it.filename)}</span></button>
            <button class="btn ghost small icon-only" data-remove="${it.id}" title="Delete file" aria-label="Delete ${esc(it.title)}">${icon("trash")}</button></li>`).join("")}</ul>`
          : `<div class="dropzone" data-act="pick">${icon("upload")}<div>Drop your notes, solutions or photos here, or click to upload.</div>
              <div class="small muted">PDF, images, text · only you can open them</div></div>`)
        : (f.items.length || subs.length ? `<p class="small muted">Open a task or file on the left.</p>` : `<p class="empty">This folder is empty.</p>`)}
      </div>`;
    if (own) this.bindDrop();
  },

  bindDrop() {
    const card = document.querySelector("#exam-main .folder-panel");
    card.addEventListener("dragover", (ev) => { ev.preventDefault(); card.classList.add("dragging"); });
    card.addEventListener("dragleave", () => card.classList.remove("dragging"));
    card.addEventListener("drop", (ev) => {
      ev.preventDefault();
      card.classList.remove("dragging");
      if (ev.dataTransfer.files.length) this.uploadFiles([...ev.dataTransfer.files]);
    });
  },

  async uploadFiles(files) {
    const id = this.view.id;
    try {
      for (const file of files) await Folders.upload(id, file);
      toast(files.length === 1 ? "File saved" : `${files.length} files saved`);
    } catch (e) { toast(e.message, "error"); }
    this.toggle(id, true);
    await this.loadList();
  },

  async newFolder(parentId) {
    const name = (prompt(parentId ? "Name of the subfolder" : "Name of the new folder") || "").trim();
    if (!name) return;
    try {
      const f = await Folders.create(this.courseId, { name, parent_id: parentId, scope: "mine" });
      if (parentId) this.toggle(parentId, true);
      this.view = { type: "folder", id: f.id };
      await this.loadList();
    } catch (e) { toast(e.message, "error"); }
  },

  async onPanelClick(ev) {
    const chip = ev.target.closest(".source-chip");
    if (chip) { openSource(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    const b = ev.target.closest("[data-act], [data-goto], [data-file], [data-remove]");
    if (!b || b.disabled) return;
    const view = this.view || {};
    if (b.dataset.goto) {
      this.toggle(view.id, true);
      this.view = { type: "folder", id: Number(b.dataset.goto) };
      this.renderTree(); this.renderFolder();
      return;
    }
    if (b.dataset.file) { this.openFile(Number(b.dataset.file), view.id); return; }
    if (b.dataset.remove) {
      if (!confirm("Delete this file?")) return;
      await Folders.removeItem(view.id, Number(b.dataset.remove)).catch((e) => toast(e.message, "error"));
      await this.loadList();
      return;
    }
    const act = b.dataset.act;
    if (act === "pick") { document.getElementById("folder-file").click(); return; }
    if (act === "new-sub") { this.newFolder(view.id); return; }
    if (act === "back") { this.view = { type: "folder", id: Number(b.dataset.folder) }; this.renderTree(); this.renderFolder(); return; }
    if (act === "rename") {
      const f = this.folder(view.id);
      const name = (prompt("New name", f.name) || "").trim();
      if (!name || name === f.name) return;
      await Folders.update(f.id, { name }).catch((e) => toast(e.message, "error"));
      await this.loadList();
      return;
    }
    if (act === "delete") {
      const f = this.folder(view.id);
      if (!confirm(`Delete "${f.name}" with all subfolders and files?`)) return;
      await Folders.remove(f.id).catch((e) => toast(e.message, "error"));
      this.view = f.parent_id ? { type: "folder", id: f.parent_id } : null;
      await this.loadList();
      return;
    }
    if (act === "remove-file") {
      if (!confirm("Delete this file?")) return;
      await Folders.removeItem(Number(b.dataset.folder), Number(b.dataset.item)).catch((e) => toast(e.message, "error"));
      this.view = { type: "folder", id: Number(b.dataset.folder) };
      await this.loadList();
    }
  },

  // --- files and materials ---------------------------------------------------------------------------------

  async openFile(fileId, folderId) {
    const f = this.folder(folderId);
    const it = f && f.items.find((x) => x.kind === "file" && x.ref_id === fileId);
    if (!it) return;
    this.view = { type: "file", id: fileId };
    this.renderTree();
    const url = Folders.fileUrl(fileId);
    const body = it.mime === "application/pdf" ? `<iframe class="file-frame" src="${url}" title="${esc(it.title)}"></iframe>`
      : it.mime.startsWith("image/") ? `<img class="file-image" src="${url}" alt="${esc(it.title)}">`
      : `<pre class="file-text">Loading…</pre>`;
    document.getElementById("exam-main").innerHTML = `
      <div class="card">
        <div class="card-head">
          <div><div class="small muted">${icon("lock")} ${esc(f.name)}</div><h2 style="margin:2px 0 0">${esc(it.title)}</h2></div>
          <div class="row">
            <button class="btn ghost small" data-act="back" data-folder="${f.id}">← Folder</button>
            <a class="btn secondary small" href="${url}" target="_blank" rel="noopener">Open in new tab</a>
            <button class="btn ghost small" data-act="remove-file" data-folder="${f.id}" data-item="${it.id}">${icon("trash")} Delete</button>
          </div>
        </div>
        ${body}
      </div>`;
    if (!it.mime.startsWith("image/") && it.mime !== "application/pdf") {
      try {
        const res = await fetch(url);
        document.querySelector("#exam-main .file-text").textContent = await res.text();
      } catch { /* leave the placeholder */ }
    }
  },

  async openMaterial(id) {
    try {
      const m = await api(`/materials/${id}`);
      this.view = { type: "material", id };
      this.renderTree();
      const accent = ((this.course || {}).style_profile || {}).accent_color;
      document.getElementById("exam-main").innerHTML = `
        <div class="card">
          <div class="card-head"><h2 style="margin:0">${esc(m.title)}</h2>
            <span class="badge primary">${esc(KIND_NAMES[m.kind] || m.kind)}</span></div>
          <div class="material-card">${renderMaterialBody(m, accent, { showSolution: !["slide", "slides"].includes(m.kind) })}
            ${(m.sources || []).length ? `<p class="small muted" style="margin-top:8px">Sources: ${sourceChips(m.sources)}</p>` : ""}</div>
        </div>`;
    } catch (e) { toast(e.message, "error"); }
  },

  async open(id) {
    this.current = await api(`/exam-tasks/${id}`);
    this.view = { type: "task", id };
    this.diagnosis = null;
    // reveal the task in the tree
    const t = this.tasks.find((x) => x.id === id);
    const holder = t && this.folders.course.find((f) => f.items.some((it) => it.kind === "document" && it.ref_id === t.document_id));
    if (holder) Folders.path(this.folders.course, holder.id).forEach((p) => this.toggle(p.id, true));
    this.render();
    this.loadList();
  },

  render() {
    const t = this.current;
    const checked = t.parts.filter((p) => p.feedback).length;
    const r = t.readiness;
    const TONE = { ready: "understood", shaky: "practising", missing: "gap", unknown: "unexplored" };
    const el = document.getElementById("exam-main");
    el.innerHTML = `
      <article class="card task-card">
        <header class="task-head">
          <div class="task-meta"><span class="eyebrow">Old exam · ${t.points} points · ${plural(t.parts.length, "subtask")}</span>
            <button class="source-chip" data-doc="${t.source.document_id}" data-page="${t.source.page}">${icon("eye")}View original</button></div>
          <h2 class="display task-title">Task ${t.number}: ${esc(t.title)}</h2>
          <div class="task-progress" aria-label="${checked} of ${t.parts.length} subtasks checked">
            <div class="meter"><span style="width:${(100 * checked) / t.parts.length}%"></span></div>
            <span class="small muted">${checked} of ${t.parts.length} checked${checked ? ` · ${t.score} of ${t.points} points` : ""}</span>
          </div>
          ${r.topics.length ? `<div class="need-chips" aria-label="What this task needs">
            <span class="small muted">Needs</span>
            ${r.topics.map((topic) => `<button class="need-chip" data-doc="${topic.document_id}" data-page="${topic.page}"
                title="${esc([TOPIC_STATUS_LABELS[topic.status] || topic.status, topic.label, ...topic.problems].join(" · "))}">
                ${statusPill(TONE[topic.status] || "unexplored", topic.name)}</button>`).join("")}
            <button class="btn ghost small" data-act="open-map">${icon("map")}Map view</button>
          </div>` : ""}
        </header>
        ${t.preamble ? `<div class="given"><strong>Given:</strong> ${esc(t.preamble)}</div>` : ""}
        ${t.parts.map((p, i) => this.partHtml(p, t.parts[i + 1])).join("")}
        <div class="action-footer">
          <button class="btn" data-act="check-all">Check all answers</button>
          <span class="next">Feedback never reveals the official solution: unlock it per subtask after trying.</span>
        </div>
      </article>
      ${this.uploadHtml()}`;
  },

  // after feedback: exactly one next action
  nextAction(p, next) {
    const fb = p.feedback;
    if (!fb) return "";
    if (fb.verdict === "correct") {
      return next ? `<button class="btn small" data-act="goto" data-label="${next.label}">Continue with ${next.label})</button><span class="next">That holds.</span>`
        : `<button class="btn small" data-act="open-map">See it on your knowledge map</button><span class="next">Last subtask done.</span>`;
    }
    if (fb.gap) return `<button class="btn small" data-act="open-map">Practise the prerequisite</button><span class="next">It is on your knowledge map now.</span>`;
    if (p.hints_left) return `<button class="btn small" data-act="hint" data-label="${p.label}">Take hint ${p.hints.length + 1} of ${p.hints.length + p.hints_left}</button><span class="next">Then try again.</span>`;
    return `<button class="btn small" data-act="goto" data-label="${p.label}">Retry this subtask</button><span class="next">All hints used.</span>`;
  },

  uploadHtml() {
    const t = this.current, samples = this.samples[t.id] || [];
    return `
      <details class="card diag-card" style="margin-top:16px" ${this.diagnosis ? "open" : ""}>
        <summary class="card-head"><div><h3 style="margin:0">Solved it on paper? Upload your solution</h3>
          <div class="small muted">Delia finds the wrong step and follows it down the knowledge map to the skill that is actually missing.</div></div></summary>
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
      </details>`;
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

  partHtml(p, next) {
    const fb = p.feedback;
    const total = p.hints.length + p.hints_left;
    const pill = fb ? { correct: statusPill("understood", VERDICT_LABELS.correct), partial: statusPill("practising", VERDICT_LABELS.partial), wrong: statusPill("gap", VERDICT_LABELS.wrong) }[fb.verdict] : "";
    return `
      <section class="part" data-part="${p.label}">
        <div class="part-head">
          <div><span class="part-label">${p.label}</span>${esc(p.text)}</div>
          <span class="evidence-loc">${p.points} pts</span>
        </div>
        <textarea data-answer="${p.label}" aria-label="Your answer to ${p.label})" placeholder="Your answer – write down your steps like in the exam…">${esc(p.answer || "")}</textarea>
        ${fb ? `<div class="feedback ${fb.verdict}">
            <div class="row between">${pill}<strong class="mono small">${fb.achieved} / ${fb.points} pts</strong></div>
            <div>${esc(fb.feedback)}</div>
            ${fb.gap ? `<div class="small" style="margin-top:4px">Added to your focus: ${esc(fb.gap)}</div>` : ""}
          </div>` : ""}
        ${p.hints.length ? `<ol class="hints">${p.hints.map((h, i) => `<li class="hint"><span class="eyebrow">Hint ${i + 1} of ${total}</span> ${esc(h.replace(/^[^:]+:\s*/, ""))}</li>`).join("")}</ol>` : ""}
        ${p.solution ? `<div class="solution"><strong>Official solution:</strong> ${esc(p.solution)}</div>` : ""}
        ${fb ? `<div class="action-footer part-next">${this.nextAction(p, next)}</div>` : ""}
        <div class="row part-tools">
          <button class="btn secondary small" data-act="check" data-label="${p.label}">Check</button>
          <button class="btn ghost small" data-act="hint" data-label="${p.label}" ${p.hints_left ? "" : "disabled"}>${p.hints_left ? `Hint ${p.hints.length + 1} of ${total}` : "No hints left"}</button>
          <button class="btn ghost small" data-act="solution" data-label="${p.label}" ${p.solution || (!fb && p.hints_left) ? "disabled" : ""}
            title="Available after checking an answer or using all hints">Show official solution</button>
          ${typeof Voice !== "undefined" && Voice.canListen ? `<button class="btn ghost small mic" data-act="dictate" data-label="${p.label}">${icon("mic")}Dictate</button>` : ""}
        </div>
      </section>`;
  },

  answers(label) {
    const out = {};
    document.querySelectorAll("#exam-main [data-answer]").forEach((el) => {
      if ((!label || el.dataset.answer === label) && el.value.trim()) out[el.dataset.answer] = el.value;
    });
    return out;
  },

  async onClick(ev) {
    const chip = ev.target.closest(".source-chip, .need-chip");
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
    if (b.dataset.act === "open-map") { Router.show("map"); return; }
    if (b.dataset.act === "goto") {
      const area = document.querySelector(`#exam-main [data-answer="${label}"]`);
      area?.scrollIntoView({ block: "center", behavior: "smooth" });
      area?.focus({ preventScroll: true });
      return;
    }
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
