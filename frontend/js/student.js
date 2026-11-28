// Student app bootstrap: shell, views, live updates.
function openSource(docId, page) {
  Router.show("chat");
  Slides.open(docId, page);
}

(async function init() {
  const { user, course } = await requireCourse();
  const nav = [
    "Learn",
    { view: "home", label: "My focus", icon: "target" },
    { view: "chat", label: "AI tutor", icon: "chat" },
    { view: "exam", label: "Exam practice", icon: "exam" },
    { view: "board", label: "Problem board", icon: "board" },
    { view: "study", label: "Study tools", icon: "study" },
  ];
  if (course.my_role !== "student") nav.push("Teaching", { href: "/pages/lecturer.html", label: "Staff dashboard", icon: "overview" });
  renderShell(user, course, nav);

  Focus.init(course, user);
  Tutor.init(course.id);
  Slides.init(course.id);
  setupTutorVoice();
  Exam.init(course.id);
  Exercises.init(course.id);
  Board.init(course.id);
  Study.init(course.id);
  Notifications.init(course.id, {
    onMaterial: () => { Router.show("home"); },
    onQuestion: (id) => { Router.show("board"); setTimeout(() => document.getElementById(`question-${id}`)?.scrollIntoView({ behavior: "smooth" }), 300); },
  });

  Router.register("home", { title: "My focus", subtitle: course.title, onShow: () => Focus.load() });
  Router.register("chat", { title: "AI tutor", subtitle: "Answers only from your course material – with sources" });
  Router.register("exam", { title: "Exam practice", subtitle: "Real tasks from the old exam, with feedback", onShow: () => Exam.loadList() });
  Router.register("board", { title: "Problem board", subtitle: "Private questions and anonymous discussion", onShow: () => Board.load() });
  Router.register("study", { title: "Study tools", subtitle: "Flashcards, plan, knowledge map, explain & get tested", onShow: () => Study.show() });
  Router.start("home");

  connectSocket(course.id, (msg) => {
    if (msg.event === "material.published") {
      toast(`New material published: ${msg.data.title}`);
      Notifications.refresh();
      if (Router.current === "home") Focus.load();
    }
    if (msg.event === "question.answered") {
      toast("The teaching team answered your question");
      Notifications.refresh();
      if (Router.current === "board") Board.loadMine();
    }
    if ((msg.event === "cluster.comment" || msg.event === "cluster.updated") && Router.current === "board") {
      Board.loadClusters();
      if (msg.data.id && msg.data.id === Board.clusterId) Board.openCluster(Board.clusterId, { scroll: false });
    }
  });
})();
