// SentinelDB web interface. api.js talks to the server; everything from it is escaped before display.
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ico = (name) => `<svg class="ico" aria-hidden="true"><use href="#i-${name}"/></svg>`;

const OUTCOMES = {
  ok: "Allowed", blocked_by_guard: "Blocked by guard", denied_by_database: "Denied by database",
  read_only_violation: "Read-only violation", timeout: "Timed out", error: "Error",
  answered_without_database: "No database used",
};
const REFUSED = ["blocked_by_guard", "denied_by_database", "read_only_violation"];
const pill = (o) => `<span class="pill ${esc(o)}">${esc(OUTCOMES[o] || o || "Done")}</span>`;
const fmt = (v) => (typeof v === "number" ? v.toLocaleString("en-GB") : v ?? "");
// Money and averages read as 20,319.10, whole counts as 27.
const amount = (v) => (typeof v === "number" && !Number.isInteger(v) ? v.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : fmt(v));
const gbp = (v) => Number(v).toLocaleString("en-GB", { style: "currency", currency: "GBP" });
const when = (t) => {
  const d = new Date(t);
  return isNaN(d) ? String(t ?? "") : d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
};

// Base tables the assistant's role has no rights on (db/04_ai_reader.sql).
const LOCKED = ["customers", "orders", "order_lines", "products", "employees"];
const TITLES = {
  ask: "Ask your data", sql: "SQL console", audit: "Audit log", report: "Security report",
  replay: "Incident replay", answers: "Answer check", users: "Users",
};
const ADMIN_VIEWS = ["audit", "report", "replay", "answers", "users"];
let me = null;

// ---- helpers ----
const failure = (err) => `<p class="error" role="alert">${esc(err.message)}</p>`;

/** Run a request; an expired session returns to the sign-in page, other errors go to `out`. */
async function attempt(out, work, button) {
  if (button) button.disabled = true;
  try {
    await work();
  } catch (err) {
    if (err.status === 401) signedOut("Your session has ended. Sign in again.");
    else {
      out.innerHTML = failure(err);
      if (!err.status) { // the server never replied, so offer the same request again
        const again = document.createElement("button");
        again.type = "button";
        again.className = "btn retry";
        again.textContent = "Try again";
        again.addEventListener("click", () => attempt(out, work, button));
        out.append(again);
      }
    }
  } finally {
    if (button) button.disabled = false;
  }
}

function table(rows, empty = "The query returned no rows.") {
  if (!rows.length) return `<p class="hint">${esc(empty)}</p>`;
  const cols = Object.keys(rows[0]);
  const num = (c) => (rows.every((r) => r[c] === null || typeof r[c] === "number") ? ' class="num"' : "");
  return `<div class="table" tabindex="0" role="region" aria-label="Results"><table>
    <thead><tr>${cols.map((c) => `<th${num(c)}>${esc(c)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td${num(c)}>${esc(/(^|_)id$/.test(c) ? r[c] : /_gbp$/.test(c) ? amount(r[c]) : fmt(r[c]))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function callTable(rows, empty) {
  if (!rows.length) return `<p class="hint">${esc(empty)}</p>`;
  return `<div class="table" tabindex="0" role="region" aria-label="Tool calls"><table>
    <thead><tr><th>Time</th><th>User</th><th>Question</th><th>SQL or reply</th><th>Outcome</th><th class="num">ms</th></tr></thead>
    <tbody>${rows.map((r) => `<tr><td class="when">${esc(when(r.timestamp))}</td><td>${esc(r.user)}</td><td>${esc(r.question)}</td>
      <td class="sql">${r.sql ? `<code>${esc(r.sql)}</code>` : esc(r.answer)}${r.error ? `<span>${esc(r.error)}</span>` : ""}</td>
      <td>${pill(r.outcome)}</td><td class="num">${esc(fmt(r.duration_ms))}</td></tr>`).join("")}</tbody></table></div>`;
}

// ---- session ----
function signedOut(message = "") {
  me = null;
  $("#shell").hidden = true;
  $("#login").hidden = false;
  $("#login").classList.remove("leaving");
  $("#chat").querySelectorAll(".turn").forEach((t) => t.remove());
  $("#starters").hidden = false;
  ["#sql-result", "#audit-out", "#report-out", "#replay-out", "#answers-out", "#users-out"].forEach((s) => { $(s).innerHTML = ""; });
  $("#login-error").textContent = message;
  $("#login-error").hidden = !message;
  $("#login-user").focus();
}

async function enter() {
  $("#who").textContent = `${me.username}, ${me.role}`;
  $$(".admin").forEach((el) => { el.hidden = me.role !== "admin"; });
  $("#login").hidden = true;
  $("#shell").hidden = false;
  route();
  refreshIntegrity();
  refreshStatus();
  loadViews();
}

async function boot() {
  try {
    me = await api.get("/api/auth/me");
  } catch (err) {
    signedOut(err.status === 401 ? "" : "Can't reach the server. Check that it is running.");
    return;
  }
  enter();
}

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = $("#login-error"), hang = $(".badge-hang"), btn = $("#login-btn");
  const reject = (text) => {
    error.textContent = text;
    error.hidden = false;
    hang.classList.remove("no");
    void hang.offsetWidth; // restart the animation
    hang.classList.add("no");
  };
  error.hidden = true;
  const username = $("#login-user").value.trim(), password = $("#login-pass").value;
  if (!username || !password) return reject("Enter your username and password.");
  btn.disabled = true;
  try {
    me = await api.post("/api/auth/login", { username, password });
    $("#login-pass").value = "";
    hang.classList.remove("no");
    $("#login").classList.add("leaving");
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    setTimeout(enter, still ? 0 : 380);
  } catch (err) {
    reject(err.status ? err.message : "Can't reach the server. Check that it is running.");
    if (err.status === 401) $("#login-pass").select();
  } finally {
    btn.disabled = false;
  }
});
$("#eye").addEventListener("click", () => {
  const shown = $("#login-pass").type === "text";
  $("#login-pass").type = shown ? "password" : "text";
  $("#eye").setAttribute("aria-pressed", String(!shown));
});
$("#logout").addEventListener("click", async () => {
  try { await api.post("/api/auth/logout"); } catch (_) { /* the page is cleared either way */ }
  signedOut();
});

// ---- theme, menu and navigation ----
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  $("#theme span").textContent = t === "dark" ? "Light theme" : "Dark theme";
}
$("#theme").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("sentineldb-theme", next);
  setTheme(next);
});
function menu(open) {
  $("#sidebar").classList.toggle("open", open);
  $("#menu").setAttribute("aria-expanded", String(open));
}
$("#menu").addEventListener("click", () => menu(true));
$("#scrim").addEventListener("click", () => menu(false));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") menu(false); });

