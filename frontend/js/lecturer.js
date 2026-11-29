// Staff app: overview of occurring problems, problem clusters with discussion, private-question inbox.
const L = { course: null, user: null, clusterId: null, inboxStatus: "open" };

const STAT_TILES = [
  ["questions_week", "Private questions (7 days)"],
  ["questions_unanswered", "Waiting for a reply"],
  ["students_with_problems", "Students with open gaps"],
  ["open_clusters", "Open problem clusters"],
  ["materials_pending", "Waiting for approval"],
  ["minutes_saved", "Time saved by agents", (v) => (v >= 60 ? `${(v / 60).toFixed(1)} h` : `${v} min`)],
];

function tooltip(html, ev) {
  const tip = document.getElementById("viz-tooltip");
  if (!html) { tip.classList.add("hidden"); return; }
  tip.innerHTML = html;
  tip.classList.remove("hidden");
  tip.style.left = `${Math.min(ev.clientX + 14, window.innerWidth - tip.offsetWidth - 8)}px`;
  tip.style.top = `${ev.clientY + 14}px`;
}

function renderStats(stats) {
  document.getElementById("stats").innerHTML = STAT_TILES.map(([key, label, fmt]) => `
    <div class="card stat"><div class="value">${fmt ? fmt(stats[key]) : stats[key]}</div><div class="label">${label}</div></div>`).join("");
  setNavCount("inbox", stats.questions_unanswered);
  setNavCount("knowledge", stats.materials_pending);
}

function renderAttention(items) {
  const el = document.getElementById("attention-list");
  if (!items.length) {
    el.innerHTML = emptyState("Nothing needs urgent attention", "As students work, recurring learning signals will appear here.", "idle");
    return;
  }
  const coverageLabel = {
    covered: "Clearly explained",
    partly: "Mentioned but insufficient",
    not_covered: "No direct explanation found",
    uncertain: "Uncertain – needs review",
  };
  el.innerHTML = items.map((item) => {
    const coverage = item.coverage;
    const signal = item.recent
      ? `${plural(item.recent, "student")} signal updated in the last 7 days`
      : "Current course signal";
    const source = item.source;
    const next = !coverage || coverage.stale ? "coverage" : "draft";
    const action = next === "coverage" ? (coverage?.stale ? "Check coverage again" : "Check course coverage") : "Generate clarification draft";
    return `<article class="attn-item" data-node="${item.node_id}">
      <div class="row between"><div class="row"><span class="attn-count">${item.students}</span><span class="small muted">of ${item.total_students} students<br>need another look</span></div>
        ${coverage ? statusPill(coverage.overall, coverageLabel[coverage.overall]) : `<span class="small muted">Coverage not checked</span>`}</div>
      <h3>${esc(item.title)}</h3>
      <p class="why">${esc(item.issue)}</p>
      <div class="meta"><span>${esc(signal)}</span>${item.below > item.students ? `<span>${item.below} affected including foundations below</span>` : ""}</div>
      ${source ? `<div class="small muted">${esc(source.label)}${source.heading ? ` · ${esc(source.heading)}` : ""}</div>` : ""}
      <div class="actions">
        <button class="btn secondary small" data-attention="open" data-node="${item.node_id}">Open node</button>
        ${source?.document_id ? `<button class="btn ghost small" data-attention="source" data-doc="${source.document_id}" data-page="${source.page}">Review source</button>` : ""}
        <button class="btn small" data-attention="${next}" data-node="${item.node_id}">${action}</button>
      </div>
    </article>`;
  }).join("");
}

async function onAttention(ev) {
  const button = ev.target.closest("[data-attention]");
  if (!button) return;
  const nodeId = Number(button.dataset.node);
  if (button.dataset.attention === "open") { Router.show("map", { focus: nodeId }); return; }
  if (button.dataset.attention === "source") {
    Slides.open(Number(button.dataset.doc), Number(button.dataset.page));
    return;
  }
  if (button.dataset.attention === "coverage") {
    await withBusy(button, async () => {
      await api(`/concepts/${nodeId}/coverage`, { method: "POST" });
      toast("Coverage checked against the knowledge base");
      await loadOverview();
    });
    return;
  }
  if (button.dataset.attention === "draft") {
    await withBusy(button, async () => {
      const material = await api(`/concepts/${nodeId}/slides`, { method: "POST" });
      toast("Clarification draft ready for review");
      await Review.open(material.id);
    });
  }
}

