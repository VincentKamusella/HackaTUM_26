// Login page + session helpers.
const Session = {
  get user() { try { return JSON.parse(localStorage.getItem("user")); } catch { return null; } },
  get courseId() { try { return Number(localStorage.getItem("courseId")) || null; } catch { return null; } },
  save(token, user) { localStorage.setItem("token", token); localStorage.setItem("user", JSON.stringify(user)); },
  setCourse(id) { localStorage.setItem("courseId", String(id)); },
  logout() { ["token", "user", "courseId"].forEach((k) => localStorage.removeItem(k)); location.href = "/index.html"; },
};

// Guard for app pages: ensure login + selected course, return {user, course}.
async function requireCourse() {
  if (!getToken()) { location.href = "/index.html"; throw new Error("redirect"); }
  const user = await api("/auth/me");
  let courseId = Session.courseId;
  const courses = await api("/courses");
  if (!courses.length) { location.href = "/index.html"; throw new Error("no course"); }
  const course = courses.find((c) => c.id === courseId) || courses[0];
  Session.setCourse(course.id);
  return { user, course, courses };
}

function renderHeader(user, course, links = []) {
  const header = document.querySelector(".app-header");
  header.innerHTML = `
    <a href="/index.html" style="text-decoration:none;color:inherit"><h1 class="brand">Lern<span>Loop</span></h1></a>
    <span class="badge primary">${esc(course.code)} · ${esc(course.title)}</span>
    <span class="spacer"></span>
    ${links.map((l) => `<a class="btn ghost small" href="${l.href}">${esc(l.label)}</a>`).join("")}
    <span id="notif-slot"></span>
    <button class="btn ghost small" id="a11y-font" title="Schrift vergrößern" aria-label="Schrift vergrößern">A+</button>
    <button class="btn ghost small" id="a11y-contrast" title="Hoher Kontrast" aria-label="Hoher Kontrast">◐</button>
    <span class="notif">
      <button class="btn ghost small" id="me-btn">${esc(user.display_name)} (${esc(course.my_role)}) ▾</button>
      <div class="notif-panel card hidden" id="me-panel">
        <p class="small muted">Deine Fragen sind für andere anonym. Hier kannst du alle über dich gespeicherten Daten herunterladen oder dein Konto löschen.</p>
        <button class="btn secondary small" id="me-export">Meine Daten exportieren</button>
        <button class="btn danger small" id="me-delete">Konto löschen</button>
      </div>
    </span>
    <button class="btn secondary small" id="logout">Abmelden</button>`;
  header.querySelector("#logout").onclick = () => Session.logout();
  header.querySelector("#me-btn").onclick = () => header.querySelector("#me-panel").classList.toggle("hidden");
  header.querySelector("#me-export").onclick = async () => {
    const data = await api("/auth/me/export");
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    Object.assign(document.createElement("a"), { href: url, download: `lernloop-daten-${user.username}.json` }).click();
    URL.revokeObjectURL(url);
  };
  header.querySelector("#me-delete").onclick = async () => {
    if (!confirm("Konto wirklich löschen? Deine Fragen bleiben anonym in der Kursstatistik, alles andere wird gelöscht.")) return;
    await api("/auth/me", { method: "DELETE" });
    Session.logout();
  };
  header.querySelector("#a11y-font").onclick = () => A11y.toggle("large-text");
  header.querySelector("#a11y-contrast").onclick = () => A11y.toggle("high-contrast");
}

// Accessibility preferences, remembered per browser.
const A11y = {
  key: "a11y",
  load() {
    let prefs = [];
    try { prefs = JSON.parse(localStorage.getItem(this.key)) || []; } catch { prefs = []; }
    prefs.forEach((c) => document.documentElement.classList.add(c));
  },
  toggle(cls) {
    document.documentElement.classList.toggle(cls);
    const active = ["large-text", "high-contrast"].filter((c) => document.documentElement.classList.contains(c));
    try { localStorage.setItem(this.key, JSON.stringify(active)); } catch { /* private mode: not remembered */ }
  },
};
A11y.load();

function homeFor(role) {
  return role === "student" ? "/pages/student.html" : "/pages/lecturer.html";
}
