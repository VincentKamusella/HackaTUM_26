// Lecturer live view: "Ich bin raus" signals in real time.
const Live = {
  course: null,

  init(course) {
    this.course = course;
    this.refresh();
    setInterval(() => this.refresh(), 20000); // roll the minute buckets even without new signals
  },

  async refresh() {
    try { this.render(await api(`/courses/${this.course.id}/live?minutes=30`)); } catch { /* tab stays as is */ }
  },

  render(state) {
    const pct = Math.round(state.share * 100);
    const level = pct >= 30 ? "danger" : pct >= 15 ? "warn" : "success";
    document.getElementById("live-gauge").innerHTML = `
      <div class="gauge ${level}">
        <div class="gauge-value">${pct}<span>%</span></div>
        <div class="gauge-bar"><span style="width:${Math.max(2, pct)}%"></span></div>
        <div class="small muted">${state.confused_now} ${state.confused_now === 1 ? "Person ist" : "Personen sind"} raus ·
          ${Math.max(0, state.online - 1)} verbunden</div>
        ${pct >= 30 ? `<p class="badge danger" style="margin-top:8px">⚠️ Viele kommen nicht mehr mit – kurz wiederholen?</p>` : ""}
      </div>`;
    this.chart(state.per_minute);
    const hot = document.getElementById("live-hot");
    hot.innerHTML = state.hot_slides.length ? state.hot_slides.map((s) => `
      <figure class="page-thumb">
        <img src="/api/documents/${s.document_id}/pages/${s.page}.png?token=${getToken()}" alt="Folie ${s.page}"
             onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'page-text',textContent:'Folie ${s.page}'}))">
        <figcaption class="small"><strong>${s.count}×</strong> Folie ${s.page}: ${esc(s.heading)}</figcaption>
      </figure>`).join("") : `<p class="empty">Gerade keine Signale.</p>`;
  },

  chart(values) {
    const W = 560, H = 160, pad = { l: 24, r: 6, t: 8, b: 20 };
    const max = Math.max(4, Math.ceil(Math.max(...values) / 2) * 2); // even, so the mid tick is an integer
    const innerW = W - pad.l - pad.r, innerH = H - pad.t - pad.b;
    const slot = innerW / values.length, bw = Math.max(2, slot - 3);
    const y = (v) => pad.t + innerH - (v / max) * innerH;
    let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Ich-bin-raus-Signale pro Minute">`;
    [0, max / 2, max].forEach((t) => {
      svg += `<line class="gridline" x1="${pad.l}" x2="${W - pad.r}" y1="${y(t)}" y2="${y(t)}"/>
        <g class="axis"><text x="${pad.l - 5}" y="${y(t) + 4}" text-anchor="end">${t}</text></g>`;
    });
    values.forEach((v, i) => {
      const x = pad.l + i * slot + 1.5;
      if (v > 0) {
        const top = y(v), r = Math.min(3, bw / 2, y(0) - top);
        svg += `<path d="M${x},${y(0)} V${top + r} Q${x},${top} ${x + r},${top} H${x + bw - r} Q${x + bw},${top} ${x + bw},${top + r} V${y(0)} Z" fill="var(--series-1)"><title>vor ${values.length - i} Min.: ${v}</title></path>`;
      }
    });
    svg += `<g class="axis"><text x="${pad.l}" y="${H - 4}">−30 Min.</text><text x="${W - pad.r}" y="${H - 4}" text-anchor="end">jetzt</text></g></svg>`;
    document.getElementById("live-chart").innerHTML = svg;
  },
};