function renderProblemOverview(topics) {
  const el = document.getElementById("problem-overview");
  if (!topics.length) { el.innerHTML = `<p class="empty">No open student problems tracked yet.</p>`; return; }
  const max = Math.max(...topics.map((t) => t.students));
  el.innerHTML = topics.slice(0, 8).map((t) => `
    <div class="topic-row">
      <div><strong>${esc(t.topic)}</strong>
        <div class="row small" style="margin-top:4px">${Object.entries(t.kinds).map(([k, n]) =>
          `<span class="badge ${k === "misconception" ? "danger" : "warn"}">${n} ${k === "misconception" ? "misconception" : "gap"}${n === 1 ? "" : "s"}</span>`).join("")}
          ${t.refs.length ? `<span class="muted">· Slide ${t.refs[0].page}</span>` : ""}</div></div>
      <div class="bar-cell"><div class="meter"><span style="width:${(100 * t.students) / max}%;background:var(--series-1)"></span></div>${plural(t.students, "student")}</div>
      ${t.examples.length ? `<ul class="examples">${t.examples.slice(0, 2).map((e) => `<li>${esc(e)}</li>`).join("")}</ul>` : ""}
    </div>`).join("");
}

function clusterItem(c, maxPriority) {
  return `
    <li class="cluster-item ${L.clusterId === c.id ? "active" : ""} ${c.status === "addressed" ? "muted" : ""}" data-cluster="${c.id}">
      <div class="row between nowrap"><span class="cluster-title">${esc(c.title)}</span>
        <span class="badge">${plural(c.size, "question")}</span></div>
      <div class="small muted row">
        ${c.reference ? `<span>${esc(c.reference)}</span>` : ""}
        <span class="row" style="gap:4px">${icon("chat")} ${c.comment_count}</span>
        <span class="badge ${c.exam_relevance >= 0.7 ? "warn" : ""}" title="Similarity to old exam tasks">exam ${Math.round(c.exam_relevance * 100)} %</span>
      </div>
      ${c.sample_questions.length ? `<div class="small" style="margin-top:4px">"${esc(c.sample_questions[0])}"</div>` : ""}
      <div class="priority-bar" title="Priority ${c.priority}"><span style="width:${Math.max(4, (100 * c.priority) / maxPriority)}%"></span></div>
    </li>`;
}

function renderTopClusters(clusters) {
  const max = Math.max(1, ...clusters.map((c) => c.priority));
  document.getElementById("top-clusters").innerHTML = clusters.length
    ? clusters.map((c) => clusterItem(c, max)).join("")
    : `<li class="empty">No questions yet. Topics appear here as soon as students ask.</li>`;
}

