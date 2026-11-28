// Thin REST/WebSocket client shared by all pages.
// Backend origin: "" locally (nginx proxies /api and /ws), the Railway URL on Vercel (see js/config.js).
const BACKEND_ORIGIN = (window.DELTA_API_URL || "").replace(/\/+$/, "");
const API_BASE = BACKEND_ORIGIN + "/api";

function getToken() {
  try { return localStorage.getItem("token"); } catch { return null; }
}

async function api(path, { method = "GET", body, form, raw } = {}) {
  const headers = {};
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  let payload;
  if (form) {
    payload = form;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const res = await fetch(API_BASE + path, { method, headers, body: payload });
  if (res.status === 401 && !path.startsWith("/auth/login")) {
    try { localStorage.removeItem("token"); } catch {}
    window.location.href = "/index.html";
    throw new Error("Not signed in");
  }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch {}
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  if (raw) return res;
  if (res.status === 204) return null;
  return res.json();
}

function connectSocket(courseId, onMessage) {
  const base = new URL(BACKEND_ORIGIN || location.origin);
  const proto = base.protocol === "https:" ? "wss" : "ws";
  let ws;
  let closed = false;
  const open = () => {
    ws = new WebSocket(`${proto}://${base.host}/ws/courses/${courseId}?token=${getToken()}`);
    ws.onmessage = (ev) => { try { onMessage(JSON.parse(ev.data)); } catch {} };
    ws.onclose = () => { if (!closed) setTimeout(open, 2000); };
  };
  open();
  return {
    send: (msg) => ws && ws.readyState === 1 && ws.send(JSON.stringify(msg)),
    close: () => { closed = true; ws && ws.close(); },
  };
}

/** "AWS Bedrock · Tutor GPT-6.2 Sol · Agents Opus 5.5" from the /health payload. */
function aiModeLabel(h) {
  const pretty = (id) => {
    const name = (id || "").replace(/^openrouter:/, "").replace(/^(global|eu|us|apac|au|jp)\./, "")
      .replace(/^(anthropic|openai)[./]/, "");
    const claude = name.match(/^claude-(\w+)-(\d+)(?:[-.](\d+))?/);
    if (claude) return `${claude[1][0].toUpperCase()}${claude[1].slice(1)} ${claude[2]}${claude[3] ? "." + claude[3] : ""}`;
    return name.replace(/^gpt/, "GPT").replace(/-(\w)/g, (_, c) => " " + c.toUpperCase()).replace(/^GPT /, "GPT-");
  };
  const m = h.models || {};
  const viaOpenRouter = Object.values(m).some((id) => id.startsWith("openrouter:"));
  const provider = h.llm_mode === "bedrock" ? (viaOpenRouter ? "Bedrock + OpenRouter" : "AWS Bedrock") : "Claude API";
  if (m.tutor && m.tutor !== m.assistant) return `${provider} · Tutor ${pretty(m.tutor)} · Agents ${pretty(m.assistant)}`;
  return `${provider} · ${pretty(m.assistant || m.default)}`;
}
