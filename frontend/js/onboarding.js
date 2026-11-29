// The start of an empty knowledge map: Delia asks once what the student can already do.
// The answers are ordinary self-ratings on the map (POST /concept-map/self-assessment). From then on the tutor
// reads the map before every answer and explains at that level (backend: services/learner_profile.py).
const Onboarding = {
  courseId: null,
  userId: null,
  data: null,
  picks: {}, // node id -> not_yet | partly | got_it
  filled: false, // the map has ratings: no need to look again
  LABELS: { not_yet: "No idea", partly: "Partly", got_it: "Got it" },

  init(courseId, userId) {
    this.courseId = courseId;
    this.userId = userId;
    document.getElementById("cmap-assess")?.addEventListener("click", () => this.open());
  },

  key() { return `delta:assess-later:${this.courseId}:${this.userId}`; },
  later() { try { return localStorage.getItem(this.key()) === "1"; } catch { return false; } },
  setLater(on) { try { on ? localStorage.setItem(this.key(), "1") : localStorage.removeItem(this.key()); } catch { /* private window */ } },

  async fetchMap() {
    this.data = await api(`/courses/${this.courseId}/concept-map`);
    return this.data;
  },
  // the published map only: no drafts, no proposals
  nodes() { return (this.data?.nodes || []).filter((n) => n.status === "confirmed" && n.approved !== false); },
  empty() { const nodes = this.nodes(); return nodes.length > 0 && nodes.every((n) => n.state === "unknown" && !n.self_rating); },

  // Delia asks in her speech bubble, once: only while the whole map is grey and the student has not said "Later".
  async offer() {
    if (!this.courseId || this.filled || this.later() || Tutor.mode === "study_pal") return;
    try { await this.fetchMap(); } catch { return; }
    if (!this.empty()) { this.filled = this.nodes().length > 0; return; }
    if (Tutor.checkData || document.getElementById("ob")) return;
    Tutor.bubble("Hey, your knowledge map is still empty. Tell me once what you can already do. Then I explain everything at your level.", [
      { label: "Tell Delia", primary: true, run: () => { Tutor.bubbleClose(); this.open(); } },
      { label: "Later", run: () => { this.setLater(true); Tutor.bubbleClose(); } },
    ]);
  },

  afterReset() { // the map is grey again: Delia asks again
    this.filled = false;
    this.setLater(false);
    this.offer();
  },

  async open() {
    if (document.getElementById("ob")) return;
    try { await this.fetchMap(); } catch (e) { toast(e.message, "error"); return; }
    const nodes = this.nodes();
    if (!nodes.length) { toast("This course has no knowledge map yet"); return; }
    this.picks = Object.fromEntries(nodes.filter((n) => n.self_rating).map((n) => [n.id, n.self_rating]));
    const el = document.createElement("div");
    el.id = "ob";
    el.className = "ob-overlay";
    el.innerHTML = `<div class="ob-card" role="dialog" aria-modal="true" aria-labelledby="ob-title">
        <div class="ob-head">
          <h3 id="ob-title">What can you already do?</h3>
          <p class="muted small">Your own estimate, per topic. Delia reads it before every answer: she builds on what you know and takes slowly what you don't. You can change it any time on your map.</p>
        </div>
        <div class="ob-words">
          <textarea id="ob-text" rows="2" maxlength="2000" placeholder="In your own words, e.g. “I am fine with the basics, but I never understood the last chapter”"></textarea>
          <button type="button" class="btn secondary small" id="ob-fill">Fill in for me</button>
        </div>
        <div class="ob-list" id="ob-list"></div>
        <div class="ob-foot">
          <span class="muted small" id="ob-count"></span>
          <button type="button" class="btn ghost" id="ob-skip">Skip for now</button>
          <button type="button" class="btn" id="ob-save">Save</button>
        </div>
      </div>`;
    document.body.appendChild(el);
    el.addEventListener("click", (ev) => {
      const pill = ev.target.closest("[data-rate]");
      if (pill) { this.pick(Number(pill.dataset.node), pill.dataset.rate); return; }
      if (ev.target.id === "ob-skip" || ev.target === el) { this.setLater(true); this.close(); return; }
      if (ev.target.id === "ob-save") withBusy(ev.target, () => this.save());
      if (ev.target.id === "ob-fill") withBusy(ev.target, () => this.fill());
    });
    el.addEventListener("keydown", (ev) => { if (ev.key === "Escape") this.close(); });
    this.renderList();
    document.getElementById("ob-text").focus();
  },

  close() { document.getElementById("ob")?.remove(); },

  // topics first, each with the concepts directly below it
  groups() {
    const nodes = this.nodes();
    const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
    const kids = {};
    const hasParent = new Set();
    this.data.edges.forEach(([p, c]) => { if (byId[p] && byId[c]) { (kids[p] ||= []).push(c); hasParent.add(c); } });
    return nodes.filter((n) => !hasParent.has(n.id)).map((t) => ({ topic: t, subs: (kids[t.id] || []).map((id) => byId[id]) }));
  },

  pills(n) {
    return `<span class="ob-pills" role="group" aria-label="${esc(n.title)}">${Object.entries(this.LABELS).map(([rate, label]) =>
      `<button type="button" class="ob-pill ${rate}${this.picks[n.id] === rate ? " on" : ""}" data-node="${n.id}" data-rate="${rate}" aria-pressed="${this.picks[n.id] === rate}">${label}</button>`).join("")}</span>`;
  },

  renderList() {
    document.getElementById("ob-list").innerHTML = this.groups().map(({ topic, subs }) => `
      <div class="ob-group">
        <div class="ob-row ob-topic"><span class="ob-name">${esc(topic.title)}</span>${this.pills(topic)}</div>
        ${subs.map((s) => `<div class="ob-row ob-sub"><span class="ob-name">${esc(s.title)}</span>${this.pills(s)}</div>`).join("")}
      </div>`).join("");
    const n = Object.keys(this.picks).length;
    document.getElementById("ob-count").textContent = n ? `${n} rated` : "Rate what you can. Leave the rest open.";
    document.getElementById("ob-save").disabled = !n;
  },

  // A rating on a topic fills in the concepts below it; each of them can still be changed on its own.
  pick(id, rate) {
    const off = this.picks[id] === rate;
    const group = this.groups().find((g) => g.topic.id === id);
    [id, ...(group ? group.subs.map((s) => s.id) : [])].forEach((i) => { if (off) delete this.picks[i]; else this.picks[i] = rate; });
    this.renderList();
  },

  // the student's own words -> a proposal in the list; nothing is saved before "Save"
  async fill() {
    const text = document.getElementById("ob-text").value.trim();
    if (!text) { toast("Write a sentence about what you know first"); return; }
    try {
      const r = await api(`/courses/${this.courseId}/concept-map/self-assessment/draft`, { method: "POST", body: { text } });
      if (!r.items.length) { toast("I could not match that to the map. Pick the topics below."); return; }
      // a topic takes the concepts below it along, like a click on it; what the student named itself wins
      const groups = this.groups();
      r.items.forEach((i) => { groups.find((g) => g.topic.id === i.node_id)?.subs.forEach((s) => { this.picks[s.id] = i.rating; }); });
      r.items.forEach((i) => { this.picks[i.node_id] = i.rating; });
      this.renderList();
      toast(`Filled in ${r.items.length} ${r.items.length === 1 ? "item" : "items"}. Check them, then save.`);
    } catch (e) { toast(e.message, "error"); }
  },

  async save() {
    const ratings = Object.entries(this.picks).map(([id, rating]) => ({ node_id: Number(id), rating }));
    if (!ratings.length) return;
    try {
      const r = await api(`/courses/${this.courseId}/concept-map/self-assessment`, { method: "POST", body: { ratings } });
      this.filled = true;
      this.close();
      if (typeof ConceptMap !== "undefined" && ConceptMap.data) { await ConceptMap.load(); ConceptMap.render(); }
      Tutor.bubble(esc(`Thanks! I build on the ${r.can_do} ${r.can_do === 1 ? "thing" : "things"} you can do and take the ${r.cannot_yet} you marked as "No idea" slowly. Your map keeps changing as we go, and so do my explanations.`), [
        { label: "Show my map", primary: true, run: () => { Tutor.bubbleClose(); Router.show("map"); } },
        { label: "OK", run: () => Tutor.bubbleClose() },
      ]);
    } catch (e) { toast(e.message, "error"); }
  },
};