// Grouped bars: private questions (series-1) and tutor requests (series-2) per day. One axis, shared unit.
function renderTimeline(rows) {
  const series = [["questions", "Private questions", "var(--series-1)"], ["tutor", "Tutor requests", "var(--series-2)"]];
  document.getElementById("timeline-legend").innerHTML = series.map(([, label, color]) =>
    `<span><span class="key" style="background:${color}"></span>${label}</span>`).join("");
  const W = 560, H = 200, pad = { l: 28, r: 8, t: 8, b: 24 };
  const max = Math.max(4, ...rows.flatMap((r) => [r.questions, r.tutor]));
  const niceMax = Math.ceil(max / 4) * 4;
  const innerW = W - pad.l - pad.r, innerH = H - pad.t - pad.b;
  const slot = innerW / rows.length, bw = Math.max(3, (slot - 6) / 2 - 1);
  const y = (v) => pad.t + innerH - (v / niceMax) * innerH;
  const ticks = [0, niceMax / 4, niceMax / 2, (3 * niceMax) / 4, niceMax];
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Private questions and tutor requests per day, last 14 days">`;
  svg += ticks.map((t) => `<line class="gridline" x1="${pad.l}" x2="${W - pad.r}" y1="${y(t)}" y2="${y(t)}"/>
    <g class="axis"><text x="${pad.l - 6}" y="${y(t) + 4}" text-anchor="end">${t}</text></g>`).join("");
  rows.forEach((r, i) => {
    const x0 = pad.l + i * slot + 3;
    series.forEach(([key, , color], s) => {
      const v = r[key];
      if (v > 0) {
        const h = (innerH * v) / niceMax, x = x0 + s * (bw + 2), top = y(v), rr = Math.min(4, bw / 2, h);
        svg += `<path d="M${x},${y(0)} V${top + rr} Q${x},${top} ${x + rr},${top} H${x + bw - rr} Q${x + bw},${top} ${x + bw},${top + rr} V${y(0)} Z" fill="${color}"/>`;
      }
    });
    if (i % 2 === rows.length % 2 || i === rows.length - 1) {
      const d = new Date(r.date);
      svg += `<g class="axis"><text x="${x0 + slot / 2 - 3}" y="${H - 6}" text-anchor="middle">${d.getDate()}/${d.getMonth() + 1}</text></g>`;
    }
    svg += `<rect class="hit" data-i="${i}" x="${pad.l + i * slot}" y="${pad.t}" width="${slot}" height="${innerH}" fill="transparent"/>`;
  });
  svg += `<line class="gridline" x1="${pad.l}" x2="${W - pad.r}" y1="${y(0)}" y2="${y(0)}" style="stroke:var(--muted)"/></svg>`;
  const el = document.getElementById("timeline");
  el.innerHTML = svg;
  el.querySelectorAll(".hit").forEach((hit) => {
    hit.addEventListener("mousemove", (ev) => {
      const r = rows[Number(hit.dataset.i)];
      tooltip(`<strong>${fmtDay(r.date)}</strong><br>
        ${series.map(([k, label, c]) => `<span class="key" style="background:${c}"></span>${label}: <strong>${r[k]}</strong>`).join("<br>")}`, ev);
    });
    hit.addEventListener("mouseleave", () => tooltip(null));
  });
  document.getElementById("timeline-table").innerHTML = `<table class="data"><tr><th>Day</th><th>Questions</th><th>Tutor</th></tr>
    ${rows.map((r) => `<tr><td>${r.date}</td><td>${r.questions}</td><td>${r.tutor}</td></tr>`).join("")}</table>`;
}

function heatLevel(score, max) {
  return score <= 0 ? 0 : Math.min(6, Math.max(1, Math.ceil((score / max) * 6)));
}

function renderHeatmap(docs) {
  const score = (p) => p.problems + p.questions + p.live;
  const max = Math.max(1, ...docs.flatMap((d) => d.pages.map(score)));
  const el = document.getElementById("heatmap");
  el.innerHTML = docs.map((d) => `
    <div class="heat-row">
      <div class="small"><strong>${esc(d.title)}</strong></div>
      <div class="heat-cells">${d.pages.map((p) => `
        <button class="heat-cell" data-level="${heatLevel(score(p), max)}" data-doc="${d.document_id}" data-page="${p.page}"
          data-tip="${esc(`<strong>Slide ${p.page}: ${esc(p.heading)}</strong><br>${p.problems} tracked problems · ${p.questions} questions · ${p.live} live signals`)}"
          aria-label="Slide ${p.page}, ${score(p)} signals">${p.page}</button>`).join("")}
      </div>
    </div>`).join("") + `
    <div class="heat-scale">few ${[0, 1, 2, 3, 4, 5, 6].map((l) => `<span class="sw heat-cell" data-level="${l}"></span>`).join("")} many</div>`;
  el.querySelectorAll(".heat-cell[data-tip]").forEach((cell) => {
    cell.addEventListener("mousemove", (ev) => tooltip(cell.dataset.tip, ev));
    cell.addEventListener("mouseleave", () => tooltip(null));
  });
}

