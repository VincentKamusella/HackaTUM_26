// Problem board: private questions to the teaching team and anonymous problem clusters with comments.
const Board = {
  courseId: null,
  clusterId: null,

  init(courseId) {
    this.courseId = courseId;
    const text = document.getElementById("q-text");
    let timer;
    text.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => this.related(text.value), 350);
    });
    document.getElementById("q-form").addEventListener("submit", (ev) => { ev.preventDefault(); this.submit(); });
    document.getElementById("q-related").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-cluster]");
      if (b) this.openCluster(Number(b.dataset.cluster));
    });
    document.getElementById("board-list").addEventListener("click", (ev) => {
      const map = ev.target.closest("[data-map]");
      if (map) { ev.stopPropagation(); this.showOnMap(Number(map.dataset.map)); return; }
      const card = ev.target.closest("[data-cluster]");
      if (card) this.openCluster(Number(card.dataset.cluster));
    });
    document.getElementById("board-detail").addEventListener("submit", (ev) => {
      if (ev.target.id === "comment-form") { ev.preventDefault(); this.comment(); }
    });
    document.getElementById("board-detail").addEventListener("click", (ev) => this.onDetailClick(ev));
    document.getElementById("my-questions").addEventListener("click", (ev) => {
      const chip = ev.target.closest(".source-chip");
      if (chip) openSource(Number(chip.dataset.doc), Number(chip.dataset.page));
    });
  },

  async load() {
    await Promise.all([this.loadMine(), this.loadClusters()]);
    if (this.clusterId) this.openCluster(this.clusterId, { scroll: false });
  },

  async loadMine() {
    const list = await api(`/courses/${this.courseId}/questions`);
    document.getElementById("my-questions").innerHTML = list.length ? list.map((q) => `
      <div class="my-question" id="question-${q.id}">
        <div class="row between nowrap"><strong>${esc(q.text)}</strong>
          <span class="badge ${q.staff_reply ? "success" : ""}">${q.staff_reply ? "Answered" : "Waiting"}</span></div>
        <div class="small muted">${fmtDate(q.created_at)}${q.urgency === "high" ? ` · <span class="badge danger">urgent</span>` : ""}</div>
        ${q.staff_reply ? `<div class="reply"><strong>Teaching team:</strong> ${esc(q.staff_reply)}</div>` : ""}
        ${q.tutor_answer ? `<details class="tutor-reply"><summary class="small"><strong>Instant answer from the AI tutor</strong></summary>
          ${md(q.tutor_answer.answer)}<div>${sourceChips(q.tutor_answer.sources)}</div></details>` : ""}
      </div>`).join("") : `<p class="empty small">You haven't asked the teaching team anything yet.</p>`;
  },

  async loadClusters() {
    const clusters = await api(`/courses/${this.courseId}/clusters`);
    document.getElementById("board-count").textContent = plural(clusters.length, "open topic");
    document.getElementById("board-list").innerHTML = clusters.length ? clusters.map((c) => `
      <div class="cluster-card ${c.id === this.clusterId ? "active" : ""}" data-cluster="${c.id}" role="button" tabindex="0">
        <div class="row between nowrap"><span class="title">${esc(c.title)}</span>
          <span class="badge primary">${plural(c.size, "student question")}</span></div>
        <div class="small muted" style="margin-top:4px">${c.reference ? `${esc(c.reference)} · ` : ""}💬 ${plural(c.comment_count, "comment")}
          ${c.exam_relevance >= 0.6 ? ` · <span class="badge warn">exam-relevant</span>` : ""}</div>
        ${c.concept_id ? `<button class="btn ghost small map-link" data-map="${c.concept_id}" title="Open this topic on the knowledge map">${icon("map")}Show on map</button>` : ""}
      </div>`).join("") : `<p class="empty">No open problems in this course right now.</p>`;
  },

  async openCluster(id, { scroll = true } = {}) {
    if (Router.current !== "board") Router.show("board");
    this.clusterId = id;
    document.querySelectorAll("#board-list .cluster-card").forEach((c) => c.classList.toggle("active", Number(c.dataset.cluster) === id));
    const c = await api(`/clusters/${id}`);
    const el = document.getElementById("board-detail");
    el.innerHTML = `
      <div class="card flat" style="background:var(--surface-2)">
        <div class="row between"><h3 style="margin:0">${esc(c.title)}</h3>
          ${c.status === "addressed" ? `<span class="badge success">Addressed by the lecturer</span>` : ""}</div>
        <p style="margin-top:6px">${esc(c.summary)}</p>
        <div class="row small">
          ${c.concept_id ? `<button class="btn soft small" data-map="${c.concept_id}">${icon("map")}Show on knowledge map</button>` : ""}
          ${c.document_id ? `<button class="source-chip" data-doc="${c.document_id}" data-page="${c.page}">${icon("slides")}${esc(c.reference || "Slide")}</button>` : ""}
          ${c.learning_objective ? `<span class="muted">Learning goal: ${esc(c.learning_objective)}</span>` : ""}
        </div>
        ${c.materials.length ? `<div class="reply" style="margin-top:10px"><strong>From the lecturer:</strong>
          ${c.materials.map((m) => `<span>${esc(KIND_NAMES[m.kind] || m.kind)}: ${esc(m.title)}</span>`).join(", ")}</div>` : ""}
        <h4 style="margin:16px 0 0">Discussion</h4>
        <div class="thread">${c.comments.length ? c.comments.map((m) => `
          <div class="comment ${m.is_mine ? "mine" : ""} ${m.is_staff ? "staff" : ""}">
            <span class="avatar">${m.is_staff ? "TT" : m.is_mine ? "Me" : "S"}</span>
            <div class="bubble"><div class="row between"><span class="who">${esc(m.author_label)}</span>
              <span class="tiny muted">${fmtDate(m.created_at)}${m.is_mine ? ` · <button class="btn ghost small" style="padding:0 4px" data-delete-comment="${m.id}">delete</button>` : ""}</span></div>
              <div>${esc(m.text)}</div></div>
          </div>`).join("") : `<p class="small muted">No comments yet. Describe where exactly you get stuck – anonymously.</p>`}</div>
        <form id="comment-form" class="row nowrap" style="margin-top:12px">
          <input id="comment-text" placeholder="Add an anonymous comment…" minlength="2" maxlength="2000" required>
          <button class="btn" type="submit">Post</button>
        </form>
        <p class="tiny muted" style="margin:6px 0 0">Shown as "Student" to everyone else. Your private questions inside this topic stay private.</p>
      </div>`;
    if (scroll) el.scrollIntoView({ behavior: "smooth", block: "nearest" });
  },

  showOnMap(conceptId) {
    Router.show("map", { focus: conceptId });
  },

  async onDetailClick(ev) {
    const map = ev.target.closest("[data-map]");
    if (map) { this.showOnMap(Number(map.dataset.map)); return; }
    const chip = ev.target.closest(".source-chip");
    if (chip) { openSource(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    const del = ev.target.closest("[data-delete-comment]");
    if (del) {
      await api(`/comments/${del.dataset.deleteComment}`, { method: "DELETE" });
      this.openCluster(this.clusterId, { scroll: false });
      this.loadClusters();
    }

  },

  async comment() {
    const input = document.getElementById("comment-text");
    try {
      await api(`/clusters/${this.clusterId}/comments`, { method: "POST", body: { text: input.value.trim() } });
      input.value = "";
      await this.openCluster(this.clusterId, { scroll: false });
      this.loadClusters();
    } catch (e) { toast(e.message, "error"); }
  },

  async related(text) {
    const el = document.getElementById("q-related");
    if (text.trim().length < 8) { el.innerHTML = ""; return; }
    try {
      const related = await api(`/courses/${this.courseId}/questions/related?text=${encodeURIComponent(text)}`);
      el.innerHTML = related.length ? `
        <div class="related"><div class="small muted" style="margin-bottom:6px">Others have this problem too – join the discussion:</div>
          ${related.map((r) => `<button class="btn ghost small" data-cluster="${r.id}">💬 ${esc(r.title)} · ${plural(r.size, "question")}, ${plural(r.comment_count, "comment")}</button>`).join("")}
        </div>` : "";
    } catch { el.innerHTML = ""; }
  },

  async submit() {
    const text = document.getElementById("q-text").value.trim();
    await withBusy(document.getElementById("q-submit"), async () => {
      await api(`/courses/${this.courseId}/questions`, {
        method: "POST",
        body: { text, context: document.getElementById("q-context").value, urgency: document.getElementById("q-urgency").value },
      });
      document.getElementById("q-text").value = "";
      document.getElementById("q-related").innerHTML = "";
      toast("Sent privately to the teaching team. The AI tutor already answered below.");
      await this.load();
    });
  },
};
