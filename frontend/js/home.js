// Student home: not a dashboard. One recommended next step, where to continue, the source behind it,
// and a quiet line of progress ("2 concepts need another look"), never a score.
// Data: GET /me/focus (open problems, readiness, next steps), /tutor/sessions (chats), /concept-map (node states).
const Home = {
  course: null,
  user: null,

  init(course, user) {
    this.course = course;
    this.user = user;
    document.getElementById("view-home").addEventListener("click", (ev) => this.onClick(ev));
  },

  async load() {
    const el = document.getElementById("home-feed");
    if (!el.dataset.loaded) el.innerHTML = `<div class="skeleton" aria-label="Loading"><i></i><i></i><i></i></div>`;
    const id = this.course.id;
    const [focus, chats, map] = await Promise.all([
      api(`/courses/${id}/me/focus`).catch(() => null),
      api(`/courses/${id}/tutor/sessions`).catch(() => []),
      api(`/courses/${id}/concept-map`).catch(() => null),
    ]);
    el.dataset.loaded = "1";
    el.innerHTML = this.html(focus, chats, map);
  },

  // the single next step: a gap you can close with one question, else a topic to look at again,
  // else the exam task you are least ready for, else a question to Delia
  next(focus, map) {
    const nodes = map?.nodes || [];
    const gap = nodes.find((n) => n.state === "gap" && n.has_check) || nodes.find((n) => n.state === "gap");
    if (gap) {
      return {
        eyebrow: "Recommended next step",
        title: `Check your understanding of ${gap.title}`,
        why: "Your knowledge map has this as the place to look again. One right answer closes it.",
        action: `<button class="btn" data-home="map" data-node="${gap.id}">${gap.has_check ? "Answer one question" : "Open it on the map"}</button>`,
        source: null,
      };
    }
    const problem = focus?.problems?.[0];
    if (problem) {
      const ref = (problem.refs || [])[0];
      return {
        eyebrow: "Recommended next step",
        title: `Take another look at ${problem.topic}`,
        why: problem.description || "This came up in your questions and is still open.",
        action: `<button class="btn" data-home="ask" data-topic="${esc(problem.topic)}">Go through it with Delia</button>
          ${ref ? `<button class="btn secondary" data-doc="${ref.document_id}" data-page="${ref.page}">${icon("eye")}View source</button>` : ""}`,
        source: ref || null,
      };
    }
    const task = (focus?.readiness || []).find((t) => t.score === null && t.topics.some((x) => x.status !== "ready")) || (focus?.readiness || [])[0];
    if (task) {
      const topic = task.topics[0];
      return {
        eyebrow: "Recommended next step",
        title: `Try Task ${task.number}: ${task.title}`,
        why: topic ? `It practises ${task.topics.map((t) => t.name).join(", ")}.` : "An old exam task, subtask by subtask.",
        action: `<button class="btn" data-home="task" data-task="${task.task_id}">Start the task</button>`,
        source: topic ? { document_id: topic.document_id, page: topic.page, label: topic.label } : null,
      };
    }
    return {
      eyebrow: "Recommended next step",
      title: "Ask Delia about the latest lecture",
      why: "Answers come from your course material, with the slide they are on.",
      action: `<button class="btn" data-home="chat">Open the tutor</button>`,
      source: null,
    };
  },

  html(focus, chats, map) {
    const first = (this.user.display_name || "").split(" ")[0];
    const days = focus?.days_left;
    const next = this.next(focus, map);
    const nodes = map?.nodes || [];
    const gaps = nodes.filter((n) => n.state === "gap");
    const look = Math.max(gaps.length, (focus?.problems || []).length); // map gaps or open topics from your questions
    const understood = nodes.filter((n) => n.state === "mastered").length;
    const chat = (chats || []).find((c) => !c.archived);
    const tasks = focus?.readiness || [];
    const started = tasks.find((t) => t.score !== null && t.score < t.points) || tasks.find((t) => t.score === null);
    const token = encodeURIComponent(getToken() || "");
    const src = next.source || (focus?.problems?.[0]?.refs || [])[0] || null;
    const srcLabel = src?.label || (src ? `Page ${src.page}` : "");

    const cont = [
      chat ? `<button class="home-item" data-home="open-chat" data-chat="${esc(chat.id)}">
          <span class="home-ico">${icon("chat")}</span><span><span class="eyebrow">Last chat</span><strong>${esc(chat.title)}</strong>
          <span class="small muted">${fmtDate(chat.updated_at, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</span></span>${icon("arrow")}</button>` : "",
      started ? `<button class="home-item" data-home="task" data-task="${started.task_id}">
          <span class="home-ico">${icon("exam")}</span><span><span class="eyebrow">Exam practice</span><strong>Task ${started.number}: ${esc(started.title)}</strong>
          <span class="small muted">${started.score !== null ? "Continue where you stopped" : "Not started yet"}</span></span>${icon("arrow")}</button>` : "",
      gaps.length ? `<button class="home-item" data-home="map" data-node="${gaps[0].id}">
          <span class="home-ico">${icon("map")}</span><span><span class="eyebrow">Knowledge map</span><strong>${esc(gaps[0].title)}</strong>
          <span class="small muted">${statusPill("gap")}</span></span>${icon("arrow")}</button>` : "",
    ].filter(Boolean).join("");

    return `
      <header class="home-head">
        <h2 class="display">Good to see you, ${esc(first)}.</h2>
        <p class="muted">${days !== null && days !== undefined ? `${plural(days, "day")} until the exam.` : "No exam date set yet."}</p>
      </header>

      <section class="home-next rule-top" aria-labelledby="home-next-title">
        <div class="home-next-body">
          <span class="eyebrow">${esc(next.eyebrow)}</span>
          <h3 id="home-next-title" class="serif">${esc(next.title)}</h3>
          <p class="muted">${esc(next.why)}</p>
          <div class="row">${next.action}</div>
        </div>
        ${src ? `<button class="home-src" data-doc="${src.document_id}" data-page="${src.page}" title="Open the slide">
            <img loading="lazy" alt="${esc(srcLabel)}" src="${API_BASE}/documents/${src.document_id}/pages/${src.page}.png?token=${token}" onerror="this.remove()">
            <span class="evidence-loc">${esc(srcLabel)}</span></button>` : ""}
      </section>

      ${cont ? `<section class="home-sec"><h3 class="eyebrow">Continue learning</h3><div class="home-list">${cont}</div></section>` : ""}

      <section class="home-sec home-quiet">
        <h3 class="eyebrow">Where you stand</h3>
        <p>${look ? `${plural(look, "topic needs", "topics need")} another look` : "Nothing needs another look right now"}${
          understood ? ` · ${plural(understood, "concept")} understood` : ""}${focus?.resolved ? ` · ${plural(focus.resolved, "gap")} closed so far` : ""}.</p>
        <button class="btn ghost small" data-home="map">${icon("map")}Open the knowledge map</button>
      </section>`;
  },

  onClick(ev) {
    const src = ev.target.closest("[data-doc]");
    if (src) { openSource(Number(src.dataset.doc), Number(src.dataset.page)); return; }
    const b = ev.target.closest("[data-home]");
    if (!b) return;
    const act = b.dataset.home;
    if (act === "map") Router.show("map", b.dataset.node ? { focus: Number(b.dataset.node) } : {});
    if (act === "chat") Router.show("chat");
    if (act === "open-chat") { Router.show("chat"); Tutor.open(b.dataset.chat); }
    if (act === "task") { Router.show("exam"); Exam.open(Number(b.dataset.task)); }
    if (act === "ask") { Router.show("chat"); Tutor.newChat(); Tutor.send(`Explain ${b.dataset.topic} again, step by step`); }
  },
};
