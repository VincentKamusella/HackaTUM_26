// Session helpers and the app shell (sidebar navigation, account menu, accessibility toggles).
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
  const courses = await api("/courses");
  if (!courses.length) { location.href = "/index.html"; throw new Error("no course"); }
  const course = courses.find((c) => c.id === Session.courseId) || courses[0];
  Session.setCourse(course.id);
  return { user, course, courses };
}

const ROLE_NAMES = { student: "Student", tutor: "Tutor", lecturer: "Lecturer" };

// nav: [{view, label, icon}] for in-page views or [{href, label, icon}] for other pages; strings start a section.
function renderShell(user, course, nav) {
  const sidebar = document.getElementById("sidebar");
  sidebar.innerHTML = `
    <a href="/index.html" class="brand" title="Delta">${brandMark()}<span class="brand-word">Delta</span></a>
    <a class="course-chip" href="/index.html" title="Switch course: ${esc(course.title)}"><strong>${esc(course.code)}</strong>
      <small>${esc(course.title)}</small></a>
    <nav class="nav" aria-label="Main">
      ${nav.map((n) => typeof n === "string" ? `<div class="nav-label">${esc(n)}</div>`
        : n.view ? `<a class="nav-item" href="#${n.view}" data-view="${n.view}" data-tip="${esc(n.label)}" aria-label="${esc(n.label)}">${icon(n.icon)}<span>${esc(n.label)}</span><span class="count hidden" data-count="${n.view}"></span></a>`
        : `<a class="nav-item ${location.pathname === n.href ? "active" : ""}" href="${n.href}" data-tip="${esc(n.label)}" aria-label="${esc(n.label)}">${icon(n.icon)}<span>${esc(n.label)}</span></a>`).join("")}
    </nav>
    <div class="sidebar-foot notif">
      <button class="user-chip" id="me-btn" aria-haspopup="true" aria-label="Account: ${esc(user.display_name)}">
        <span class="avatar">${esc(initials(user.display_name))}</span>
        <span><strong>${esc(user.display_name)}</strong><small>${ROLE_NAMES[course.my_role] || course.my_role}</small></span>
      </button>
      <div class="card popover hidden" id="me-panel" style="bottom:56px;top:auto;left:0;width:290px">
        <p class="small muted">Your questions are private and anonymous to staff. Download everything stored about you, or delete your account.</p>
        <div class="row"><button class="btn secondary small" id="me-export">Export my data</button>
          <button class="btn danger small" id="me-delete">Delete account</button></div>
      </div>
      <div class="sidebar-tools">
        <button class="btn small" id="a11y-contrast" title="High contrast" aria-label="High contrast">◐</button>
        <span class="spacer"></span>
        <button class="btn small" id="logout" title="Sign out" aria-label="Sign out">${icon("logout")}</button>
      </div>
    </div>`;
  // phones: the first four views at the bottom, everything else (course, account, other pages) behind "More"
  const views = nav.filter((n) => typeof n !== "string" && n.view).slice(0, 4);
  const bottom = document.createElement("nav");
  bottom.className = "bottom-nav";
  bottom.setAttribute("aria-label", "Main");
  bottom.innerHTML = views.map((n) => `<a href="#${n.view}" data-view="${n.view}">${icon(n.icon)}<span>${esc(n.short || n.label)}</span><span class="count hidden" data-count="${n.view}"></span></a>`).join("")
    + `<button type="button" id="bottom-more" aria-label="More: course, account and other views">${icon("more")}<span>More</span></button>`;
  document.querySelector(".bottom-nav")?.remove();
  document.body.appendChild(bottom);
  bottom.querySelector("#bottom-more").onclick = () => document.body.classList.toggle("nav-open");
  document.getElementById("menu-btn")?.addEventListener("click", () => document.body.classList.toggle("nav-open"));
  document.getElementById("scrim")?.addEventListener("click", () => document.body.classList.remove("nav-open"));
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") document.body.classList.remove("nav-open"); });
  sidebar.querySelector("#logout").onclick = () => Session.logout();
  sidebar.querySelector("#me-btn").onclick = () => sidebar.querySelector("#me-panel").classList.toggle("hidden");
  sidebar.querySelector("#me-export").onclick = async () => {
    const data = await api("/auth/me/export");
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    Object.assign(document.createElement("a"), { href: url, download: `delta-data-${user.username}.json` }).click();
    URL.revokeObjectURL(url);
  };
  sidebar.querySelector("#me-delete").onclick = async () => {
    if (!confirm("Really delete your account? Your questions stay as anonymous course statistics, everything else is deleted.")) return;
    await api("/auth/me", { method: "DELETE" });
    Session.logout();
  };
  sidebar.querySelector("#a11y-contrast").onclick = () => A11y.toggle("high-contrast");
}

function setNavCount(view, n) {
  document.querySelectorAll(`[data-count="${view}"]`).forEach((el) => {
    el.textContent = n;
    el.classList.toggle("hidden", !n);
  });
}

// Accessibility preferences, remembered per browser.
const A11y = {
  key: "a11y",
  load() {
    let prefs = [];
    try { prefs = JSON.parse(localStorage.getItem(this.key)) || []; } catch { prefs = []; }
    prefs.filter((c) => c !== "large-text").forEach((c) => document.documentElement.classList.add(c));
  },
  toggle(cls) {
    document.documentElement.classList.toggle(cls);
    const active = ["high-contrast"].filter((c) => document.documentElement.classList.contains(c));
    try { localStorage.setItem(this.key, JSON.stringify(active)); } catch { /* private mode: not remembered */ }
  },
};
A11y.load();

function homeFor(role) {
  return role === "student" ? "/pages/student.html" : "/pages/lecturer.html";
}
