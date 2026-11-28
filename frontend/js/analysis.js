// Error-analysis page: upload, result (steps, explanation, verification, map path, sheet) and the animation.
let COURSE, USER;

const CATEGORY = {
  gap: "missing prerequisite", misconception: "misconception", slip: "calculation slip", follow_on: "follow-on error",
  wrong_assumption: "wrong assumption", wrong_table_value: "wrong table value", units: "units", reading: "reading",
};
const CHECK_NAME = {
  paths_agree: "second independent path", official: "official solution", simulation: "mechanism simulation",
  sanity: "physics plausibility", blind_solver: "independent solver",
};


// Delia on this page: every .delia-stage shows the same state, with one line of what she is doing.
let deliaTimer;
function delia(state, says, drawn = false) {
  if (typeof Delia === "undefined") return;
  clearTimeout(deliaTimer);
  document.querySelectorAll(".delia-stage").forEach((el) => { el.dataset.delia = state; Delia.mount(el, state, { drawn, label: `Delia, ${state}` }); });
  const line = document.getElementById("delia-says");
  if (line && says) line.textContent = says;
}

function deliaFor(d) {
  if (d.status === "correct") return delia("done", "No error found. Your solution holds up.");
  if (d.status !== "error" || !d.verified) return delia("unsure", "I could not verify this with confidence. A tutor should have a look.");
  delia("found", `Found it: step ${d.analysis?.error_step ?? "?"}.`);
  deliaTimer = setTimeout(() => delia("explain", "Here is why, on your own example."), 2600);
}

