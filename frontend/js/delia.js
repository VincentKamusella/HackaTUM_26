// Delia, the tutor's mascot: a sumi-e brush Δ (the difference she finds). Pure SVG + CSS (css/delia.css).
// States: idle · listen (you type) · think (agent works) · found (wrong step located) · explain · done (gap closed) · unsure.
//   Delia.svg(state, { drawn, still })  → markup
//   Delia.mount(el, state)              → replaces el's content, restarts the animation
const Delia = (() => {
  const STATES = ["idle", "listen", "think", "found", "explain", "done", "unsure"];
  let n = 0;

  function svg(state = "idle", { drawn = false, still = false, label = "Delia" } = {}) {
    if (!STATES.includes(state)) state = "idle";
    const id = `dl${++n}`;
    const petals = [0, 45, 90, 135, 180, 225, 270, 315]
      .map((a) => `<ellipse class="petal red opt" cx="100" cy="92" rx="5" ry="8" style="--a:${a}deg"/>`).join("");
    return `<svg class="d s-${state}${drawn ? " drawn" : ""}${still ? " still" : ""}" viewBox="0 0 200 160" role="img" aria-label="${label}">
  <path class="enso ink opt" d="M100 24 A68 68 0 1 1 46 46" pathLength="1" stroke-width="5"/>
  ${petals}
  <g class="fig">
    <path class="body ink" d="M58 136 Q80 78 100 38 Q122 84 146 132 Q100 144 54 136" pathLength="1" stroke-width="11"/>
    <path class="ink" d="M62 134 Q100 128 138 134" stroke-width="4" opacity=".45"/>
    <g class="eyes"><circle class="dot pup" cx="90" cy="102" r="5"/><circle class="dot pup" cx="111" cy="102" r="5"/></g>
    <path class="ink happy opt" d="M84 103 Q90 96 96 103 M105 103 Q111 96 117 103" stroke-width="3"/>
    <path class="ink mouth" d="M95 116 Q100 119 106 116" stroke-width="2.5"/>
    <path class="ink grin opt" d="M92 113 Q100 124 108 113" stroke-width="3"/>
    <path class="ink wavy opt" d="M93 117 q3 -3 5 0 q3 3 5 0 q3 -3 5 0" stroke-width="2.2"/>
  </g>
  <g class="dots opt">${[0, 1, 2].map((i) => `<circle class="dot" cx="${90 + i * 10}" cy="152" r="2.6"/>`).join("")}</g>
  ${[0, 1, 2].map((i) => `<path class="drop dot opt" style="animation-delay:${i * 0.7}s" d="M${156 + i * 9} ${30 + i * 6} q4 7 0 10 q-4 -3 0 -10"/>`).join("")}
  <g class="seal opt"><rect class="red" x="152" y="14" width="30" height="30"/><text x="167" y="36" text-anchor="middle" font-family="'Shippori Mincho',serif" font-weight="800" font-size="21" fill="#f4efe4">Δ</text></g>
  <path class="ring ink opt" d="M128 70 a16 13 -10 1 1 -2 -1" pathLength="1" style="stroke:var(--red)" stroke-width="3"/>
  <g class="spl opt"><circle class="red" cx="146" cy="52" r="3"/><circle class="dot" cx="138" cy="46" r="2"/><circle class="red" cx="186" cy="54" r="2.5"/><circle class="dot" cx="150" cy="62" r="1.6"/></g>
  <g class="write opt"><clipPath id="${id}"><rect x="138" y="64" width="56" height="26"/></clipPath>
    <text class="dot" x="140" y="83" clip-path="url(#${id})" font-family="'Shippori Mincho',serif" font-weight="700" font-size="14">v = ω·r</text></g>
  <path class="under ink opt" d="M140 90 Q164 86 190 91" pathLength="1" style="stroke:var(--red)" stroke-width="3"/>
  <path class="sweat dot opt" d="M136 70 q4 7 0 10 q-4 -3 0 -10"/>
  <text class="q dot opt" x="140" y="44" font-family="'Shippori Mincho',serif" font-weight="800" font-size="30">?</text>
</svg>`;
  }

  function mount(el, state, opts) {
    if (el) el.innerHTML = svg(state, opts);
  }

  return { STATES, svg, mount };
})();