async function loadOverview() {
  const [data, problems, attention] = await Promise.all([
    api(`/courses/${L.course.id}/dashboard`),
    api(`/courses/${L.course.id}/problems/overview`),
    api(`/courses/${L.course.id}/attention`),
  ]);
  renderStats(data.stats);
  renderAttention(attention);
  renderProblemOverview(problems);
  renderTopClusters(data.top_clusters);
  renderTimeline(data.timeline);
  renderHeatmap(data.heatmap);
}

async function loadClusters() {
  const clusters = await api(`/courses/${L.course.id}/clusters?include_addressed=true`);
  const max = Math.max(1, ...clusters.map((c) => c.priority));
  document.getElementById("cluster-list").innerHTML = clusters.length
    ? clusters.map((c) => clusterItem(c, max)).join("") : `<li class="empty">No clusters.</li>`;
}

async function showCluster(id) {
  L.clusterId = id;
  if (Router.current !== "problems") Router.show("problems");
  const c = await api(`/clusters/${id}`);
  const el = document.getElementById("cluster-detail");
  el.innerHTML = `
    <div class="row between">
      <div><div class="eyebrow">Problem cluster</div><h2 class="display" style="margin:2px 0 0">${esc(c.title)}</h2></div>
      ${statusPill(c.status)}
    </div>
    <p style="margin-top:8px">${esc(c.summary)}</p>
    <dl class="kv">
      <dt>Slide</dt><dd>${c.reference ? esc(c.reference) : "–"}</dd>
      <dt>Chapter</dt><dd>${esc(c.chapter) || "–"}</dd>
      <dt>Learning goal</dt><dd>${esc(c.learning_objective) || "–"}</dd>
      ${c.misconception ? `<dt>Typical misconception</dt><dd>${esc(c.misconception)}</dd>` : ""}
      <dt>Exam relevance</dt><dd>${Math.round(c.exam_relevance * 100)} %</dd>
      <dt>Priority</dt><dd>${c.priority}</dd>
    </dl>
    <div class="action-footer" id="cluster-actions">
      <span class="next">Next teaching action</span>
      <button class="btn" data-generate="slide">Generate explanatory slide</button>
      <button class="btn secondary" data-generate="exercise">Generate exercise</button>
      <button class="btn secondary" data-generate="faq">Generate FAQ entry</button>
      <button class="btn ghost" data-status="${c.status === "addressed" ? "open" : "addressed"}">
        ${c.status === "addressed" ? "Reopen" : "Mark as addressed"}</button>
    </div>
    ${c.materials.length ? `<p class="small" style="margin-top:10px">Material: ${c.materials.map((m) =>
      `<a href="#knowledge" data-material="${m.id}">${esc(m.title)}</a> <span class="badge">${m.status}</span>`).join(", ")}</p>` : ""}
    <div class="grid grid-2" style="margin-top:16px;align-items:start">
      <div>
        <h3>Private questions (${c.questions.length})</h3>
        <ul class="list">${c.questions.map((q) => `
          <li><div>${esc(q.text)}</div>
            <div class="small muted row">${q.source_label ? `<span class="badge">${esc(q.source_label)}</span>` : ""}
              ${q.urgency === "high" ? `<span class="badge danger">urgent</span>` : ""}
              ${q.staff_reply ? `<span class="badge success">replied</span>` : ""}
              <span>${fmtDate(q.created_at)}</span></div></li>`).join("")}</ul>
      </div>
      <div>
        <h3>Discussion on the board (${c.comments.length})</h3>
        <div class="thread">${c.comments.map((m) => `
          <div class="comment ${m.is_staff ? "staff" : ""}"><span class="avatar">${m.is_staff ? "TT" : "S"}</span>
            <div class="bubble"><div class="row between"><span class="who">${esc(m.author_label)}</span><span class="tiny muted">${fmtDate(m.created_at)}</span></div>
              <div>${esc(m.text)}</div></div></div>`).join("") || `<p class="small muted">No comments yet.</p>`}</div>
        <form id="staff-comment" class="row nowrap" style="margin-top:10px">
          <input id="staff-comment-text" placeholder="Reply on the board as the teaching team…" required minlength="2">
          <button class="btn" type="submit">Post</button>
        </form>
      </div>
    </div>`;
  el.querySelectorAll("[data-generate]").forEach((b) => {
    b.onclick = (ev) => withBusy(ev.currentTarget, async () => {
      const m = await api(`/clusters/${id}/materials`, { method: "POST", body: { kind: b.dataset.generate } });
      toast(`${KIND_NAMES[m.kind]} drafted by the teaching assistant agent – please review and approve`);
      Review.open(m.id);
    });
  });
  el.querySelector("[data-status]").onclick = async (ev) => {
    await api(`/clusters/${id}`, { method: "PATCH", body: { status: ev.currentTarget.dataset.status } });
    await Promise.all([showCluster(id), loadClusters()]);
  };
  el.querySelectorAll("[data-material]").forEach((a) => {
    a.onclick = (ev) => { ev.preventDefault(); Review.open(Number(a.dataset.material)); };
  });
  el.querySelector("#staff-comment").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    await api(`/clusters/${id}/comments`, { method: "POST", body: { text: document.getElementById("staff-comment-text").value } });
    showCluster(id);
  });
  loadClusters();
}