function renderResult(d) {
  const a = d.analysis || {};
  document.getElementById("result").classList.remove("hidden");
  const statusBadge = d.status === "error" ? `<span class="badge danger">error found</span>`
    : d.status === "correct" ? `<span class="badge success">correct</span>` : `<span class="badge warn">unclear</span>`;
  const verified = d.verified
    ? `<span class="badge success">verified</span>`
    : `<span class="badge warn">not verified – a tutor should check</span>`;
  const checks = (d.checks?.checks || []).map((c) => `<li class="${c.passed ? "" : "fail"}">
      ${esc(CHECK_NAME[c.kind] || c.kind)}${c.expect === "fails" ? " (your value)" : ""}: ${MathFmt.nameHtml(c.a)}
      <span class="muted">${MathFmt.prose(c.detail || "")}</span></li>`).join("");
  const path = (d.path || []).map((p, i) => `${i ? `<span class="sep">→</span>` : ""}
      <span class="badge ${i === d.path.length - 1 ? "danger" : ""}">${esc(p.title)}</span>
      ${p.status === "proposed" ? `<span class="badge warn" title="Added by the agent, not yet confirmed by the teaching team">new · unconfirmed</span>` : ""}`).join("");
  const reading = (d.reading || []).map((r) => `<li><strong>${esc(r.where)}</strong>: “${MathFmt.prose(r.reading_1)}” or “${MathFmt.prose(r.reading_2)}”?</li>`).join("");

  document.getElementById("ea-left").innerHTML = `
    <div class="row between"><div class="row" style="gap:10px;align-items:center"><div class="delia-stage" style="width:72px;height:58px"></div><h3 style="margin:0">What happened</h3></div><div class="row" style="gap:6px">${statusBadge}${verified}
      <span class="badge">${d.engine === "offline" ? "worked example" : "Claude"}</span></div></div>
    ${reading ? `<div class="card flat" style="margin-top:10px;background:var(--warn-soft)"><strong>Please confirm what you wrote</strong>
      <ul class="small" style="margin:6px 0 0">${reading}</ul></div>` : ""}
    <ol class="ea-steps">${(d.steps || []).map((s) => `<li class="${s.verdict}"><span class="n">${s.n}</span>
      <span class="ea-formula">${MathFmt.formula(s.text)}</span><span class="small">${s.verdict === "wrong" ? "✗ here" : s.verdict === "follow_on" ? "follows" : s.verdict === "correct" ? "✓" : "?"}</span></li>`).join("")}</ol>
    ${d.status === "error" ? `
    <div class="ea-explain">
      <section class="student"><h4>Step ${esc(a.error_step)} · ${esc(CATEGORY[a.category] || a.category || "")}</h4><p>${MathFmt.prose(a.student_did)}</p></section>
      <section class="student"><h4>Your thought</h4><p>${MathFmt.prose(a.hidden_assumption)}</p></section>
      <section class="student"><h4>Why it fails here</h4><p>${MathFmt.prose(a.why_wrong)}</p></section>
      <section class="correct"><h4>Why the right approach works</h4><p>${MathFmt.prose(a.why_right)}</p></section>
      <section class="correct"><h4>Corrected step</h4><p class="ea-formula">${MathFmt.formula(a.correct_step)}</p></section>
    </div>
    <div class="scene-values" style="margin-top:10px">${(a.values || []).map((v) => `<span class="value-chip ${v.source === "student" ? "student" : ""}">
      ${MathFmt.chip(v)}</span>`).join("")}</div>` : `<p>${MathFmt.prose(a.why_right || "")}</p>`}
    <h4 style="margin:16px 0 4px">On your knowledge map</h4>
    ${path ? `<div class="ea-path">${path}</div>` : `<p class="small muted">Not placed${d.placement ? `: ${esc(d.placement)}` : ""}.</p>`}
    <h4 style="margin:16px 0 4px">How the agent checked itself</h4>
    <ul class="ea-checks">${checks || `<li class="fail">no checks</li>`}</ul>
    <details style="margin-top:12px"><summary class="small">Calculation sheet (${(d.sheet || []).length} entries, all computed by the backend)</summary>
      <table class="ea-sheet"><tr><th>name</th><th>value</th><th>from</th><th>source</th></tr>
      ${(d.sheet || []).map((q) => `<tr><td>${MathFmt.nameHtml(q.name)}</td><td>${MathFmt.valueHtml(q)}</td><td>${q.expr === "symbol" ? `<span class="muted">given</span>` : MathFmt.formula(q.expr)}</td><td>${esc(q.source)}</td></tr>`).join("")}</table>
    </details>`;

  const right = document.getElementById("ea-right");
  if (d.scene && d.scene.panels && d.scene.panels.length) {
    right.innerHTML = `<h3 style="margin-top:0">${esc(d.scene.title)}</h3><div id="scene-root"></div>`;
    new SceneView(document.getElementById("scene-root"), d.scene);
  } else {
    right.innerHTML = `<h3 style="margin-top:0">Animation</h3><p class="small muted">No animation passed the checks${
      (d.scene_problems || []).length ? `: ${esc(d.scene_problems.join("; "))}` : ""}.</p>`;
  }
  deliaFor(d);
  document.getElementById("result").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function loadProposals() {
  const card = document.getElementById("proposals-card");
  if (!["lecturer", "tutor"].includes(COURSE.my_role)) return;
  card.classList.remove("hidden");
  const items = await api(`/courses/${COURSE.id}/concept-proposals`);
  document.getElementById("proposals").innerHTML = items.length ? items.map((p) => `
    <div class="proposal">
      <div class="row between"><strong>${esc(p.title)}</strong><span class="badge">${plural(p.evidence_count, "student")}</span></div>
      <div class="small muted">under ${p.parents.map((x) => esc(x.title)).join(", ")} · ${MathFmt.prose(p.reason)}</div>
      ${p.typical_mistake ? `<div class="small">Typical mistake: ${MathFmt.prose(p.typical_mistake)}</div>` : ""}
      ${p.most_similar ? `<div class="small muted">Most similar existing node: ${esc(p.most_similar.title)} (${p.most_similar.score})</div>` : ""}
      <div class="row" style="gap:6px;margin-top:6px">
        <button class="btn small" data-review="confirm" data-id="${p.id}">Confirm</button>
        ${p.most_similar ? `<button class="btn secondary small" data-review="merge" data-id="${p.id}" data-into="${p.most_similar.id}">Merge into “${esc(p.most_similar.title)}”</button>` : ""}
        <button class="btn ghost small" data-review="reject" data-id="${p.id}">Reject</button>
      </div>
    </div>`).join("") : `<p class="empty">Nothing to review.</p>`;
}

(async () => {
  const { user, course } = await requireCourse();
  USER = user;
  COURSE = course;
  const staff = ["lecturer", "tutor"].includes(course.my_role);
  renderShell(user, course, [
    { href: staff ? "/pages/lecturer.html" : "/pages/student.html", label: "Back to the course", icon: "home" },
    { href: "/pages/analysis.html", label: "Error analysis", icon: "sparkles" },
  ]);
  delia("idle", "She finds the exact step where it goes wrong.", true);
  for (const id of ["ea-task", "ea-text"]) {
    const el = document.getElementById(id);
    el.addEventListener("input", () => { if (document.getElementById("delia-main")?.dataset.delia !== "listen") delia("listen", "Reading along…"); });
    el.addEventListener("blur", () => { if (document.getElementById("delia-main")?.dataset.delia === "listen") delia("idle", "Ready when you are."); });
  }
  await loadProposals();

  const params = new URLSearchParams(location.search);
  if (params.get("id")) renderResult(await api(`/analyses/${params.get("id")}`));

  document.querySelectorAll("[data-demo]").forEach((b) => b.addEventListener("click", () => withBusy(b, async () => {
    try {
      delia("think", "Solving it myself and checking every number…");
      renderResult(await api(`/courses/${COURSE.id}/analyses/demo/${b.dataset.demo}`, { method: "POST" }));
      await loadProposals();
    } catch (e) { delia("unsure", "Something went wrong. Try again."); toast(e.message, "error"); }
  })));

  document.getElementById("ea-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    withBusy(document.getElementById("ea-go"), async () => {
      const form = new FormData();
      form.append("task_text", document.getElementById("ea-task").value);
      form.append("text", document.getElementById("ea-text").value);
      for (const f of document.getElementById("ea-files").files) form.append("files", f);
      const task = params.get("task");
      delia("think", "Reading your solution twice, then solving it myself…");
      try {
        const res = task
          ? await api(`/exam-tasks/${task}/analyse`, { method: "POST", form })
          : await api(`/courses/${COURSE.id}/analyses`, { method: "POST", form });
        renderResult(res);
        await loadProposals();
      } catch (e) { delia("unsure", e.message); toast(e.message, "error"); }
    });
  });

  document.getElementById("proposals").addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-review]");
    if (!b) return;
    try {
      await api(`/courses/${COURSE.id}/concept-proposals/${b.dataset.id}`, {
        method: "POST", body: { action: b.dataset.review, into: b.dataset.into ? Number(b.dataset.into) : null },
      });
      toast(`Node ${b.dataset.review === "merge" ? "merged" : b.dataset.review + "ed"}`);
      await loadProposals();
    } catch (e) { toast(e.message, "error"); }
  });
})();
