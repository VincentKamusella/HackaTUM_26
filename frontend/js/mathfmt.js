// Formula rendering: plain engineering notation → LaTeX → KaTeX (vendored in /vendor/katex).
//   "T_H4 = T3 · (p_H4/p_c)^((γ−1)/γ) = 444 K"  →  T_{H4} = T_3 (p_{H4}/p_c)^{(γ−1)/γ} with real fractions
// Rules: name_sub → subscript (upright), single-letter state variables with digits (T3, p2, s3) → T₃,
// Greek names and letters, a/b → \frac, ^ → superscript, units after numbers upright, cp → c_p.
// Anything the parser cannot read is shown as text with subscripts, never as raw code.
const MathFmt = (() => {
  const GREEK = {
    alpha: "\\alpha", beta: "\\beta", gamma: "\\gamma", delta: "\\delta", Delta: "\\Delta", eta: "\\eta",
    theta: "\\theta", kappa: "\\kappa", lambda: "\\lambda", mu: "\\mu", nu: "\\nu", rho: "\\rho", sigma: "\\sigma",
    tau: "\\tau", phi: "\\varphi", psi: "\\psi", omega: "\\omega", Omega: "\\Omega", pi: "\\pi", epsilon: "\\varepsilon",
  };
  const GREEK_CHARS = {
    α: "alpha", β: "beta", γ: "gamma", δ: "delta", Δ: "Delta", η: "eta", θ: "theta", κ: "kappa", λ: "lambda",
    μ: "mu", ν: "nu", ρ: "rho", σ: "sigma", τ: "tau", φ: "phi", ψ: "psi", ω: "omega", Ω: "Omega", π: "pi", ε: "epsilon",
  };
  const FUNCS = { sqrt: 1, sin: 1, cos: 1, tan: 1, asin: 1, acos: 1, atan: 1, exp: 1, log: 1, ln: 1, abs: 1 };
  const UNITS = new Set(["K", "kJ", "J", "MJ", "kg", "g", "m", "cm", "mm", "km", "s", "min", "h", "Pa", "kPa", "MPa",
    "hPa", "bar", "W", "kW", "MW", "N", "kN", "rad", "L", "°C", "%"]);
  // single-letter bases whose trailing digits are a state index (T3 → T₃); H4, O3, A, B stay as names
  const STATE_VARS = new Set(["T", "p", "P", "v", "V", "h", "s", "u", "w", "q", "Q", "W", "c", "m", "x", "r", "a", "z"]);
  const SPECIAL = { cp: "c_p", cv: "c_v", R: "R" };
  const SUBDIGITS = { "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9" };
  const SUPDIGITS = { "²": "^2", "³": "^3" };

  function normalize(s) {
    return String(s)
      .replace(/[·×]/g, "*").replace(/[−–]/g, "-").replace(/⋅/g, "*")
      .replace(/([A-Za-zͰ-Ͽ])([₀-₉]+)/g, (_, a, d) => `${a}_${[...d].map((c) => SUBDIGITS[c]).join("")}`)
      .replace(/[²³]/g, (c) => SUPDIGITS[c])
      .replace(/,?\s*⊥/g, ",perp")
      .replace(/[α-ωΑ-Ω]([A-Za-z])?/g, (m, next) => {
        const g = GREEK_CHARS[m[0]];
        return g ? `${g}${next ? ` ${next}` : ""}` : m;
      });
  }

  // --- tokenizer ---------------------------------------------------------------------------------------------
  function tokenize(s) {
    const toks = [];
    let i = 0;
    while (i < s.length) {
      const c = s[i];
      if (/\s/.test(c)) { i++; continue; }
      let m;
      if ((m = /^\d+(?:[.,]\d+)?(?:[eE]-?\d+)?/.exec(s.slice(i))) && !(c === "," )) {
        toks.push({ t: "num", v: m[0].replace(",", ".") }); i += m[0].length; continue;
      }
      if ((m = /^°C|^%/.exec(s.slice(i)))) { toks.push({ t: "id", v: m[0] }); i += m[0].length; continue; }
      if ((m = /^[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*(?:,[a-z]{1,4}(?![A-Za-z0-9]))?/.exec(s.slice(i)))) {
        // ",s" belongs to the name only after a subscript: T_H4,s
        let v = m[0];
        if (v.includes(",") && !v.split(",")[0].includes("_")) v = v.split(",")[0];
        toks.push({ t: "id", v }); i += v.length; continue;
      }
      if ("+-*/^()=".includes(c)) { toks.push({ t: c }); i++; continue; }
      if (c === "≈" || c === "≠" || c === "≤" || c === "≥" || c === "<" || c === ">") { toks.push({ t: "rel", v: c }); i++; continue; }
      throw new Error(`unexpected ${c}`);
    }
    return toks;
  }

  // --- names -----------------------------------------------------------------------------------------------
  function sub(text) {
    return `_{\\mathrm{${text.replace(/,/g, ",\\,").replace(/perp/g, "\\perp")}}}`;
  }

  function nameTex(v) {
    if (SPECIAL[v]) return SPECIAL[v];
    if (GREEK[v]) return GREEK[v];
    const parts = v.split("_");
    let base = parts[0];
    let rest = parts.slice(1).join(",").replace(/^([A-Za-z]+\d+)s$/, "$1,s"); // T_H4s → T_{H4,s}
    if (!rest) {
      const m = /^([A-Za-z])(\d+)$/.exec(base);
      if (m && STATE_VARS.has(m[1])) { base = m[1]; rest = m[2]; }
      const g = /^(alpha|beta|gamma|delta|eta|theta|kappa|lambda|mu|rho|sigma|tau|phi|psi|omega|epsilon)(\d+)$/.exec(base);
      if (g) { base = g[1]; rest = g[2]; }
    }
    const b = GREEK[base] || SPECIAL[base] || (base.length > 1 ? `\\mathit{${base}}` : base);
    return rest ? `${b}${sub(rest)}` : b;
  }

  // --- parser ----------------------------------------------------------------------------------------------
  function parse(toks) {
    let i = 0;
    const peek = () => toks[i];
    const eat = (t) => { if (!peek() || peek().t !== t) throw new Error(`expected ${t}`); return toks[i++]; };
    const strip = (n) => (n.paren ? n.inner : n.tex);

    function unit() {
      // after a number: K, kJ/kg, kJ/(kg K), m/s^2, rad/s
      let out = "";
      const isUnit = (t) => t && t.t === "id" && UNITS.has(t.v);
      if (!isUnit(peek())) return "";
      while (peek()) {
        const t = peek();
        if (isUnit(t)) { out += (out && !/[/(]$/.test(out) ? "\\," : "") + t.v.replace("%", "\\%").replace("°", "^\\circ "); i++; }
        else if (t.t === "/" && (isUnit(toks[i + 1]) || (toks[i + 1] && toks[i + 1].t === "(" && isUnit(toks[i + 2])))) { out += "/"; i++; }
        else if (t.t === "(" && out.endsWith("/") && isUnit(toks[i + 1])) { out += "("; i++; }
        else if (t.t === ")" && out.includes("(") && !out.endsWith(")")) { out += ")"; i++; }
        else if (t.t === "^" && toks[i + 1] && toks[i + 1].t === "num") { out += `^{${toks[i + 1].v}}`; i += 2; }
        else break;
      }
      return `\\,\\mathrm{${out}}`;
    }

    function primary() {
      const t = peek();
      if (!t) throw new Error("end");
      if (t.t === "num") { i++; return { tex: t.v + unit() }; }
      if (t.t === "(") {
        i++;
        const e = expr();
        eat(")");
        return { tex: `\\left(${e.tex}\\right)`, paren: true, inner: e.tex };
      }
      if (t.t === "id") {
        i++;
        if (FUNCS[t.v] && peek() && peek().t === "(") {
          i++;
          const e = expr();
          eat(")");
          if (t.v === "sqrt") return { tex: `\\sqrt{${e.tex}}` };
          if (t.v === "abs") return { tex: `\\left|${e.tex}\\right|` };
          if (t.v === "log" || t.v === "ln") return { tex: `\\ln\\left(${e.tex}\\right)` };
          return { tex: `\\${t.v === "asin" || t.v === "acos" || t.v === "atan" ? `operatorname{${t.v}}` : t.v}\\left(${e.tex}\\right)` };
        }
        return { tex: nameTex(t.v) };
      }
      throw new Error(`unexpected ${t.t}`);
    }
    function power() {
      const b = primary();
      if (peek() && peek().t === "^") {
        i++;
        const neg = peek() && peek().t === "-" ? (i++, "-") : "";
        const e = power();
        return { tex: `{${b.tex}}^{${neg}${strip(e)}}` };
      }
      return b;
    }
    function unary() {
      if (peek() && peek().t === "-") { i++; return { tex: `-${unary().tex}` }; }
      return power();
    }
    function term() {
      let left = unary();
      for (;;) {
        const t = peek();
        if (!t) break;
        if (t.t === "*") { i++; left = { tex: `${left.tex} \\cdot ${unary().tex}` }; }
        else if (t.t === "/") { i++; const r = unary(); left = { tex: `\\frac{${strip(left)}}{${strip(r)}}` }; }
        else if (t.t === "num" || t.t === "id" || t.t === "(") { left = { tex: `${left.tex}\\,${unary().tex}` }; } // implicit
        else break;
      }
      return left;
    }
    function expr() {
      let left = term();
      while (peek() && (peek().t === "+" || peek().t === "-")) {
        const op = toks[i++].t;
        left = { tex: `${left.tex} ${op} ${term().tex}` };
      }
      return left;
    }
    const sides = [expr().tex];
    while (peek() && (peek().t === "=" || peek().t === "rel")) {
      const r = toks[i++];
      sides.push(r.t === "=" ? "=" : { "≈": "\\approx", "≠": "\\neq", "≤": "\\le", "≥": "\\ge", "<": "<", ">": ">" }[r.v]);
      sides.push(expr().tex);
    }
    if (i < toks.length) throw new Error("trailing");
    return sides.join(" ");
  }

  // --- public ------------------------------------------------------------------------------------------------
  const SEPARATORS = /(,?\s+(?:so|and|then|thus|hence|with|because|gives|i\.e\.|not|or)\s+|,\s+|;\s+)/;

  function toTex(plain) {
    return String(plain).split(SEPARATORS).map((part, k) => {
      if (k % 2 === 1) return `\\text{${part.replace(/\s+/g, " ")}}`;
      if (!part.trim()) return "";
      try { return parse(tokenize(normalize(part))); }
      catch { return inlineTex(part); }
    }).join("");
  }

  // prose fallback inside TeX: words stay text, names get subscripts
  function inlineTex(text) {
    const parts = String(text).split(/([A-Za-zͰ-Ͽ][A-Za-z0-9Ͱ-Ͽ₀-₉]*(?:_[A-Za-z0-9]+)+(?:,\s*(?:[a-z]{1,4}\b|⊥))?|[Ͱ-Ͽ][₀-₉]*|[·⊥])/);
    return parts.map((p, k) => {
      if (k % 2) return p === "·" ? "\\cdot " : p === "⊥" ? "\\perp " : nameTex(normalize(p));
      return p ? `\\text{${p.replace(/[\\{}$&#^_%~]/g, "")}}` : "";
    }).join("");
  }

  function render(tex, display = false) {
    if (typeof katex === "undefined") return esc(tex);
    return katex.renderToString(tex, { throwOnError: false, displayMode: display, strict: "ignore" });
  }

  // a whole formula line (student step, corrected step, sheet expression)
  function formula(plain, display = false) { return render(toTex(plain), display); }

  // a sheet name: v_B_student → v_B (yours); T_H4_alt → T_H4 (2nd path)
  function nameHtml(name) {
    const tags = { student: "yours", alt: "2nd path", ratio: "2nd path", official: "official", wrong: "wrong" };
    const parts = String(name).split("_");
    const tag = tags[parts[parts.length - 1]];
    const base = tag ? parts.slice(0, -1).join("_") : name;
    return render(nameTex(normalize(base))) + (tag ? ` <span class="muted small">(${tag})</span>` : "");
  }

  // prose: escape, then render names with subscripts (T_H4,s · η_s · w_t · ω₁ · T3) and inline formulas a/b
  const NAME = /([A-Za-zͰ-Ͽ][A-Za-z0-9Ͱ-Ͽ]*(?:_[A-Za-z0-9]+)+(?:,[a-z]{1,3}\b)?|[A-Za-zͰ-Ͽ][₀-₉]+|\b[TpPvVhsuwqQW]\d\b|\bc[pv]\b)/g;
  function prose(text) {
    const s = String(text ?? "");
    let out = "", last = 0;
    for (const m of s.matchAll(NAME)) {
      out += esc(s.slice(last, m.index)) + render(nameTex(normalize(m[0])));
      last = m.index + m[0].length;
    }
    return out + esc(s.slice(last));
  }

  // SVG text: "v_B = ω₁·r" → tspans with lowered subscripts (KaTeX cannot render inside SVG text)
  function svgText(el, text) {
    while (el.firstChild) el.removeChild(el.firstChild);
    const s = String(text ?? "");
    const re = /([A-Za-zͰ-Ͽ])(?:_([A-Za-z0-9,]+)|([₀-₉]+))/g;
    let last = 0;
    const add = (t, subText) => {
      if (t) el.appendChild(document.createTextNode(t));
      if (subText) {
        const ts = document.createElementNS("http://www.w3.org/2000/svg", "tspan");
        ts.setAttribute("baseline-shift", "sub");
        ts.setAttribute("font-size", "75%");
        ts.textContent = subText;
        el.appendChild(ts);
      }
    };
    for (const m of s.matchAll(re)) {
      add(s.slice(last, m.index) + m[1], m[2] || [...m[3]].map((c) => SUBDIGITS[c]).join(""));
      last = m.index + m[0].length;
    }
    add(s.slice(last).replace(/\*/g, "·"));
  }

  // unit string → TeX: "kJ/(kg K)" → \,\mathrm{kJ/(kg\,K)}, "°C" → \,^\circ\mathrm{C}, "1" → ""
  function unitTex(unit) {
    const u = String(unit || "").trim();
    if (!u || u === "1" || u === "-") return "";
    if (u === "°C") return "\\,{}^\\circ\\mathrm{C}";
    if (u === "%") return "\\,\\%";
    return `\\,\\mathrm{${u.replace(/\s+/g, "\\,").replace(/\^(\d)/g, "^{$1}").replace(/²/g, "^{2}").replace(/³/g, "^{3}")}}`;
  }

  // a sheet value {text | symbolic, unit} → rendered number or formula with its unit
  function valueHtml(v) {
    if (!v) return "";
    const body = v.text != null ? String(v.text) : toTex(v.symbolic ?? "");
    return render(`${body}${unitTex(v.unit)}`);
  }

  // "name = value" chip content
  function chip(v) { return `${nameHtml(v.name)} = ${valueHtml(v)}`; }

  return { toTex, formula, nameHtml, prose, render, svgText, valueHtml, chip, unitTex, nameTex: (v) => nameTex(normalize(v)) };
})();
