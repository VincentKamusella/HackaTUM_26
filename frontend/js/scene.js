// Animated scene of the student's own example (compiled by backend/app/agents/scene.py).
// Mechanisms play the simulated frames; process schematics animate the flow; diagrams draw states and paths.
// Beats walk through the explanation: student-variant elements are red, correct ones green.
const SVGNS = "http://www.w3.org/2000/svg";
const VARIANT_COLOR = { student: "var(--danger)", correct: "var(--accent)", neutral: "var(--primary)" };

function svgEl(tag, attrs = {}, parent) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) el.setAttribute(k, v);
  if (parent) parent.appendChild(el);
  return el;
}

function arrowMarker(svg, id, color) {
  const defs = svg.querySelector("defs") || svgEl("defs", {}, svg);
  const m = svgEl("marker", { id, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" }, defs);
  svgEl("path", { d: "M0,0 L10,5 L0,10 z", fill: color }, m);
}

class SceneView {
  constructor(root, scene) {
    this.root = root;
    this.scene = scene;
    this.beat = 0;
    this.frame = 0;
    this.playing = true;
    this.items = {}; // element id -> [svg nodes]
    this.optional = new Set(); // ids that appear only when a beat shows them
    this.updaters = [];
    this.render();
  }

  register(id, node, optional = false) {
    if (!id) return;
    (this.items[id] = this.items[id] || []).push(node);
    if (optional) this.optional.add(id);
  }

  render() {
    const s = this.scene;
    this.root.innerHTML = `
      <div class="scene-panels"></div>
      <div class="scene-beat card flat">
        <div class="row between">
          <div class="row" style="gap:8px"><span class="badge" data-role="variant"></span><strong data-role="title"></strong></div>
          <div class="row" style="gap:6px">
            <button class="btn secondary small" data-act="prev" aria-label="Previous step">‹</button>
            <span class="small muted" data-role="count"></span>
            <button class="btn secondary small" data-act="next" aria-label="Next step">›</button>
            <button class="btn ghost small" data-act="play" aria-label="Pause animation">❚❚</button>
          </div>
        </div>
        <p data-role="text" style="margin:8px 0 6px"></p>
        <div class="scene-values" data-role="values"></div>
      </div>`;
    const panels = this.root.querySelector(".scene-panels");
    for (const p of s.panels) {
      const wrap = document.createElement("div");
      wrap.className = "scene-panel";
      panels.appendChild(wrap);
      if (p.kind === "mechanism") this.drawMechanism(wrap, p);
      else if (p.kind === "process") this.drawProcess(wrap, p);
      else this.drawDiagram(wrap, p);
    }
    this.root.querySelector('[data-act="prev"]').onclick = () => this.go(this.beat - 1);
    this.root.querySelector('[data-act="next"]').onclick = () => this.go(this.beat + 1);
    const play = this.root.querySelector('[data-act="play"]');
    play.onclick = () => {
      this.playing = !this.playing;
      play.textContent = this.playing ? "❚❚" : "▶";
      play.setAttribute("aria-label", this.playing ? "Pause animation" : "Play animation");
    };
    this.go(0);
    this.tick();
  }

  go(i) {
    const beats = this.scene.beats;
    this.beat = Math.max(0, Math.min(beats.length - 1, i));
    const b = beats[this.beat];
    const shown = new Set(beats.slice(0, this.beat + 1).flatMap((x) => x.show || []));
    const hl = new Set(b.highlight || []);
    for (const [id, nodes] of Object.entries(this.items)) {
      for (const n of nodes) {
        n.classList.toggle("scene-hidden", this.optional.has(id) && !shown.has(id));
        n.classList.toggle("scene-hl", hl.has(id) || (b.show || []).includes(id));
      }
    }
    const q = (r) => this.root.querySelector(`[data-role="${r}"]`);
    q("title").innerHTML = MathFmt.prose(b.title);
    q("text").innerHTML = MathFmt.prose(b.text);
    q("count").textContent = `${this.beat + 1} / ${beats.length}`;
    const v = q("variant");
    v.textContent = b.variant === "student" ? "your step" : b.variant === "correct" ? "correct" : "setup";
    v.className = `badge ${b.variant === "student" ? "danger" : b.variant === "correct" ? "success" : ""}`;
    q("values").innerHTML = (b.values || []).map((x) => `<span class="value-chip ${x.source === "student" ? "student" : ""}">${MathFmt.chip(x)}</span>`).join("");
  }

  tick() {
    if (!this.root.isConnected) return;
    if (this.playing) {
      this.frame += 1;
      for (const u of this.updaters) u(this.frame);
    }
    requestAnimationFrame(() => this.tick());
  }

  // --- mechanism -----------------------------------------------------------------------------------------

  drawMechanism(wrap, p) {
    const [x0, y0, x1, y1] = p.bounds;
    const pad = 0.12 * Math.max(x1 - x0, y1 - y0);
    const W = x1 - x0 + 2 * pad, H = y1 - y0 + 2 * pad;
    const svg = svgEl("svg", { viewBox: `${x0 - pad} ${-(y1 + pad)} ${W} ${H}`, class: "scene-svg", role: "img", "aria-label": "Animated mechanism" }, wrap);
    const unit = Math.max(W, H) / 60; // stroke unit
    for (const v of ["student", "correct", "neutral"]) arrowMarker(svg, `arr-${v}-${p.id}`, VARIANT_COLOR[v]);
    const f0 = p.frames[0];
    const pos = (f, id) => { const xy = f.points[id]; return [xy[0], -xy[1]]; };
    const layer = svgEl("g", {}, svg);
    const draws = [];
    const bodies = Object.fromEntries(p.bodies.map((b) => [b.id, b]));

    // ground: supports at pinned ground points, rails for prismatic guides
    const ground = p.bodies.find((b) => b.shape === "ground");
    for (const j of p.joints) {
      if (j.type === "pin" && ground && (j.b === ground.id || j.a === ground.id)) {
        const [x, y] = pos(f0, j.point);
        const s = unit * 2.2;
        const g = svgEl("g", { class: "scene-ground" }, layer);
        svgEl("path", { d: `M${x},${y} L${x - s},${y + 1.6 * s} L${x + s},${y + 1.6 * s} Z` }, g);
        for (let k = -1; k <= 1; k += 0.5) svgEl("line", { x1: x + k * s, y1: y + 1.6 * s, x2: x + k * s - s * 0.5, y2: y + 2.2 * s }, g);
      }
      if (j.type === "prismatic") {
        const [ax, ay] = pos(f0, j.guide[0]), [bx, by] = pos(f0, j.guide[1]);
        const dx = bx - ax, dy = by - ay, L = Math.hypot(dx, dy) || 1;
        svgEl("line", { x1: ax - dx / L * W, y1: ay - dy / L * W, x2: bx + dx / L * W, y2: by + dy / L * W, class: "scene-rail" }, layer);
      }
    }
    for (const b of p.bodies) {
      if (b.shape === "ground") continue;
      const g = svgEl("g", { class: `scene-body ${b.shape}` }, layer);
      this.register(b.id, g);
      if (b.shape === "disk") {
        const c = svgEl("circle", { r: b.radius }, g);
        const mark = svgEl("line", {}, g);
        const label = svgEl("text", { class: "scene-label body" }, g);
        label.textContent = b.label;
        draws.push((f) => {
          const [x, y] = pos(f, b.ref), a = -(f.angles[b.id] || 0);
          c.setAttribute("cx", x); c.setAttribute("cy", y);
          mark.setAttribute("x1", x); mark.setAttribute("y1", y);
          mark.setAttribute("x2", x + b.radius * Math.cos(a)); mark.setAttribute("y2", y + b.radius * Math.sin(a));
          label.setAttribute("x", x - b.radius * 0.55); label.setAttribute("y", y + b.radius * 0.6);
        });
      } else if (b.shape === "bar") {
        const outer = svgEl("polyline", { class: "bar-outer", "stroke-width": unit * 1.6 }, g);
        const inner = svgEl("polyline", { class: "bar-inner", "stroke-width": unit * 0.7 }, g);
        const label = svgEl("text", { class: "scene-label body" }, g);
        label.textContent = b.label;
        draws.push((f) => {
          const pts = b.points.map((id) => pos(f, id).join(",")).join(" ");
          outer.setAttribute("points", pts); inner.setAttribute("points", pts);
          const [x, y] = pos(f, b.points[b.points.length - 1]);
          label.setAttribute("x", x + unit * 2); label.setAttribute("y", y);
        });
      } else {
        const s = unit * 4;
        const rect = svgEl("rect", { width: 2 * s, height: s, rx: unit * 0.6 }, g);
        const label = svgEl("text", { class: "scene-label body" }, g);
        label.textContent = b.label;
        const fork = b.points.filter((id) => id !== b.ref);
        const forkLine = fork.length >= 2 ? svgEl("line", { class: "fork", "stroke-width": unit * 0.8 }, g) : null;
        draws.push((f) => {
          const [x, y] = pos(f, b.ref);
          rect.setAttribute("x", x - s); rect.setAttribute("y", y - s / 2);
          label.setAttribute("x", x + s + unit); label.setAttribute("y", y);
          if (forkLine) {
            const [ax, ay] = pos(f, fork[0]), [bx, by] = pos(f, fork[1]);
            forkLine.setAttribute("x1", ax); forkLine.setAttribute("y1", ay - (by - ay) * 0.6);
            forkLine.setAttribute("x2", bx); forkLine.setAttribute("y2", y + s / 2);
          }
        });
      }
    }
    // points with labels
    for (const [id, label] of Object.entries(p.labels)) {
      if (!label) continue;
      const g = svgEl("g", { class: "scene-point" }, layer);
      this.register(id, g);
      const c = svgEl("circle", { r: unit * 0.7 }, g);
      const t = svgEl("text", { class: "scene-label" }, g);
      MathFmt.svgText(t, label);
      draws.push((f) => {
        const [x, y] = pos(f, id);
        c.setAttribute("cx", x); c.setAttribute("cy", y);
        t.setAttribute("x", x + unit * 1.2); t.setAttribute("y", y - unit * 1.2);
      });
    }
    // velocity vectors
    const maxLen = Math.max(1e-9, ...p.vectors.map((v) => Math.max(...v.frames.map((f) => Math.hypot(...f)))));
    const scale = 0.24 * Math.max(W, H) / maxLen;
    for (const v of p.vectors) {
      const g = svgEl("g", { class: `scene-vector ${v.variant}` }, layer);
      this.register(v.id, g, v.variant !== "neutral");
      const line = svgEl("line", { stroke: VARIANT_COLOR[v.variant], "stroke-width": unit * 0.6, "marker-end": `url(#arr-${v.variant}-${p.id})` }, g);
      const t = svgEl("text", { class: "scene-label vec", fill: VARIANT_COLOR[v.variant], "text-anchor": "middle" }, g);
      MathFmt.svgText(t, v.label);
      draws.push((f, k) => {
        const [x, y] = pos(f, v.point);
        const [dx, dy] = v.frames[Math.min(k, v.frames.length - 1)];
        line.setAttribute("x1", x); line.setAttribute("y1", y);
        line.setAttribute("x2", x + dx * scale); line.setAttribute("y2", y - dy * scale);
        const side = v.variant === "student" ? 1 : -1; // labels on opposite sides of the arrow
        const len = Math.hypot(dx, dy) || 1;
        t.setAttribute("x", x + dx * scale * 0.55 + side * (-dy / len) * unit * 2.4);
        t.setAttribute("y", y - dy * scale * 0.55 - side * (dx / len) * unit * 2.4);
      });
    }
    const n = p.frames.length;
    const show = (k) => { const i = Math.floor(k / 2) % (2 * n - 2); const idx = i < n ? i : 2 * n - 2 - i; draws.forEach((d) => d(p.frames[idx], idx)); };
    show(0);
    this.updaters.push(show);
  }

  // --- process schematic -----------------------------------------------------------------------------------

  drawProcess(wrap, p) {
    const svg = svgEl("svg", { viewBox: "-10 -8 420 316", class: "scene-svg", role: "img", "aria-label": "Process schematic" }, wrap);
    arrowMarker(svg, `flow-${p.id}`, "var(--muted)");
    const X = (c) => c.x * 4, Y = (c) => c.y * 3;
    const comps = Object.fromEntries(p.components.map((c) => [c.id, c]));
    const states = Object.fromEntries(p.states.map((s) => [s.id, s]));
    for (const s of p.streams) {
      const a = comps[s.source], b = comps[s.target];
      const mx = X(a), my = Y(b);
      const path = svgEl("path", { d: `M${X(a)},${Y(a)} L${mx},${my} L${X(b)},${Y(b)}`, class: `scene-stream ${s.variant}`, "marker-end": `url(#flow-${p.id})` }, svg);
      this.register(s.id, path, s.variant !== "neutral");
      if (s.label || s.state) {
        const st = s.state ? states[s.state] : null;
        const g = svgEl("g", { class: "scene-state" }, svg);
        this.register(s.id, g, s.variant !== "neutral");
        if (st) this.register(st.id, g);
        // label on the longer leg of the elbow: right of a vertical leg, above a horizontal one
        const vertical = Math.abs(Y(b) - Y(a)) >= Math.abs(X(b) - X(a));
        const lx = vertical ? X(a) + 7 : (mx + X(b)) / 2, ly = vertical ? (Y(a) + my) / 2 + 4 : my - 8;
        const t = svgEl("text", { x: lx, y: ly, class: "scene-label", "text-anchor": vertical ? "start" : "middle" }, g);
        MathFmt.svgText(t, st ? `${st.label}: ${st.values.map((v) => `${v.text ?? v.symbolic} ${v.unit === "1" ? "" : v.unit}`).join(", ")}` : s.label);
      }
    }
    for (const c of p.components) {
      const g = svgEl("g", { class: `scene-comp ${c.type}`, transform: `translate(${X(c)},${Y(c)})` }, svg);
      this.register(c.id, g);
      const shapes = {
        tank: () => svgEl("rect", { x: -26, y: -18, width: 52, height: 36, rx: 6 }, g),
        pump: () => { svgEl("circle", { r: 14 }, g); svgEl("path", { d: "M-8,-10 L12,0 L-8,10 Z", class: "inner" }, g); },
        turbine: () => svgEl("path", { d: "M-16,-10 L16,-20 L16,20 L-16,10 Z" }, g),
        compressor: () => svgEl("path", { d: "M-16,-20 L16,-10 L16,10 L-16,20 Z" }, g),
        nozzle: () => svgEl("path", { d: "M-10,-12 L10,-20 L10,20 L-10,12 Z" }, g),
        combustor: () => svgEl("rect", { x: -30, y: -14, width: 60, height: 28, rx: 12 }, g),
        heat_exchanger: () => { svgEl("rect", { x: -22, y: -14, width: 44, height: 28, rx: 4 }, g); svgEl("path", { d: "M-18,0 l6,-8 l6,16 l6,-16 l6,16 l6,-8", class: "inner" }, g); },
        valve: () => svgEl("path", { d: "M-12,-8 L12,8 L12,-8 L-12,8 Z" }, g),
      };
      (shapes[c.type] || (() => svgEl("rect", { x: -24, y: -12, width: 48, height: 24, rx: 4 }, g)))();
      const t = svgEl("text", { y: 32, "text-anchor": "middle", class: "scene-label" }, g);
      t.textContent = c.label;
    }
    this.updaters.push((k) => svg.querySelectorAll(".scene-stream").forEach((el) => el.setAttribute("stroke-dashoffset", -k * 0.6)));
  }

  // --- state diagram -----------------------------------------------------------------------------------------

  drawDiagram(wrap, p) {
    const W = 400, H = 300, m = { l: 52, r: 16, t: 14, b: 40 };
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, class: "scene-svg", role: "img", "aria-label": `${p.y_label} over ${p.x_label}` }, wrap);
    const all = [...p.points.map((q) => q.xy), ...p.lines.flatMap((l) => l.path)];
    let [xa, xb] = [Math.min(...all.map((q) => q[0])), Math.max(...all.map((q) => q[0]))];
    let [ya, yb] = [Math.min(...all.map((q) => q[1])), Math.max(...all.map((q) => q[1]))];
    const px = (xb - xa || 1) * 0.15, py = (yb - ya || 1) * 0.15;
    xa -= px; xb += px; ya -= py; yb += py;
    const sx = (x) => m.l + (x - xa) / (xb - xa) * (W - m.l - m.r);
    const sy = (y) => H - m.b - (y - ya) / (yb - ya) * (H - m.t - m.b);
    const axes = svgEl("g", { class: "scene-axes" }, svg);
    svgEl("line", { x1: m.l, y1: H - m.b, x2: W - m.r, y2: H - m.b }, axes);
    svgEl("line", { x1: m.l, y1: m.t, x2: m.l, y2: H - m.b }, axes);
    for (let i = 0; i <= 4; i++) {
      const yv = ya + (yb - ya) * i / 4, xv = xa + (xb - xa) * i / 4;
      svgEl("text", { x: m.l - 6, y: sy(yv) + 4, "text-anchor": "end", class: "tick" }, axes).textContent = +yv.toPrecision(3);
      svgEl("text", { x: sx(xv), y: H - m.b + 14, "text-anchor": "middle", class: "tick" }, axes).textContent = +xv.toPrecision(2);
    }
    MathFmt.svgText(svgEl("text", { x: (W + m.l) / 2, y: H - 6, "text-anchor": "middle", class: "scene-label" }, axes), p.x_label);
    MathFmt.svgText(svgEl("text", { x: 12, y: H / 2, transform: `rotate(-90 12 ${H / 2})`, "text-anchor": "middle", class: "scene-label" }, axes), p.y_label);
    for (const l of p.lines) {
      const d = l.path.map((q, i) => `${i ? "L" : "M"}${sx(q[0])},${sy(q[1])}`).join(" ");
      const path = svgEl("path", { d, class: `scene-line ${l.variant}`, stroke: VARIANT_COLOR[l.variant] }, svg);
      this.register(l.id, path, l.variant !== "neutral");
    }
    for (const q of p.points) {
      const g = svgEl("g", { class: `scene-dpoint ${q.variant}` }, svg);
      this.register(q.id, g, q.variant !== "neutral");
      svgEl("circle", { cx: sx(q.xy[0]), cy: sy(q.xy[1]), r: 5, fill: VARIANT_COLOR[q.variant] }, g);
      MathFmt.svgText(svgEl("text", { x: sx(q.xy[0]) + 8, y: sy(q.xy[1]) - 6, class: "scene-label" }, g), q.label);
    }
  }
}
