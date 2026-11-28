// AI tutor chat list, like ChatGPT and Claude: search, folders (drag chats in), pinned chats, date groups,
// per-chat menu (rename, pin, move, archive, export, delete), archived view, keyboard shortcuts.
// Messages and sending live in tutor.js; this module calls Tutor.open / Tutor.newChat.
const ChatList = {
  chats: [],
  archived: [],
  folders: [],
  open: {}, // folder id -> expanded
  view: "list", // list | archived | search
  query: "",
  results: [],
  menuFor: null,

  base() { return `/courses/${Tutor.courseId}/tutor`; },
  el(id) { return document.getElementById(id); },

  init() {
    try { this.open = JSON.parse(localStorage.getItem("tutor.folders.open") || "{}"); } catch { this.open = {}; }
    this.el("tchats-list").addEventListener("click", (ev) => this.onClick(ev));
    this.el("tchats-list").addEventListener("keydown", (ev) => this.onKey(ev));
    this.el("tchat-newfolder").addEventListener("click", () => this.newFolder());
    this.el("tchats-archived").addEventListener("click", () => this.showArchived(this.view !== "archived"));
    this.el("tchat-head-menu").addEventListener("click", (ev) => { ev.stopPropagation(); this.menu(Tutor.session, ev.currentTarget, true); });
    this.el("tchat-title").addEventListener("dblclick", () => this.renameInline(Tutor.session, this.el("tchat-title")));
    const search = this.el("tchats-search");
    let t;
    search.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => this.search(search.value), 220); });
    search.addEventListener("keydown", (ev) => { if (ev.key === "Escape") { search.value = ""; this.search(""); search.blur(); } });
    this.setupDrag();
    document.addEventListener("click", (ev) => { if (!ev.target.closest("#tmenu")) this.closeMenu(); });
    document.addEventListener("keydown", (ev) => this.shortcuts(ev));
  },

  // --- data -----------------------------------------------------------------------------------------------
  async load() {
    const [chats, folders] = await Promise.all([api(`${this.base()}/sessions`), api(`${this.base()}/folders`)]);
    this.chats = chats;
    this.folders = folders;
    if (this.view === "archived") this.archived = await api(`${this.base()}/sessions?archived=true`);
    Tutor.chats = this.chats;
    this.render();
  },

  find(id) { return [...this.chats, ...this.archived, ...this.results].find((c) => c.id === id); },

  async patch(id, body) {
    try {
      await api(`${this.base()}/sessions/${encodeURIComponent(id)}`, { method: "PATCH", body });
      await this.load();
      Tutor.refreshTitle();
    } catch (e) { toast(e.message, "error"); }
  },

  // --- rendering ---------------------------------------------------------------------------------------------
  item(c) {
    return `<div class="tchat ${c.id === Tutor.session ? "active" : ""}" data-chat="${esc(c.id)}" draggable="true" tabindex="0" role="button" title="${esc(c.title)}">
      ${c.pinned ? `<svg class="icon tpin" viewBox="0 0 24 24" aria-label="Pinned"><path d="M12 17v5M9 3h6l-1 6 4 4H6l4-4z"/></svg>` : ""}
      <span class="tchat-name">${esc(c.title)}</span>
      ${c.snippet ? `<span class="tchat-snip">${esc(c.snippet)}</span>` : ""}
      <button type="button" class="tchat-more" data-more="${esc(c.id)}" aria-label="Chat options" title="Options">⋯</button></div>`;
  },

  render() {
    const list = this.el("tchats-list");
    this.el("tchats-archived").textContent = this.view === "archived" ? "← Back to chats" : "Archived chats";
    if (this.view === "search") {
      list.innerHTML = `<div class="tchats-group">Results for “${esc(this.query)}”</div>` +
        (this.results.length ? this.results.map((c) => this.item(c)).join("") : `<p class="tchats-empty">No chat contains this.</p>`);
      return;
    }
    if (this.view === "archived") {
      list.innerHTML = `<div class="tchats-group">Archived chats</div>` +
        (this.archived.length ? this.archived.map((c) => this.item(c)).join("") : `<p class="tchats-empty">Nothing archived.</p>`);
      return;
    }
    const inFolder = (f) => this.chats.filter((c) => c.folder_id === f.id);
    const folders = this.folders.map((f) => {
      const chats = inFolder(f);
      const isOpen = this.open[f.id] !== false;
      return `<div class="tfolder" data-folder="${f.id}">
        <div class="tfolder-row" data-toggle="${f.id}" tabindex="0" role="button" aria-expanded="${isOpen}">
          <svg class="icon tcaret ${isOpen ? "open" : ""}" viewBox="0 0 24 24"><path d="m9 6 6 6-6 6"/></svg>
          <svg class="icon" viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>
          <span class="tchat-name">${esc(f.name)}</span><span class="tcount">${chats.length || ""}</span>
          <button type="button" class="tchat-more" data-fmore="${f.id}" aria-label="Folder options" title="Options">⋯</button>
        </div>
        ${isOpen ? `<div class="tfolder-chats">${chats.map((c) => this.item(c)).join("") || `<p class="tchats-empty small">Drag chats here</p>`}</div>` : ""}
      </div>`;
    }).join("");
    const loose = this.chats.filter((c) => !c.folder_id);
    const pinned = loose.filter((c) => c.pinned);
    const rest = loose.filter((c) => !c.pinned);
    const day = 864e5, now = Date.now();
    const group = (iso) => {
      const age = now - new Date(iso).getTime();
      return age < day ? "Today" : age < 2 * day ? "Yesterday" : age < 7 * day ? "Previous 7 days" : age < 30 * day ? "Previous 30 days" : "Older";
    };
    let current = "";
    const dated = rest.map((c) => {
      const g = group(c.updated_at);
      const head = g !== current ? `<div class="tchats-group">${g}</div>` : "";
      current = g;
      return head + this.item(c);
    }).join("");
    list.innerHTML =
      (this.folders.length ? `<div class="tchats-group">Folders</div>${folders}` : "") +
      (pinned.length ? `<div class="tchats-group">Pinned</div>${pinned.map((c) => this.item(c)).join("")}` : "") +
      `<div class="tloose" data-drop-loose>${dated || (!pinned.length && !this.folders.length ? `<p class="tchats-empty">Your chats will appear here.</p>` : "")}</div>`;
  },

  // --- clicks and keys ----------------------------------------------------------------------------------------
  onClick(ev) {
    const more = ev.target.closest("[data-more]");
    if (more) { ev.stopPropagation(); this.menu(more.dataset.more, more); return; }
    const fmore = ev.target.closest("[data-fmore]");
    if (fmore) { ev.stopPropagation(); this.folderMenu(Number(fmore.dataset.fmore), fmore); return; }
    const toggle = ev.target.closest("[data-toggle]");
    if (toggle) { this.toggleFolder(Number(toggle.dataset.toggle)); return; }
    const chat = ev.target.closest("[data-chat]");
    if (chat && !chat.querySelector("input")) Tutor.open(chat.dataset.chat);
  },

  onKey(ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    if (ev.target.matches("[data-chat], [data-toggle]")) { ev.preventDefault(); ev.target.click(); }
  },

  toggleFolder(id) {
    this.open[id] = this.open[id] === false;
    try { localStorage.setItem("tutor.folders.open", JSON.stringify(this.open)); } catch { /* ignore */ }
    this.render();
  },

  shortcuts(ev) {
    if (typeof Router !== "undefined" && Router.current !== "chat") return;
    const mod = ev.metaKey || ev.ctrlKey;
    if (ev.key === "Escape") this.closeMenu();
    if (mod && ev.key.toLowerCase() === "k") { ev.preventDefault(); Tutor.setCollapsed(false, false); this.el("tchats-search").focus(); }
    if (mod && ev.shiftKey && ev.key.toLowerCase() === "o") { ev.preventDefault(); Tutor.newChat(); }
  },

  // --- menus --------------------------------------------------------------------------------------------------
  closeMenu() { this.el("tmenu")?.remove(); this.menuFor = null; },

  popup(anchor, html, onAct) {
    this.closeMenu();
    const menu = document.createElement("div");
    menu.id = "tmenu";
    menu.className = "tmenu";
    menu.setAttribute("role", "menu");
    menu.innerHTML = html;
    document.body.appendChild(menu);
    const r = anchor.getBoundingClientRect();
    const w = menu.offsetWidth, h = menu.offsetHeight;
    menu.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.left))}px`;
    menu.style.top = `${r.bottom + h + 8 > window.innerHeight ? Math.max(8, r.top - h - 4) : r.bottom + 4}px`;
    menu.addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-act]");
      if (!b) return;
      ev.stopPropagation();
      this.closeMenu();
      onAct(b.dataset.act, b.dataset.arg);
    });
    menu.querySelector("button")?.focus();
  },

  menu(id, anchor, fromHeader = false) {
    const c = this.find(id);
    if (!c) { if (fromHeader) toast("Send a first message to save this chat"); return; }
    const icon = (d) => `<svg class="icon" viewBox="0 0 24 24">${d}</svg>`;
    const folders = this.folders.filter((f) => f.id !== c.folder_id)
      .map((f) => `<button type="button" data-act="move" data-arg="${f.id}">${icon('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>')}${esc(f.name)}</button>`).join("");
    this.popup(anchor, `
      <button type="button" data-act="rename">${icon('<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>')}Rename</button>
      ${c.archived ? "" : `<button type="button" data-act="pin">${icon('<path d="M12 17v5M9 3h6l-1 6 4 4H6l4-4z"/>')}${c.pinned ? "Unpin" : "Pin"}</button>`}
      <div class="tmenu-label">Move to folder</div>
      ${folders}
      ${c.folder_id ? `<button type="button" data-act="unfile">${icon('<path d="M3 12h18"/>')}Remove from folder</button>` : ""}
      <button type="button" data-act="newfolder">${icon('<path d="M12 5v14M5 12h14"/>')}New folder…</button>
      <hr>
      <button type="button" data-act="export">${icon('<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>')}Export as Markdown</button>
      <button type="button" data-act="archive">${icon('<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M10 13h4"/>')}${c.archived ? "Unarchive" : "Archive"}</button>
      <button type="button" data-act="delete" class="danger">${icon('<path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/>')}Delete</button>`,
    (act, arg) => this.act(act, c, arg, fromHeader));
  },

  async act(act, c, arg, fromHeader) {
    if (act === "rename") {
      const target = fromHeader ? this.el("tchat-title") : this.el("tchats-list").querySelector(`[data-chat="${CSS.escape(c.id)}"] .tchat-name`);
      return this.renameInline(c.id, target || this.el("tchat-title"));
    }
    if (act === "pin") return this.patch(c.id, { pinned: !c.pinned });
    if (act === "move") return this.patch(c.id, { folder_id: Number(arg) });
    if (act === "unfile") return this.patch(c.id, { clear_folder: true });
    if (act === "newfolder") { const f = await this.newFolder(); if (f) await this.patch(c.id, { folder_id: f.id }); return; }
    if (act === "archive") {
      await this.patch(c.id, { archived: !c.archived });
      toast(c.archived ? "Chat restored" : "Chat archived – find it under Archived chats");
      if (!c.archived && c.id === Tutor.session) Tutor.newChat();
      return;
    }
    if (act === "export") return this.exportChat(c);
    if (act === "delete") return this.deleteChat(c);
  },

  folderMenu(id, anchor) {
    const f = this.folders.find((x) => x.id === id);
    if (!f) return;
    this.popup(anchor, `
      <button type="button" data-act="rename">Rename folder</button>
      <button type="button" data-act="newchat">New chat in this folder</button>
      <hr>
      <button type="button" data-act="delete">Delete folder, keep chats</button>
      <button type="button" data-act="deleteall" class="danger">Delete folder and its chats</button>`,
    async (act) => {
      if (act === "rename") {
        const name = prompt("Folder name", f.name);
        if (name && name.trim()) {
          await api(`${this.base()}/folders/${f.id}`, { method: "PATCH", body: { name: name.trim() } }).catch((e) => toast(e.message, "error"));
          this.load();
        }
      }
      if (act === "newchat") { Tutor.newChat(); Tutor.pendingFolder = f.id; }
      if (act === "delete" || act === "deleteall") {
        const all = act === "deleteall";
        if (!confirm(all ? `Delete “${f.name}” and all chats in it? This cannot be undone.` : `Delete the folder “${f.name}”? Its chats stay in your list.`)) return;
        await api(`${this.base()}/folders/${f.id}?with_chats=${all}`, { method: "DELETE" }).catch((e) => toast(e.message, "error"));
        await this.load();
        if (all && !this.find(Tutor.session)) Tutor.newChat();
      }
    });
  },

  async newFolder() {
    const name = prompt("New folder", "New folder");
    if (!name || !name.trim()) return null;
    try {
      const f = await api(`${this.base()}/folders`, { method: "POST", body: { name: name.trim() } });
      this.open[f.id] = true;
      await this.load();
      return f;
    } catch (e) { toast(e.message, "error"); return null; }
  },

  renameInline(id, target) {
    const c = this.find(id);
    if (!c || !target) { toast("Send a first message to save this chat"); return; }
    const input = document.createElement("input");
    input.className = "trename";
    input.value = c.title;
    input.maxLength = 120;
    input.setAttribute("aria-label", "Chat title");
    const old = target.innerHTML;
    target.innerHTML = "";
    target.appendChild(input);
    input.focus();
    input.select();
    let done = false;
    const finish = async (save) => {
      if (done) return;
      done = true;
      const title = input.value.trim();
      target.innerHTML = old;
      if (save && title && title !== c.title) await this.patch(id, { title });
    };
    input.addEventListener("keydown", (ev) => {
      ev.stopPropagation();
      if (ev.key === "Enter") finish(true);
      if (ev.key === "Escape") finish(false);
    });
    input.addEventListener("blur", () => finish(true));
    input.addEventListener("click", (ev) => ev.stopPropagation());
  },

  async deleteChat(c) {
    if (!confirm(`Delete “${c.title}”? This cannot be undone.`)) return;
    try {
      await api(`${this.base()}/sessions/${encodeURIComponent(c.id)}`, { method: "DELETE" });
      await this.load();
      if (c.id === Tutor.session) { if (this.chats[0]) Tutor.open(this.chats[0].id); else Tutor.newChat(); }
    } catch (e) { toast(e.message, "error"); }
  },

  async exportChat(c) {
    try {
      const msgs = await api(`${this.base()}/history?session=${encodeURIComponent(c.id)}`);
      const lines = [`# ${c.title}`, "", `_Exported from LernLoop, ${new Date().toLocaleString()}_`, ""];
      for (const m of msgs) {
        lines.push(m.role === "user" ? `**You:** ${m.content}` : `**Delia:** ${m.content}`);
        if (m.sources?.length) lines.push("", `Sources: ${m.sources.map((s) => s.label).join(", ")}`);
        lines.push("");
      }
      const url = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/markdown" }));
      Object.assign(document.createElement("a"), { href: url, download: `${c.title.replace(/[^\w\- ]+/g, "").trim() || "chat"}.md` }).click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { toast(e.message, "error"); }
  },

  async showArchived(on) {
    this.view = on ? "archived" : "list";
    this.el("tchats-search").value = "";
    if (on) this.archived = await api(`${this.base()}/sessions?archived=true`);
    this.render();
  },

  async search(q) {
    this.query = q.trim();
    if (this.query.length < 2) { this.view = "list"; this.results = []; this.render(); return; }
    this.view = "search";
    try { this.results = await api(`${this.base()}/search-chats?q=${encodeURIComponent(this.query)}`); }
    catch { this.results = []; }
    this.render();
  },

  // --- drag a chat onto a folder (or back to the list) -----------------------------------------------------------
  setupDrag() {
    const list = this.el("tchats-list");
    let dragged = null;
    list.addEventListener("dragstart", (ev) => {
      const item = ev.target.closest("[data-chat]");
      if (!item) return;
      dragged = item.dataset.chat;
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", dragged);
      item.classList.add("dragging");
    });
    list.addEventListener("dragend", () => { dragged = null; list.querySelectorAll(".dragging, .drop-on").forEach((x) => x.classList.remove("dragging", "drop-on")); });
    list.addEventListener("dragover", (ev) => {
      if (!dragged) return;
      const target = ev.target.closest("[data-folder], [data-drop-loose]");
      list.querySelectorAll(".drop-on").forEach((x) => x !== target && x.classList.remove("drop-on"));
      if (target) { ev.preventDefault(); target.classList.add("drop-on"); }
    });
    list.addEventListener("drop", (ev) => {
      if (!dragged) return;
      ev.preventDefault();
      const folder = ev.target.closest("[data-folder]");
      const c = this.find(dragged);
      if (folder && c && c.folder_id !== Number(folder.dataset.folder)) this.patch(dragged, { folder_id: Number(folder.dataset.folder) });
      else if (!folder && ev.target.closest("[data-drop-loose]") && c?.folder_id) this.patch(dragged, { clear_folder: true });
    });
  },
};