async function loadInbox() {
  const params = L.inboxStatus ? `?status=${L.inboxStatus}` : "";
  const list = await api(`/courses/${L.course.id}/questions${params}`);
  document.getElementById("inbox").innerHTML = list.length ? list.map((q) => `
    <article class="inbox-item ${q.staff_reply ? "answered" : ""}" data-question="${q.id}">
      <div class="row between inbox-meta"><span class="eyebrow">Private student question</span>
        ${statusPill(q.staff_reply ? "addressed" : "open", q.staff_reply ? "Replied" : "Needs a reply")}</div>
      <div class="row between nowrap inbox-question"><strong>${esc(q.text)}</strong>
        <span class="row nowrap">${q.urgency === "high" ? `<span class="badge danger">urgent</span>` : ""}
          <span class="badge">${esc(q.context)}</span></span></div>
      <div class="small muted">${fmtDate(q.created_at)}${q.cluster_id ? ` · <a href="#problems" data-cluster="${q.cluster_id}">Open anonymous cluster</a>` : ""}</div>
      ${q.tutor_answer ? `<details class="tutor-reply"><summary class="small">The AI tutor answered ${q.tutor_answer.covered ? "from the material" : "– not covered by the material"}</summary>
        ${md(q.tutor_answer.answer)}</details>` : ""}
      ${q.staff_reply ? `<div class="reply"><strong>Your reply:</strong> ${esc(q.staff_reply)}</div>` : `
        <form class="reply-form"><textarea placeholder="Reply privately to the student…" required minlength="2"></textarea>
          <div class="row" style="margin-top:8px"><button class="btn small" type="submit">Send reply</button>
            <button class="btn ghost small" type="button" data-done="${q.id}">Mark as handled</button></div></form>`}
    </article>`).join("") : emptyState("Inbox is clear", "All private questions have a reply.", "idle");
}

// Source chips on the knowledge map open the cited slide.
function openSource(docId, page) { Slides.open(docId, page); }

