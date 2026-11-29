// Student app bootstrap: shell, views, live updates.
// Source chips everywhere open the cited slide in a popup.
function openSource(docId, page) {
  Slides.open(docId, page);
}

(async function init() {
  const { user, course } = await requireCourse();
  const nav = [
    "Learn",
    { view: "home", label: "Home", icon: "home" },
    { view: "chat", label: "AI tutor", short: "Tutor", icon: "chat" },
    { view: "exam", label: "Exam practice", short: "Practice", icon: "exam" },
    { view: "map", label: "Knowledge map", short: "Map", icon: "map" },
    { view: "board", label: "Problem board", short: "Board", icon: "board" },
  ];
  if (course.my_role !== "student") nav.push("Teaching", { href: "/pages/lecturer.html", label: "Staff dashboard", icon: "overview" });
  renderShell(user, course, nav);

  Tutor.init(course.id);
  Slides.init();
  Voice.courseId = course.id;
  setupTutorVoice();
  Exam.init(course.id, course);
  ConceptMap.init(course.id);
  Board.init(course.id);
  Notifications.init(course.id, {
    onMaterial: () => { Router.show("board"); },
    onQuestion: (id) => { Router.show("board"); setTimeout(() => document.getElementById(`question-${id}`)?.scrollIntoView({ behavior: "smooth" }), 300); },
  });

  Home.init(course, user);
  Router.register("home", { title: "Home", subtitle: course.title, onShow: () => Home.load() });
  Router.register("chat", { title: "AI tutor", subtitle: "Answers only from your course material – with sources" });
  Router.register("exam", { title: "Exam practice", subtitle: "Course folders from your lecturer and your own private folders", onShow: () => Exam.loadList() });
  Router.register("map", { title: "Knowledge map", subtitle: "From exam topics down to the skill that is missing", onShow: (p) => ConceptMap.show(p) });
  Router.register("board", { title: "Problem board", subtitle: "Private questions and anonymous discussion", onShow: () => Board.load() });
  Router.start("home");

  connectSocket(course.id, (msg) => {
    if (msg.event === "tutor.map_note") Tutor.onMapNote(msg.data);
    if (msg.event === "tutor.verification") Tutor.onVerification(msg.data);
    if (msg.event === "material.published") {
      toast(`New material published: ${msg.data.title}`);
      Notifications.refresh();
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
