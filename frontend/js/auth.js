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
    <span class="muted small">${esc(user.display_name)} (${esc(course.my_role)})</span>
    <button class="btn secondary small" id="logout">Abmelden</button>`;
  header.querySelector("#logout").onclick = () => Session.logout();
}

function homeFor(role) {
  return role === "student" ? "/pages/student.html" : "/pages/lecturer.html";
}