(async function init() {
  const { user, course } = await requireCourse();
  Object.assign(L, { user, course });
  if (course.my_role === "student") { location.href = homeFor("student"); return; }
  renderShell(user, course, [
    "Course",
    { view: "overview", label: "Overview", icon: "overview" },
    { view: "problems", label: "Problem clusters", icon: "problems" },
    { view: "inbox", label: "Inbox", icon: "inbox" },
    { view: "map", label: "Knowledge map", icon: "map" },
    { view: "live", label: "Live", icon: "live" },
    { view: "insights", label: "Insights", icon: "insights" },
    "Setup",
    { view: "knowledge", label: "Knowledge base", icon: "kb" },
    { href: "/pages/student.html", label: "Student view", icon: "user" },
  ]);
  api("/health").then((h) => {
    document.getElementById("engine-badge").textContent = h.llm_mode === "offline" ? "Offline mode" : aiModeLabel(h);
  });

  Knowledge.init(course);
  Slides.init();
  ConceptMap.init(course.id);
  Review.init(course);
  Live.init(course);
  Insights.init(course);
  Router.register("overview", { title: "Overview", subtitle: course.title, onShow: () => loadOverview() });
  Router.register("problems", { title: "Problem clusters", subtitle: "Grouped private questions and board discussions", onShow: () => loadClusters() });
  Router.register("inbox", { title: "Inbox", subtitle: "Private questions to the teaching team", onShow: () => loadInbox() });
  Router.register("live", { title: "Live", subtitle: "During the lecture", onShow: () => Live.refresh() });
  Router.register("insights", { title: "Insights", subtitle: "Misconceptions and weekly digest", onShow: () => Insights.load() });
  Router.register("map", { title: "Knowledge map", subtitle: "Where the course is stuck, what students added, and the base map every student starts from", onShow: (p) => ConceptMap.show(p) });
  Router.register("knowledge", { title: "Knowledge base", subtitle: "Documents and materials: what the agents read, what students see", onShow: () => Knowledge.loadList() });
  if (location.hash === "#materials") history.replaceState(null, "", "#knowledge"); // old links
  Router.start("overview");
  api(`/courses/${course.id}/dashboard`).then((d) => renderStats(d.stats));

  const onClusterClick = (ev) => {
    const item = ev.target.closest("[data-cluster]");
    if (item) { ev.preventDefault(); showCluster(Number(item.dataset.cluster)); }
  };
  ["top-clusters", "cluster-list", "inbox"].forEach((id) => document.getElementById(id).addEventListener("click", onClusterClick));
  document.getElementById("attention-list").addEventListener("click", onAttention);
  document.getElementById("recluster").onclick = (ev) => withBusy(ev.currentTarget, async () => {
    const res = await api(`/courses/${L.course.id}/clusters/recluster`, { method: "POST" });
    toast(`${plural(res.clusters, "cluster")} formed`);
    await loadOverview();
  });
  segmented(document.getElementById("inbox-filter"), (status) => { L.inboxStatus = status; loadInbox(); });
  document.getElementById("inbox").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const item = ev.target.closest("[data-question]");
    await withBusy(ev.target.querySelector("button[type=submit]"), async () => {
      await api(`/questions/${item.dataset.question}/reply`, { method: "POST", body: { text: ev.target.querySelector("textarea").value } });
      toast("Reply sent – only the asker sees it");
      loadInbox();
      api(`/courses/${course.id}/dashboard`).then((d) => renderStats(d.stats));
    });
  });
  document.getElementById("inbox").addEventListener("click", async (ev) => {
    const done = ev.target.closest("[data-done]");
    if (!done) return;
    await api(`/questions/${done.dataset.done}?status=answered`, { method: "PATCH" });
    loadInbox();
  });

  let pending;
  connectSocket(course.id, (msg) => {
    if (msg.event === "confusion") Live.render(msg.data);
    if (["question.created", "cluster.updated", "cluster.comment", "presence", "material.updated"].includes(msg.event)) {
      clearTimeout(pending);
      pending = setTimeout(() => {
        if (Router.current === "overview") loadOverview();
        if (Router.current === "problems") { loadClusters(); if (L.clusterId) showCluster(L.clusterId); }
        if (Router.current === "inbox") loadInbox();
        if (Router.current === "knowledge") Knowledge.loadList();
        api(`/courses/${course.id}/dashboard`).then((d) => renderStats(d.stats));
      }, 400);
    }
  });
})();
