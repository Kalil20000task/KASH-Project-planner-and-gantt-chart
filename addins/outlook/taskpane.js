/* KASH Outlook add-in: reads the open email and sends it to the KASH ingest API.
   "Enter / adjust details" shows an editable form (activity, dates, confirmed/planned, people, notes, SAL)
   that the recipient can fill or correct before sending. Everything becomes a proposal in KASH -> Review changes. */
const OPERATIONS = [
  ["manual", "Enter / adjust details", "Pick the activity, set dates, people and notes yourself"],
  ["analyze", "Analyse for the plan", "Let KASH read the email and propose the changes"],
  ["sal", "SAL / meeting notes", "Progress-meeting notes with decisions per activity"],
  ["transcribe", "Transcribe voice message", "Transcribe audio attachments and archive, no proposal"],
  ["archive", "Archive only", "Keep the email and attachments in KASH"],
];
const MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024;
const $ = (id) => document.getElementById(id);
let PLAN = null;      // {projects, tasks, resources} from /api/plan
let BODY = "";        // cached email text

function store(key, value) { try { localStorage.setItem("kash." + key, value); } catch (e) {} }
function load(key, fallback) { try { return localStorage.getItem("kash." + key) || fallback; } catch (e) { return fallback; } }
function show(msg, kind) { const r = $("result"); r.textContent = msg; r.className = kind || ""; }
function apiUrl() { return load("url", location.origin).replace(/\/$/, ""); }
function el(tag, attrs, text) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) e[k] = v;
  if (text !== undefined) e.textContent = text;
  return e;
}

