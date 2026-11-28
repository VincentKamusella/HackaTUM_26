// Lecturer dashboard: where is the course stuck? Clusters, heatmap, timeline, live updates.
const L = { course: null, user: null, clusterId: null };

const STAT_TILES = [
  ["questions_week", "Fragen & Markierungen (7 Tage)"],
  ["open_clusters", "Offene Problem-Cluster"],
  ["tutor_answers", "Tutor-Antworten"],
  ["materials_pending", "Wartet auf Freigabe"],
  ["minutes_saved", "Minuten gespart", (v) => v >= 60 ? `${(v / 60).toFixed(1)} h` : v],
  ["online", "Gerade online"],
];

function tooltip(html, ev) {
  const tip = document.getElementById("viz-tooltip");
  if (!html) { tip.classList.add("hidden"); return; }
  tip.innerHTML = html;
  tip.classList.remove("hidden");
  const x = Math.min(ev.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
  tip.style.left = `${x}px`;
  tip.style.top = `${ev.clientY + 14}px`;
}

function renderStats(stats) {
  document.getElementById("stats").innerHTML = STAT_TILES.map(([key, label, fmt]) => `
    <div class="card stat"><div class="value">${fmt ? fmt(stats[key]) : stats[key]}</div><div class="label">${label}</div></div>`).join("");
}

function clusterItem(c, maxPriority) {
  return `
    <li class="cluster-item ${L.clusterId === c.id ? "active" : ""}" data-cluster="${c.id}">
      <div class="row between">
        <span class="cluster-title">${esc(c.title)}</span>
        <span class="badge">${c.size} ${c.size === 1 ? "Eintrag" : "Einträge"}</span>
      </div>
      <div class="small muted row">
        ${c.reference ? `<span>📄 ${esc(c.reference)}</span>` : ""}
        <span class="badge ${c.exam_relevance >= 0.7 ? "warn" : ""}" title="Ähnlichkeit zu Altklausur-Aufgaben">Klausur ${Math.round(c.exam_relevance * 100)} %</span>
      </div>
      ${c.sample_questions.length ? `<div class="small" style="margin-top:4px">„${esc(c.sample_questions[0])}“</div>` : ""}
      <div class="priority-bar" title="Priorität ${c.priority}"><span style="width:${Math.max(4, 100 * c.priority / maxPriority)}%"></span></div>
    </li>`;
}

function renderTopClusters(clusters) {
  const max = Math.max(1, ...clusters.map((c) => c.priority));
  document.getElementById("top-clusters").innerHTML = clusters.length
    ? clusters.map((c) => clusterItem(c, max)).join("")
    : `<li class="empty">Noch keine Fragen. Sobald Studierende fragen, erscheinen hier die Themen.</li>`;
}

// Grouped bars: questions (series-1) and tutor requests (series-2) per day. One axis, shared unit.
function renderTimeline(rows) {
  const series = [["questions", "Fragen & Markierungen", "var(--series-1)"], ["tutor", "Tutor-Anfragen", "var(--series-2)"]];
  document.getElementById("timeline-legend").innerHTML = series.map(([, label, color]) =>
    `<span><span class="key" style="background:${color}"></span>${label}</span>`).join("");
  const W = 560, H = 200, pad = { l: 28, r: 8, t: 8, b: 24 };
  const max = Math.max(4, ...rows.flatMap((r) => [r.questions, r.tutor]));
  const niceMax = Math.ceil(max / 4) * 4;
  const innerW = W - pad.l - pad.r, innerH = H - pad.t - pad.b;
  const slot = innerW / rows.length, bw = Math.max(3, (slot - 6) / 2 - 1);
  const y = (v) => pad.t + innerH - (v / niceMax) * innerH;
  const ticks = [0, niceMax / 4, niceMax / 2, (3 * niceMax) / 4, niceMax];
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Fragen und Tutor-Anfragen pro Tag, letzte 14 Tage">`;
  svg += ticks.map((t) => `<line class="gridline" x1="${pad.l}" x2="${W - pad.r}" y1="${y(t)}" y2="${y(t)}"/>
    <g class="axis"><text x="${pad.l - 6}" y="${y(t) + 4}" text-anchor="end">${t}</text></g>`).join("");
  rows.forEach((r, i) => {
    const x0 = pad.l + i * slot + 3;
    series.forEach(([key, , color], s) => {
      const v = r[key];
      if (v > 0) {
        const h = innerH * v / niceMax, x = x0 + s * (bw + 2), top = y(v), rr = Math.min(4, bw / 2, h);
        svg += `<path d="M${x},${y(0)} V${top + rr} Q${x},${top} ${x + rr},${top} H${x + bw - rr} Q${x + bw},${top} ${x + bw},${top + rr} V${y(0)} Z" fill="${color}"/>`;
      }
    });
    if (i % 2 === rows.length % 2 || i === rows.length - 1) {
      const d = new Date(r.date);
      svg += `<g class="axis"><text x="${x0 + slot / 2 - 3}" y="${H - 6}" text-anchor="middle">${d.getDate()}.${d.getMonth() + 1}.</text></g>`;
    }
    svg += `<rect class="hit" data-i="${i}" x="${pad.l + i * slot}" y="${pad.t}" width="${slot}" height="${innerH}" fill="transparent"/>`;
  });
  svg += `<line class="gridline" x1="${pad.l}" x2="${W - pad.r}" y1="${y(0)}" y2="${y(0)}" style="stroke:var(--muted)"/></svg>`;
  const el = document.getElementById("timeline");
  el.innerHTML = svg;
  el.querySelectorAll(".hit").forEach((hit) => {
    hit.addEventListener("mousemove", (ev) => {
      const r = rows[Number(hit.dataset.i)];
      tooltip(`<strong>${new Date(r.date).toLocaleDateString("de-DE", { weekday: "short", day: "numeric", month: "short" })}</strong><br>
        ${series.map(([k, label, c]) => `<span class="key" style="background:${c}"></span>${label}: <strong>${r[k]}</strong>`).join("<br>")}`, ev);
    });
    hit.addEventListener("mouseleave", () => tooltip(null));
  });
  document.getElementById("timeline-table").innerHTML = `<table class="data"><tr><th>Tag</th><th>Fragen</th><th>Tutor</th></tr>
    ${rows.map((r) => `<tr><td>${r.date}</td><td>${r.questions}</td><td>${r.tutor}</td></tr>`).join("")}</table>`;
}

function heatLevel(score, max) {
  if (score <= 0) return 0;
  return Math.min(6, Math.max(1, Math.ceil((score / max) * 6)));
}

function renderHeatmap(docs) {
  const score = (p) => p.markers + p.questions + p.live;
  const max = Math.max(1, ...docs.flatMap((d) => d.pages.map(score)));
  const el = document.getElementById("heatmap");
  el.innerHTML = docs.map((d) => `
    <div class="heat-row">
      <div class="small"><strong>${esc(d.title)}</strong></div>
      <div class="heat-cells">${d.pages.map((p) => `
        <button class="heat-cell" data-level="${heatLevel(score(p), max)}" data-doc="${d.document_id}" data-page="${p.page}"
          data-tip="${esc(`<strong>Folie ${p.page}: ${esc(p.heading)}</strong><br>${p.markers} Markierungen · ${p.questions} Fragen · ${p.live} Live-Signale`)}"
          aria-label="Folie ${p.page}, ${score(p)} Signale">${p.page}</button>`).join("")}
      </div>
    </div>`).join("") + `
    <div class="heat-scale">wenig ${[0, 1, 2, 3, 4, 5, 6].map((l) => `<span class="sw heat-cell" data-level="${l}" style="width:18px;height:10px"></span>`).join("")} viel</div>`;
  el.querySelectorAll(".heat-cell[data-tip]").forEach((cell) => {
    cell.addEventListener("mousemove", (ev) => tooltip(cell.dataset.tip, ev));
    cell.addEventListener("mouseleave", () => tooltip(null));
  });
}

async function loadDashboard() {
  const data = await api(`/courses/${L.course.id}/dashboard`);
  renderStats(data.stats);
  renderTopClusters(data.top_clusters);
  renderTimeline(data.timeline);
  renderHeatmap(data.heatmap);
}

async function loadClusters() {
  const clusters = await api(`/courses/${L.course.id}/clusters?include_addressed=true`);
  const max = Math.max(1, ...clusters.map((c) => c.priority));
  document.getElementById("cluster-list").innerHTML = clusters.length
    ? clusters.map((c) => clusterItem(c, max).replace('class="cluster-item', `class="cluster-item ${c.status === "addressed" ? "muted" : ""}`)).join("")
    : `<li class="empty">Keine Cluster.</li>`;
}

async function showCluster(id) {
  L.clusterId = id;
  document.querySelector('.tab[data-panel="panel-clusters"]').click();
  const c = await api(`/clusters/${id}`);
  const el = document.getElementById("cluster-detail");
  el.innerHTML = `
    <div class="row between">
      <h2>${esc(c.title)}</h2>
      <span class="badge ${c.status === "addressed" ? "success" : "primary"}">${c.status === "addressed" ? "erledigt" : "offen"}</span>
    </div>
    <p>${esc(c.summary)}</p>
    <dl class="kv">
      <dt>Folie</dt><dd>${c.reference ? esc(c.reference) : "–"}</dd>
      <dt>Kapitel</dt><dd>${esc(c.chapter) || "–"}</dd>
      <dt>Lernziel</dt><dd>${esc(c.learning_objective) || "–"}</dd>
      ${c.misconception ? `<dt>Typischer Denkfehler</dt><dd>${esc(c.misconception)}</dd>` : ""}
      <dt>Klausurrelevanz</dt><dd>${Math.round(c.exam_relevance * 100)} %</dd>
      <dt>Priorität</dt><dd>${c.priority}</dd>
    </dl>
    <div class="row" id="cluster-actions">
      <button class="btn" data-generate="slide">✨ Erklär-Folie erzeugen</button>
      <button class="btn secondary" data-generate="exercise">Übungsaufgabe erzeugen</button>
      <button class="btn secondary" data-generate="faq">FAQ-Eintrag erzeugen</button>
      <button class="btn ghost" data-status="${c.status === "addressed" ? "open" : "addressed"}">
        ${c.status === "addressed" ? "Wieder öffnen" : "Als erledigt markieren"}</button>
    </div>
    <h3 style="margin-top:18px">Fragen (${c.questions.length})</h3>
    <ul class="list">${c.questions.map((q) => `
      <li><div>${esc(q.text)}</div>
        <div class="small muted row">${q.source_label ? `<span class="badge">${esc(q.source_label)}</span>` : ""}
          <span>▲ ${q.votes}</span>${q.urgency === "high" ? `<span class="badge danger">dringend</span>` : ""}
          <span>${fmtDate(q.created_at)}</span></div></li>`).join("")}</ul>`;
  el.querySelectorAll("[data-generate]").forEach((b) => {
    b.onclick = (ev) => withBusy(ev.currentTarget, async () => {
      const m = await api(`/clusters/${id}/materials`, { method: "POST", body: { kind: b.dataset.generate } });
      toast(`${KIND_NAMES[m.kind]} erzeugt – bitte prüfen und freigeben`);
      Review.open(m.id);
    });
  });
  el.querySelector("[data-status]").onclick = async (ev) => {
    await api(`/clusters/${id}`, { method: "PATCH", body: { status: ev.currentTarget.dataset.status } });
    await Promise.all([showCluster(id), loadClusters(), loadDashboard()]);
  };
  document.dispatchEvent(new CustomEvent("clustershown", { detail: c }));
  loadClusters();
}

(async function init() {
  const { user, course } = await requireCourse();
  Object.assign(L, { user, course });
  if (course.my_role === "student") { location.href = homeFor("student"); return; }
  renderHeader(user, course, [
    { href: "/pages/lecturer.html", label: "Dashboard" },
    { href: "/pages/course.html", label: "Knowledge Base" },
    { href: "/pages/student.html", label: "Studierendensicht" },
  ]);
  setupTabs();
  await Promise.all([loadDashboard(), loadClusters()]);
  Review.init(course);
  Live.init(course);
  Insights.init(course);

  const onClusterClick = (ev) => {
    const item = ev.target.closest("[data-cluster]");
    if (item) showCluster(Number(item.dataset.cluster));
  };
  document.getElementById("top-clusters").addEventListener("click", onClusterClick);
  document.getElementById("cluster-list").addEventListener("click", onClusterClick);
  document.getElementById("recluster").onclick = (ev) => withBusy(ev.currentTarget, async () => {
    const res = await api(`/courses/${L.course.id}/clusters/recluster`, { method: "POST" });
    toast(`${res.clusters} Cluster gebildet`);
    await Promise.all([loadDashboard(), loadClusters()]);
  });

  let pending;
  connectSocket(course.id, (msg) => {
    document.dispatchEvent(new CustomEvent("socket", { detail: msg }));
    if (msg.event === "confusion") Live.render(msg.data);
    if (["question.created", "question.voted", "cluster.updated", "presence", "material.updated"].includes(msg.event)) {
      clearTimeout(pending);
      pending = setTimeout(() => { loadDashboard(); loadClusters(); Review.loadList(); }, 400);
    }
  });
})();
