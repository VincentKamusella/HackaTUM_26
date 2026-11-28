// Anonymous questions: ask, find duplicates, upvote, live updates.
const Questions = {
  courseId: null,
  sort: "top",
  mine: false,
  attach: null, // {document_id, page, heading}

  init(courseId) {
    this.courseId = courseId;
    const text = document.getElementById("q-text");
    let timer;
    text.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => this.suggest(text.value), 300);
    });
    document.getElementById("q-form").addEventListener("submit", (ev) => { ev.preventDefault(); this.submit(); });
    document.getElementById("q-sort").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-sort]");
      if (!b) return;
      this.sort = b.dataset.sort;
      this.mine = b.dataset.sort === "mine";
      document.querySelectorAll("#q-sort [data-sort]").forEach((x) => x.classList.toggle("active", x === b));
      this.load();
    });
    const onClick = async (ev) => {
      const vote = ev.target.closest("[data-vote]");
      if (vote) { await this.vote(vote.dataset.vote); return; }
      const toggle = ev.target.closest("[data-toggle-answer]");
      if (toggle) document.getElementById(`ans-${toggle.dataset.toggleAnswer}`).classList.toggle("hidden");
      const chip = ev.target.closest(".source-chip");
      if (chip && window.openSource) window.openSource(Number(chip.dataset.doc), Number(chip.dataset.page));
    };
    document.getElementById("q-list").addEventListener("click", onClick);
    document.getElementById("q-similar").addEventListener("click", onClick);
    document.getElementById("q-attach-clear").onclick = () => this.setAttach(null);
    this.load();
  },

  setAttach(attach) {
    this.attach = attach;
    document.getElementById("q-attach").classList.toggle("hidden", !attach);
    document.getElementById("q-attach-label").textContent = attach ? `${attach.label}: ${attach.heading}` : "";
  },

  async load() {
    const params = new URLSearchParams({ sort: this.sort === "mine" ? "new" : this.sort });
    if (this.mine) params.set("mine", "true");
    const list = await api(`/courses/${this.courseId}/questions?${params}`);
    document.getElementById("q-list").innerHTML = list.length ? list.map((q) => this.item(q)).join("")
      : `<li class="empty">Noch keine Fragen. Trau dich, die Frage bleibt anonym.</li>`;
  },

  item(q) {
    const ans = q.tutor_answer;
    return `
      <li class="question">
        <button class="vote ${q.has_voted ? "voted" : ""}" data-vote="${q.id}" title="Habe ich auch">
          ▲<span>${q.votes}</span></button>
        <div class="q-body">
          <div>${esc(q.text)}</div>
          <div class="small muted row">
            ${q.source_label ? `<span class="badge">${esc(q.source_label)}</span>` : ""}
            ${q.urgency === "high" ? `<span class="badge danger">dringend</span>` : ""}
            ${q.status === "answered" ? `<span class="badge success">beantwortet</span>` : ""}
            ${q.is_mine ? `<span class="badge primary">meine</span>` : ""}
            <span>${fmtDate(q.created_at)}</span>
            ${ans ? `<button class="btn ghost small" data-toggle-answer="${q.id}">Tutor-Antwort</button>` : ""}
          </div>
          ${ans ? `<div class="q-answer hidden" id="ans-${q.id}">${md(ans.answer)}<div>${sourceChips(ans.sources)}</div></div>` : ""}
        </div>
      </li>`;
  },

  async suggest(text) {
    const el = document.getElementById("q-similar");
    if (text.trim().length < 8) { el.innerHTML = ""; return; }
    try {
      const similar = await api(`/courses/${this.courseId}/questions/similar?text=${encodeURIComponent(text)}`);
      el.innerHTML = similar.length ? `
        <p class="small muted">Ähnliche Fragen gibt es schon. Upvote statt doppelt fragen:</p>
        <ul class="list">${similar.map((s) => `
          <li class="question">
            <button class="vote ${s.has_voted ? "voted" : ""}" data-vote="${s.id}">▲<span>${s.votes}</span></button>
            <div class="q-body">${esc(s.text)}</div>
          </li>`).join("")}</ul>` : "";
    } catch { el.innerHTML = ""; }
  },

  async submit() {
    const text = document.getElementById("q-text").value.trim();
    const button = document.getElementById("q-submit");
    await withBusy(button, async () => {
      const body = {
        text,
        context: this.attach ? "slide" : document.getElementById("q-context").value,
        urgency: document.getElementById("q-urgency").value,
        document_id: this.attach?.document_id ?? null,
        page: this.attach?.page ?? null,
      };
      const q = await api(`/courses/${this.courseId}/questions`, { method: "POST", body });
      document.getElementById("q-text").value = "";
      document.getElementById("q-similar").innerHTML = "";
      this.setAttach(null);
      toast("Frage anonym eingereicht");
      await this.load();
      if (q.tutor_answer) document.getElementById(`ans-${q.id}`)?.classList.remove("hidden");
    });
  },

  async vote(id) {
    try {
      await api(`/questions/${id}/vote`, { method: "POST" });
      await this.load();
      const text = document.getElementById("q-text").value;
      if (text) this.suggest(text);
    } catch (e) { toast(e.message, "error"); }
  },

  async mark(docId, page) {
    const q = await api(`/courses/${this.courseId}/questions`, {
      method: "POST", body: { is_marker: true, document_id: docId, page },
    });
    toast(`Markiert: ${q.source_label}. Die Lehrenden sehen, wo es hakt.`);
  },
};
