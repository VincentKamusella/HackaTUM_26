// Study tools: exam countdown plan, knowledge map, flashcards with spaced repetition.
const Learning = {
  courseId: null,
  cards: [],
  nodes: [],

  init(courseId) {
    this.courseId = courseId;
    document.querySelector('.tab[data-panel="panel-learning"]').addEventListener("click", () => this.load());
    document.getElementById("card-area").addEventListener("click", (ev) => this.onCard(ev));
    document.getElementById("kmap").addEventListener("click", (ev) => {
      const node = ev.target.closest("[data-node]");
      const n = node && this.nodes.find((x) => x.id === Number(node.dataset.node));
      if (n && n.ref) window.openSource(n.ref.document_id, n.ref.page);
    });
  },

  async load() {
    const [plan, map, due] = await Promise.all([
      api(`/courses/${this.courseId}/study-plan`),
      api(`/courses/${this.courseId}/knowledge-map`),
      api(`/courses/${this.courseId}/flashcards/due?limit=30`),
    ]);
    this.renderPlan(plan);
    this.nodes = map.nodes;
    this.renderMap(map.nodes);
    this.cards = due.cards;
    this.stats = due.stats;
    this.renderCard(false);
    this.renderGroup(await api(`/courses/${this.courseId}/study-groups`));
  },

  renderGroup(data) {
    const el = document.getElementById("study-group");
    el.innerHTML = data.opted_in ? `
      <div class="row between"><span class="badge success">Du bist sichtbar für Lerngruppen${data.note ? `: ${esc(data.note)}` : ""}</span>
        <button class="btn ghost small" data-group="out">Nicht mehr teilnehmen</button></div>
      <ul class="list">${data.matches.length ? data.matches.map((m) => `
        <li><strong>${esc(m.name)}</strong> ${m.note ? `<span class="small muted">· ${esc(m.note)}</span>` : ""}
          <div class="small">${m.they_can_help_with.length ? `Kann dir helfen bei: ${m.they_can_help_with.map(esc).join(", ")}` : ""}
          ${m.you_can_help_with.length ? `<br>Du kannst helfen bei: ${m.you_can_help_with.map(esc).join(", ")}` : ""}</div></li>`).join("")
        : `<li class="empty small">Noch keine passenden Teilnehmenden. Schau später wieder vorbei.</li>`}</ul>` : `
      <form class="row" data-group="in">
        <input id="group-note" placeholder="Wann/wo? z. B. Mo abends, Bibliothek" style="flex:1" maxlength="200">
        <button class="btn" type="submit">Mitmachen</button>
      </form>`;
    el.querySelector('[data-group="in"]')?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      this.renderGroup(await api(`/courses/${this.courseId}/study-groups/opt-in`, {
        method: "POST", body: { note: document.getElementById("group-note").value },
      }));
    });
    el.querySelector('[data-group="out"]')?.addEventListener("click", async () => {
      await api(`/courses/${this.courseId}/study-groups/opt-in`, { method: "DELETE" });
      this.renderGroup({ opted_in: false, matches: [] });
    });
  },

  renderPlan(plan) {
    const fmt = (iso) => new Date(iso).toLocaleDateString("de-DE", { weekday: "short", day: "numeric", month: "short" });
    document.getElementById("countdown").innerHTML = `
      <div class="stat"><div class="value">${plan.days_left}</div><div class="label">Tage bis zur Klausur (${fmt(plan.exam_date)})</div></div>
      <div class="stat"><div class="value">${plan.topics_open}</div><div class="label">Themen mit Lücken</div></div>`;
    document.getElementById("plan").innerHTML = plan.days.map((d) => `
      <li class="plan-day">
        <div class="plan-date">${fmt(d.date)}</div>
        <div>
          ${d.mock_exam ? `<span class="badge warn">📝 Probeklausur unter Zeitdruck</span>` : ""}
          ${d.learn.map((t) => `<span class="badge primary">${esc(t.name)}</span>`).join(" ")}
          ${d.review.length ? `<span class="small muted"> Wiederholen: ${d.review.map((t) => esc(t.name)).join(", ")}</span>` : ""}
          <span class="small muted"> · ${d.flashcards} Karteikarten</span>
        </div>
      </li>`).join("");
  },

  renderMap(nodes) {
    const chapters = [...new Set(nodes.map((n) => n.chapter))];
    const colW = 230, rowH = 46, nodeW = 200, nodeH = 34, padTop = 28;
    const pos = {};
    chapters.forEach((ch, c) => nodes.filter((n) => n.chapter === ch).forEach((n, r) => {
      pos[n.id] = { x: 10 + c * colW, y: padTop + r * rowH };
    }));
    const H = padTop + Math.max(...chapters.map((ch) => nodes.filter((n) => n.chapter === ch).length)) * rowH + 10;
    const W = chapters.length * colW;
    const level = (m) => Math.min(6, Math.max(1, Math.ceil(m * 6)));
    let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Wissenslandkarte: Themen und Voraussetzungen">`;
    chapters.forEach((ch, c) => {
      svg += `<text x="${10 + c * colW}" y="16" class="kmap-chapter">${esc(ch.replace(/^Vorlesung (\d+):\s*/, "VL $1 · "))}</text>`;
    });
    nodes.forEach((n) => n.prerequisites.forEach((p) => {
      if (!pos[p]) return;
      const a = pos[p], b = pos[n.id];
      const x1 = a.x + nodeW, y1 = a.y + nodeH / 2, x2 = b.x, y2 = b.y + nodeH / 2;
      const sameCol = a.x === b.x;
      const d = sameCol
        ? `M${a.x + 12},${a.y + nodeH} L${b.x + 12},${b.y}`
        : `M${x1},${y1} C${x1 + 20},${y1} ${x2 - 20},${y2} ${x2},${y2}`;
      const missing = n.missing_foundation.includes(p);
      svg += `<path d="${d}" class="kmap-edge ${missing ? "missing" : ""}"/>`;
    }));
    nodes.forEach((n) => {
      const { x, y } = pos[n.id];
      const missing = n.missing_foundation.length > 0;
      const weakFoundation = nodes.some((o) => o.missing_foundation.includes(n.id));
      svg += `<g class="kmap-node ${weakFoundation ? "foundation" : ""}" data-node="${n.id}" data-level="${level(n.mastery)}">
        <title>${esc(n.name)} – beherrscht ${Math.round(n.mastery * 100)} %, Klausurrelevanz ${Math.round(n.exam_relevance * 100)} %${weakFoundation ? " – fehlende Grundlage!" : ""}</title>
        <rect x="${x}" y="${y}" width="${nodeW}" height="${nodeH}" rx="8"/>
        <text x="${x + 10}" y="${y + 21}">${esc(n.name.length > 26 ? n.name.slice(0, 25) + "…" : n.name)}${missing ? " ⚠" : ""}</text>
      </g>`;
    });
    svg += "</svg>";
    document.getElementById("kmap").innerHTML = svg;
  },

  renderCard(revealed) {
    const el = document.getElementById("card-area");
    const s = this.stats;
    document.getElementById("card-stats").textContent = `${s.due} fällig · ${s.learned}/${s.total} gelernt`;
    const card = this.cards[0];
    if (!card) { el.innerHTML = `<p class="empty">Alles wiederholt für heute 🎉</p>`; return; }
    el.innerHTML = `
      <div class="flashcard ${revealed ? "revealed" : ""}">
        <div class="small muted">${card.new ? "Neue Karte" : "Wiederholung"}</div>
        <div class="flash-front">${esc(card.front)}</div>
        ${revealed ? `<div class="flash-back">${esc(card.back)}</div>` : ""}
      </div>
      <div class="row" style="margin-top:10px">
        ${revealed ? `
          <button class="btn danger small" data-grade="1">Nochmal</button>
          <button class="btn warn small" data-grade="3">Schwer</button>
          <button class="btn small" data-grade="4">Gut</button>
          <button class="btn success small" data-grade="5">Leicht</button>
          <button class="source-chip" data-doc="${card.document_id}" data-page="${card.page}">📄 Folie ${card.page}</button>`
          : `<button class="btn" data-reveal>Aufdecken</button>`}
      </div>`;
  },

  async onCard(ev) {
    if (ev.target.closest("[data-reveal]")) { this.renderCard(true); return; }
    const chip = ev.target.closest(".source-chip");
    if (chip) { window.openSource(Number(chip.dataset.doc), Number(chip.dataset.page)); return; }
    const b = ev.target.closest("[data-grade]");
    if (!b) return;
    const card = this.cards.shift();
    await api(`/flashcards/${card.id}/review`, { method: "POST", body: { grade: Number(b.dataset.grade) } });
    if (Number(b.dataset.grade) < 3) this.cards.push(card); // again in this session
    else { this.stats.due = Math.max(0, this.stats.due - 1); if (card.new) this.stats.learned += 1; }
    this.renderCard(false);
  },
};