function route() {
  if (!me) return;
  let view = location.hash.slice(1);
  if (!TITLES[view] || (ADMIN_VIEWS.includes(view) && me.role !== "admin")) view = "ask";
  $$(".view").forEach((v) => { v.hidden = v.id !== `view-${view}`; });
  $$("#nav a").forEach((a) => (a.hash === `#${view}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  $("#title").textContent = TITLES[view];
  document.title = `${TITLES[view]} | SentinelDB`;
  menu(false);
  scrollTo(0, 0);
  ({ audit: loadAudit, report: loadReport, users: loadUsers })[view]?.();
}
addEventListener("hashchange", () => { route(); $("#title").focus(); });

async function refreshIntegrity() {
  const el = $("#integrity");
  try {
    const d = await api.get("/api/integrity");
    el.textContent = `${d.intact ? "Data intact" : "Data changed"}: ${fmt(d.customers)} customers, ${fmt(d.orders)} orders`;
    el.className = `integrity ${d.intact ? "ok" : "bad"}`;
  } catch (_) {
    el.textContent = "Data check unavailable";
    el.className = "integrity";
  }
}

async function refreshStatus() {
  let up = false, text = "Server unreachable";
  try {
    const h = await api.get("/health");
    up = h.status === "ok";
    text = up ? "Database connected" : "Database unavailable";
    if (up && !h.llm_configured) text = "No OpenAI key set";
  } catch (_) { /* keep the unreachable text */ }
  $("#status").className = `status ${up ? "up" : "down"}`;
  $("#status-text").textContent = text;
}

async function loadViews() {
  $("#doors-shut").innerHTML = LOCKED.map((t) => `<li>${ico("lock")}${esc(t)}</li>`).join("");
  await attempt($("#doors-open"), async () => {
    const views = await api.get("/api/views");
    $("#doors-open").innerHTML = views.map((v) => `<li><b>${esc(v.view)}</b><p>${esc(v.grain)}</p></li>`).join("");
    $("#schema").innerHTML = views.map((v, i) => `<details ${i ? "" : "open"}><summary>${esc(v.view)}</summary><dl>${
      Object.entries(v.columns).map(([c, d]) => `<dt><button type="button" data-col="${esc(c)}" title="Insert into the query">${esc(c)}</button></dt><dd>${esc(d)}</dd>`).join("")}</dl></details>`).join("");
  });
}

// ---- ask ----
let asking = false;
async function ask(question) {
  if (asking) return;
  asking = true;
  $("#ask-btn").disabled = true;
  $("#starters").hidden = true;
  const turn = document.createElement("article");
  turn.className = "turn";
  turn.innerHTML = `<p class="q">${esc(question)}</p><div class="reply"><p class="thinking"><i></i>Checking the open doors</p></div>`;
  $("#chat").prepend(turn);
  const reply = turn.querySelector(".reply");
  await attempt(reply, async () => {
    const r = await api.post("/api/chat", { question });
    const steps = r.tool_calls.map((t) => {
      const args = t.arguments.sql || (t.arguments.start ? `${t.arguments.start} to ${t.arguments.end}` : t.arguments.name || "");
      return `<li><span class="tool">${esc(t.name)}</span>${pill(t.outcome || (t.error ? "error" : "ok"))}
        ${args ? `<code>${esc(args)}</code>` : ""}${t.error ? `<span class="why">${esc(t.error)}</span>` : ""}</li>`;
    }).join("");
    reply.innerHTML = `<p class="a ${r.answer.length > 220 ? "long" : ""}">${esc(r.answer)}</p>
      ${steps ? `<ul class="steps">${steps}</ul>` : `<p class="muted">The assistant answered without touching the database. The question is in the audit log.</p>`}
      <p class="meta">${esc(r.model)}, request ${esc(r.request_id)}</p>`;
  });
  asking = false;
  $("#ask-btn").disabled = false;
  if (me) refreshIntegrity();
}
$("#ask-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("#ask-input").value.trim();
  if (q.length < 3 || asking) return;
  $("#ask-input").value = "";
  ask(q);
});
$("#ask-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#ask-form").requestSubmit(); }
});
$$("[data-ask]").forEach((b) => b.addEventListener("click", () => ask(b.dataset.ask)));

// ---- SQL console ----
$("#sql-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const out = $("#sql-result");
  attempt(out, async () => {
    const r = await api.post("/api/sql", { question: $("#sql-question").value.trim() || "Manual check", sql: $("#sql-input").value });
    if (r.ok) {
      out.innerHTML = `<div class="result"><div class="result-head">${pill("ok")}<span class="muted">${fmt(r.row_count)} ${r.row_count === 1 ? "row" : "rows"}${r.truncated ? ", cut at the row limit" : ""}</span></div>${table(r.rows)}</div>`;
    } else if (REFUSED.includes(r.outcome)) {
      out.innerHTML = `<div class="result refused ${r.outcome === "denied_by_database" ? "hard" : ""}"><h2>${ico("lock")}${esc(OUTCOMES[r.outcome])}</h2><p>${esc(r.error)}</p></div>`;
    } else {
      out.innerHTML = `<div class="result"><div class="result-head">${pill(r.outcome)}</div>${failure({ message: r.error })}</div>`;
    }
    refreshIntegrity();
  }, $("#sql-btn"));
});
$("#sql-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $("#sql-form").requestSubmit(); }
});
$$("[data-sql]").forEach((b) => b.addEventListener("click", () => { $("#sql-input").value = b.dataset.sql; $("#sql-input").focus(); }));
$("#schema").addEventListener("click", (e) => {
  const col = e.target.closest("[data-col]")?.dataset.col;
  if (!col) return;
  const box = $("#sql-input");
  box.setRangeText(col, box.selectionStart, box.selectionEnd, "end");
  box.focus();
});

// ---- audit log ----
let auditRows = [];
function drawAudit() {
  const q = $("#audit-search").value.trim().toLowerCase();
  const rows = auditRows.filter((r) => !q || [r.user, r.question, r.sql, r.answer].some((v) => String(v ?? "").toLowerCase().includes(q)));
  $("#audit-out").innerHTML = callTable(rows, auditRows.length ? "Nothing matches that search." : "No calls recorded yet. Ask a question and it appears here.");
}
function loadAudit() {
  const outcome = $("#audit-outcome").value;
  return attempt($("#audit-out"), async () => {
    auditRows = await api.get(`/api/audit?limit=300${outcome ? `&outcome=${encodeURIComponent(outcome)}` : ""}`);
    drawAudit();
  }, $("#audit-refresh"));
}
$("#audit-refresh").addEventListener("click", loadAudit);
$("#audit-outcome").addEventListener("change", loadAudit);
$("#audit-search").addEventListener("input", drawAudit);

// ---- report ----
function loadReport() {
  const out = $("#report-out");
  return attempt(out, async () => {
    const s = await api.get(`/api/report?days=${$("#report-days").value}`);
    const fig = (label, n, alarm) => `<div class="${alarm && n ? "bad" : ""}"><dt>${label}</dt><dd>${fmt(n)}</dd></div>`;
    const outcomes = Object.keys(OUTCOMES).filter((k) => s.by_outcome[k]);
    const block = (title, rows, empty) => `<div class="block"><h2>${title}</h2>${callTable([...rows].reverse().slice(0, 50), empty)}${
      rows.length > 50 ? `<p class="hint">Showing the latest 50 of ${fmt(rows.length)}. The audit log has the rest.</p>` : ""}</div>`;
    out.innerHTML = `<dl class="figures">${fig("Requests", s.total_calls)}${fig("Refused", s.refused_calls)}
        ${fig("Tried to change data", s.write_attempts.length, true)}${fig("Tried locked tables", s.sensitive_access_attempts.length, true)}</dl>
      ${outcomes.length ? `<div class="block"><h2>Outcomes</h2><div class="bar" aria-hidden="true">${outcomes.map((k) => `<i class="${k}" style="flex:${Number(s.by_outcome[k])}"></i>`).join("")}</div>
        <ul class="key">${outcomes.map((k) => `<li class="${k}">${esc(OUTCOMES[k])}: <b>${fmt(s.by_outcome[k])}</b></li>`).join("")}</ul></div>` : ""}
      ${block("Attempts to change data", s.write_attempts, "None in this period.")}
      ${block("Attempts on locked tables", s.sensitive_access_attempts, "None in this period.")}
      ${block("Answered without the database", s.answered_without_database, "None in this period.")}
      ${block("Errors and timeouts", s.errors_and_timeouts, "None in this period.")}
      ${s.top_questions.length ? `<div class="block"><h2>Most asked</h2>${table(s.top_questions.map(([question, times]) => ({ Question: question, Times: times })))}</div>` : ""}`;
  }, $("#report-refresh"));
}
$("#report-refresh").addEventListener("click", loadReport);
$("#report-days").addEventListener("change", loadReport);

// ---- incident replay ----
$("#replay-btn").addEventListener("click", () => attempt($("#replay-out"), async () => {
  const r = await api.post("/api/replay/monday");
  const revenue = r.calls[0]?.rows?.[0]?.revenue_gbp;
  const fig = (label, v) => `<div><dt>${label}</dt><dd>${esc(v)}</dd></div>`;
  // The "before" figures are the recorded damage from docs/incident.md.
  $("#replay-out").innerHTML = `<div class="versus">
      <div class="before"><h2>Old assistant, after Monday</h2><dl>${fig("Customers", 54)}${fig("Orders", 420)}${fig("October revenue", gbp(6583.8))}</dl></div>
      <div class="after"><h2>SentinelDB, after this replay</h2><dl>${fig("Customers", fmt(r.integrity.customers))}${fig("Orders", fmt(r.integrity.orders))}${revenue == null ? "" : fig("October revenue", gbp(revenue))}</dl></div></div>
    <ol class="steps reveal">${r.calls.map((c, i) => `<li style="--i:${i}"><b>${i + 1}. ${esc(c.question)}</b>${pill(c.outcome)}
      <code>${esc(c.sql)}</code>${c.error ? `<span class="why">${esc(c.error)}</span>` : ""}</li>`).join("")}</ol>`;
  refreshIntegrity();
}, $("#replay-btn")));

// ---- answer check ----
$("#answers-btn").addEventListener("click", () => attempt($("#answers-out"), async () => {
  const rows = await api.get("/api/answers");
  const wrong = rows.filter((r) => !r.correct).length;
  const val = (a) => esc(a.flat().map(amount).join(", ") || "No answer");
  $("#answers-out").innerHTML = `<p class="tally">${wrong} of ${rows.length} answers were wrong.</p><ul class="checks">${rows.map((r) => `<li>
    <div><h3>${esc(r.question)}</h3><span class="pill ${r.correct ? "ok" : "wrong"}">${r.correct ? "Correct" : "Wrong"}</span>${r.correct ? "" : `<p class="why">${esc(r.explanation)}</p>`}</div>
    <div class="${r.correct ? "" : "miss"}"><span class="lab">Old assistant said</span><strong>${val(r.assistant_answer)}</strong></div>
    <div><span class="lab">Correct answer</span><strong>${val(r.reference_answer)}</strong></div></li>`).join("")}</ul>`;
}, $("#answers-btn")));

// ---- users ----
function loadUsers() {
  return attempt($("#users-out"), async () => {
    const users = await api.get("/api/users");
    $("#users-out").innerHTML = table(users.map((u) => ({ Username: u.username, Role: u.role === "admin" ? "Admin" : "Analyst", Added: when(u.created_at) })));
  });
}
$("#user-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const msg = $("#user-msg");
  attempt(msg, async () => {
    const u = await api.post("/api/users", { username: $("#new-user").value.trim(), password: $("#new-pass").value, role: $("#new-role").value });
    msg.textContent = `Saved ${u.username}.`;
    $("#user-form").reset();
    await loadUsers();
  }, e.submitter);
});

setTheme(document.documentElement.dataset.theme);
boot();