async function api(path, options) {
  const token = load("token", "");
  if (!token) { $("settings").open = true; throw new Error("enter the API token in Connection settings first"); }
  const res = await fetch(apiUrl() + path, Object.assign({}, options || {}, {
    headers: { "Content-Type": "application/json", "X-KASH-Token": token },
  }));
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

/* ---------------- operations ---------------- */
function currentOp() { const c = document.querySelector("input[name=op]:checked"); return c ? c.value : "manual"; }

function renderOps(hasAudio) {
  const def = load("op", hasAudio ? "transcribe" : "manual");
  $("ops").innerHTML = "";
  for (const [value, title, hint] of OPERATIONS) {
    const row = el("label", { className: "op" });
    const input = el("input", { type: "radio", name: "op", value, checked: value === def });
    input.onchange = () => { store("op", value); toggleForm(); };
    const span = el("span");
    span.appendChild(el("b", {}, title));
    span.appendChild(el("br"));
    span.appendChild(el("span", { className: "muted" }, hint));
    row.appendChild(input); row.appendChild(span);
    $("ops").appendChild(row);
  }
  toggleForm();
}

function toggleForm() {
  const manual = currentOp() === "manual";
  $("form").style.display = manual ? "block" : "none";
  if (manual && !PLAN) loadPlan();
}

/* ---------------- editable form ---------------- */
async function loadPlan() {
  try {
    PLAN = await api("/api/plan");
  } catch (e) {
    PLAN = null;
    return show("Could not load the plan: " + e.message, "err");
  }
  const t = $("f_task"); t.innerHTML = "";
  t.appendChild(el("option", { value: "" }, "＋ New activity / meeting"));
  for (const p of PLAN.projects) {
    const og = el("optgroup", { label: `${p.code} - ${p.name}` });
    for (const k of PLAN.tasks.filter((x) => x.project === p.code)) {
      og.appendChild(el("option", { value: k.code }, `${k.code} · ${k.title}`));
    }
    t.appendChild(og);
  }
  t.onchange = () => fillFromTask(t.value);
  const pr = $("f_project"); pr.innerHTML = "";
  for (const p of PLAN.projects) pr.appendChild(el("option", { value: p.code }, `${p.code} - ${p.name}`));
  const ppl = $("f_people"); ppl.innerHTML = "";
  let grp = null;
  for (const r of PLAN.resources) {
    if (r.group !== grp) { grp = r.group; ppl.appendChild(el("div", { className: "grp" }, grp || "Other")); }
    const lab = el("label");
    lab.appendChild(el("input", { type: "checkbox", value: r.name, className: "person" }));
    lab.appendChild(el("span", {}, r.name));
    ppl.appendChild(lab);
  }
  const co = $("f_salco"); co.innerHTML = "";
  co.appendChild(el("option", { value: "Internal" }, "Internal"));
  for (const r of PLAN.resources.filter((x) => x.group === "Fornitori")) co.appendChild(el("option", { value: r.name }, r.name));
  fillFromTask("");
}

function setState(v) { for (const r of document.querySelectorAll("input[name=f_state]")) r.checked = r.value === v; }
function setPeople(names) { for (const c of document.querySelectorAll(".person")) c.checked = (names || []).includes(c.value); }

function fillFromTask(code) {
  const k = PLAN && PLAN.tasks.find((x) => x.code === code);
  $("f_task").value = k ? k.code : "";
  $("newbox").style.display = k ? "none" : "block";
  const item = Office.context.mailbox.item;
  $("f_title").value = k ? k.title : (item && item.subject) || "";
  $("f_start").value = k ? k.start : "";
  $("f_due").value = k ? k.due : "";
  setState(k ? k.plan_state : "planned");
  $("f_status").value = "";
  setPeople(k ? k.resources : []);
  if (k) $("f_project").value = k.project;
  $("f_ms").checked = k ? k.is_milestone : true;
}

function applySuggestion(f) {
  if (f.task_code !== undefined && PLAN.tasks.some((x) => x.code === f.task_code)) fillFromTask(f.task_code);
  else if (f.task_code === "") fillFromTask("");
  if (f.project_code) $("f_project").value = f.project_code;
  if (f.title) $("f_title").value = f.title;
  if (f.start_date) $("f_start").value = f.start_date;
  if (f.due_date) $("f_due").value = f.due_date;
  if (f.plan_state) setState(f.plan_state);
  if (f.status) $("f_status").value = f.status;
  if (f.is_milestone !== undefined) $("f_ms").checked = !!f.is_milestone;
  if (f.resources && f.resources.length) setPeople(f.resources);
  if (f.sal_note) $("f_sal").value = f.sal_note;
  if (f.sal_date) $("f_saldate").value = f.sal_date;
}

async function fillFromEmail() {
  const item = Office.context.mailbox.item;
  $("fill").disabled = true; $("fillinfo").textContent = "Reading the email…";
  try {
    if (!PLAN) await loadPlan();
    BODY = BODY || await getBody(item);
    const s = await api("/api/suggest", { method: "POST", body: JSON.stringify({ subject: item.subject || "", body: BODY }) });
    applySuggestion(s.form || {});
    const q = (s.questions || []).join(" ");
    $("fillinfo").textContent = (Object.keys(s.form || {}).length ? "Filled - please check every field. " : "Nothing found - fill in manually. ")
      + (q ? "Note: " + q : "");
  } catch (e) {
    $("fillinfo").textContent = "Suggestion failed: " + e.message;
  } finally { $("fill").disabled = false; }
}

function readForm() {
  const state = document.querySelector("input[name=f_state]:checked");
  return {
    task_code: $("f_task").value, project_code: $("f_project").value, title: $("f_title").value.trim(),
    is_milestone: $("f_ms").checked, start_date: $("f_start").value, due_date: $("f_due").value,
    plan_state: state ? state.value : "planned", status: $("f_status").value,
    resources: [...document.querySelectorAll(".person:checked")].map((c) => c.value),
    notes: $("f_notes").value.trim(), sal_note: $("f_sal").value.trim(), sal_date: $("f_saldate").value,
    sal_company: $("f_salco").value,
  };
}

function validate(f) {
  if (!f.task_code && !f.title) return "Give the new activity / meeting a title.";
  if (!f.task_code && !f.start_date && !f.due_date) return "Set a date for the new activity / meeting.";
  if (f.start_date && f.due_date && f.due_date < f.start_date) return "The end date is before the start date.";
  return "";
}

/* ---------------- email reading + send ---------------- */
function getBody(item) {
  return new Promise((resolve) =>
    item.body.getAsync(Office.CoercionType.Text, (r) => resolve(r.status === Office.AsyncResultStatus.Succeeded ? r.value : "")));
}

function getAttachment(item, att) {
  return new Promise((resolve) => {
    if (att.attachmentType !== Office.MailboxEnums.AttachmentType.File || att.isInline) return resolve(null);
    if (att.size > MAX_ATTACHMENT_BYTES) return resolve({ skipped: `${att.name} (larger than 25 MB)` });
    item.getAttachmentContentAsync(att.id, (r) => {
      if (r.status !== Office.AsyncResultStatus.Succeeded || r.value.format !== Office.MailboxEnums.AttachmentContentFormat.Base64) {
        return resolve({ skipped: att.name });
      }
      resolve({ name: att.name, content_base64: r.value.content, content_type: att.contentType || "" });
    });
  });
}

async function send() {
  const item = Office.context.mailbox.item;
  const operation = currentOp();
  let form = null;
  if (operation === "manual") {
    if (!PLAN) return show("The activity list is not loaded yet - check the connection settings.", "err");
    form = readForm();
    const err = validate(form);
    if (err) return show(err, "err");
  }
  $("send").disabled = true;
  show("Reading the email…");
  try {
    BODY = BODY || await getBody(item);
    const attachments = [], skipped = [];
    for (const a of item.attachments || []) {
      const r = await getAttachment(item, a);
      if (r && r.skipped) skipped.push(r.skipped); else if (r) attachments.push(r);
    }
    show(operation === "archive" || operation === "manual" ? "Sending…" : "Sending and analysing (this can take a few seconds)…");
    const data = await api("/api/ingest", {
      method: "POST",
      body: JSON.stringify({
        operation, channel: "outlook", subject: item.subject || "",
        sender: item.from ? `${item.from.displayName} <${item.from.emailAddress}>` : "",
        body: BODY, external_id: item.internetMessageId || item.itemId || "",
        received: item.dateTimeCreated ? item.dateTimeCreated.toISOString() : "", attachments, form,
      }),
    });
    let msg = data.message || "Sent.";
    if (data.transcripts && data.transcripts.length) msg += ` Transcribed ${data.transcripts.length} voice message(s).`;
    if (skipped.length) msg += ` Not sent: ${skipped.join(", ")}.`;
    if (data.errors && data.errors.length) msg += ` Problems: ${data.errors.join("; ")}`;
    show(msg + (data.proposal_id ? " Open KASH → Review changes to approve." : ""), data.errors && data.errors.length ? "err" : "ok");
    if (operation === "manual" && data.proposal_id) { $("f_notes").value = ""; $("f_sal").value = ""; $("f_saldate").value = ""; }
  } catch (e) {
    show("Could not send: " + e.message, "err");
  } finally {
    $("send").disabled = false;
  }
}

function init() {
  if (!$("form") || !$("fill")) {  // old cached page + new script
    const r = $("result");
    if (r) r.textContent = "KASH was updated - close this panel and open it again (or press Ctrl+F5).";
    return;
  }
  const item = Office.context.mailbox && Office.context.mailbox.item;
  show(""); BODY = "";
  $("url").value = load("url", location.origin);
  $("token").value = load("token", "");
  $("save").onclick = () => {
    store("url", $("url").value.trim()); store("token", $("token").value.trim());
    PLAN = null; show("Settings saved.", "ok"); toggleForm();
  };
  if (!item) { renderOps(false); return show("Open an email to use this add-in.", "err"); }
  $("subject").textContent = item.subject || "(no subject)";
  $("from").textContent = item.from ? `From: ${item.from.displayName} <${item.from.emailAddress}>` : "";
  const atts = (item.attachments || []).filter((a) => !a.isInline);
  const audio = atts.filter((a) => /^audio\//.test(a.contentType || "") || /\.(mp3|wav|m4a|ogg|webm|mp4|mpeg|mpga)$/i.test(a.name));
  $("atts").innerHTML = "";
  for (const a of atts) $("atts").appendChild(el("div", { className: "att" }, `📎 ${a.name}${audio.includes(a) ? " 🎙️" : ""}`));
  $("fill").onclick = fillFromEmail;
  $("f_notes").value = ""; $("f_sal").value = ""; $("f_saldate").value = ""; $("fillinfo").textContent = "";
  renderOps(audio.length > 0);
  if (PLAN) fillFromTask("");
  if (!load("token", "")) $("settings").open = true;
  $("send").disabled = false;
  $("send").onclick = send;
}

Office.onReady(() => {
  init();
  if (Office.context.mailbox && Office.context.mailbox.addHandlerAsync) {
    Office.context.mailbox.addHandlerAsync(Office.EventType.ItemChanged, init);  // pinned pane follows the email
  }
});
