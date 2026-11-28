// Small DOM helpers shared by all pages.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// Minimal, safe markdown: paragraphs, **bold**, `code`, bullet lists, line breaks.
function md(text) {
  const lines = esc(text).split(/\n/);
  let html = "", inList = false;
  for (const raw of lines) {
    const line = raw.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`(.+?)`/g, "<code>$1</code>");
    const bullet = line.match(/^\s*[-•*]\s+(.*)/);
    if (bullet) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${bullet[1]}</li>`;
      continue;
    }
    if (inList) { html += "</ul>"; inList = false; }
    html += line.trim() ? `<p>${line}</p>` : "";
  }
  if (inList) html += "</ul>";
  return html;
}

function toast(message, type = "info") {
  let root = document.getElementById("toast-root");
  if (!root) { root = document.createElement("div"); root.id = "toast-root"; document.body.appendChild(root); }
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  root.appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

// Run an async action while showing a spinner on the button.
async function withBusy(button, fn) {
  const label = button.innerHTML;
  button.disabled = true;
  button.innerHTML = `<span class="spinner"></span> ${label}`;
  try { return await fn(); }
  catch (e) { toast(e.message, "error"); }
  finally { button.disabled = false; button.innerHTML = label; }
}

function setupTabs(root = document) {
  root.querySelectorAll(".tabs").forEach((tabs) => {
    tabs.addEventListener("click", (ev) => {
      const tab = ev.target.closest(".tab");
      if (!tab) return;
      tabs.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
      document.querySelectorAll(`.tab-panel[data-group="${tabs.dataset.group}"]`).forEach((p) =>
        p.classList.toggle("active", p.id === tab.dataset.panel));
      tabs.dispatchEvent(new CustomEvent("tabchange", { detail: tab.dataset.panel }));
    });
  });
}

function fmtDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
}

function sourceChips(sources) {
  return (sources || []).map((s) =>
    `<button class="source-chip" data-doc="${s.document_id}" data-page="${s.page}" title="${esc(s.snippet || "")}">📄 ${esc(s.label)}</button>`
  ).join("");
}

function pages(n) {
  return `${n} ${n === 1 ? "Seite" : "Seiten"}`;
}
