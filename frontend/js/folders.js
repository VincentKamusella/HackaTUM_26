// Exam practice folders, shared by the student and the lecturer page: API calls and the nested tree.
Object.assign(ICONS, {
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  file: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  eyeOff: '<path d="M3 3l18 18"/><path d="M10.6 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.2 4.2M6.6 6.6A17 17 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  upload: '<path d="M12 15V3"/><path d="m7 8 5-5 5 5"/><path d="M5 15v4a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-4"/>',
  trash: '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M6 6l1 14h10l1-14"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
});

const Folders = {
  load: (courseId) => api(`/courses/${courseId}/practice-folders`),
  create: (courseId, body) => api(`/courses/${courseId}/practice-folders`, { method: "POST", body }),
  update: (id, body) => api(`/practice-folders/${id}`, { method: "PATCH", body }),
  remove: (id) => api(`/practice-folders/${id}`, { method: "DELETE" }),
  addItem: (id, kind, refId) => api(`/practice-folders/${id}/items`, { method: "POST", body: { kind, ref_id: refId } }),
  removeItem: (id, itemId) => api(`/practice-folders/${id}/items/${itemId}`, { method: "DELETE" }),
  upload(id, file, { title = "", kind } = {}) {
    const form = new FormData();
    form.append("file", file);
    form.append("title", title);
    if (kind) form.append("kind", kind);
    return api(`/practice-folders/${id}/upload`, { method: "POST", form });
  },
  fileUrl: (fileId) => `${API_BASE}/student-files/${fileId}/file?token=${encodeURIComponent(getToken() || "")}`,

  // Expanded folders survive reloads per page.
  openSet(key) {
    let ids = [];
    try { ids = JSON.parse(localStorage.getItem(key) || "[]"); } catch { /* ignore */ }
    const set = new Set(ids);
    set.save = () => { try { localStorage.setItem(key, JSON.stringify([...set])); } catch { /* ignore */ } };
    return set;
  },

  children(folders, parentId) {
    return folders.filter((f) => (f.parent_id ?? null) === parentId);
  },

  // All folders below (and including) id: for "count everything inside".
  descendants(folders, id) {
    const out = [id];
    for (let i = 0; i < out.length; i++) folders.forEach((f) => { if (f.parent_id === out[i]) out.push(f.id); });
    return out;
  },

  path(folders, id) {
    const out = [];
    let f = folders.find((x) => x.id === id);
    while (f && out.length < 50) { out.unshift(f); f = folders.find((x) => x.id === f.parent_id); }
    return out;
  },

  // Nested tree. opts: { open:Set, selected, meta(f) -> html at the row end, inner(f) -> html under the subfolders }
  tree(folders, opts, parentId = null, depth = 0) {
    return this.children(folders, parentId).map((f) => {
      const kids = this.children(folders, f.id);
      const inner = opts.inner ? opts.inner(f) : "";
      const expandable = kids.length || inner;
      const isOpen = opts.open.has(f.id);
      return `
        <div class="ftree-node" data-fnode="${f.id}">
          <div class="ftree-row ${opts.selected === f.id ? "active" : ""} ${f.shown === false ? "is-hidden" : ""}"
               style="--depth:${depth}" data-folder="${f.id}" role="button" tabindex="0" aria-expanded="${isOpen}">
            <span class="ftree-chevron ${expandable ? "" : "invisible"} ${isOpen ? "open" : ""}" data-ftoggle="${f.id}">${icon("chevron")}</span>
            ${icon("folder", "icon ftree-icon")}
            <span class="ftree-name">${esc(f.name)}</span>
            ${opts.meta ? opts.meta(f) : ""}
          </div>
          ${isOpen ? `<div class="ftree-kids">${this.tree(folders, opts, f.id, depth + 1)}${inner ? `<div class="ftree-inner" style="--depth:${depth + 1}">${inner}</div>` : ""}</div>` : ""}
        </div>`;
    }).join("");
  },

  // <option>s for a folder picker, indented by depth.
  options(folders, { exclude = [], selected = null } = {}, parentId = null, depth = 0) {
    return this.children(folders, parentId).filter((f) => !exclude.includes(f.id)).map((f) =>
      `<option value="${f.id}" ${selected === f.id ? "selected" : ""}>${"  ".repeat(depth)}${depth ? "└ " : ""}${esc(f.name)}</option>` +
      this.options(folders, { exclude, selected }, f.id, depth + 1)).join("");
  },
};
