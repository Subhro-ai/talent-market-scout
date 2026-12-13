const requestForm = document.getElementById("request-form");
const pause = document.getElementById("pause");
const pauseTitle = document.getElementById("pause-title");
const pauseForm = document.getElementById("pause-form");
const statusLine = document.getElementById("status");
const errorLine = document.getElementById("error");
const brief = document.getElementById("brief");
const codeField = document.getElementById("code-field");
const codeInput = document.getElementById("access-code");

let threadId = null;

function show(el, on) { el.hidden = !on; }

function setBusy(busy) {
  show(statusLine, busy);
  statusLine.textContent = busy ? "Running. Fetching and analysing postings takes a minute or two." : "";
  document.querySelectorAll("button").forEach((b) => { b.disabled = busy; });
}

async function call(url, body) {
  setBusy(true);
  show(errorLine, false);
  try {
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Access-Code": codeInput.value.trim() },
      body: JSON.stringify(body),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || resp.statusText);
    handle(data);
  } catch (err) {
    errorLine.textContent = `Error: ${err.message}`;
    show(errorLine, true);
  } finally {
    setBusy(false);
  }
}

function field(labelText, name, value = "") {
  const label = document.createElement("label");
  label.textContent = labelText;
  const input = document.createElement("input");
  input.name = name;
  input.value = value;
  label.appendChild(input);
  return label;
}

function button(text, onClick, secondary = false) {
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = text;
  if (secondary) b.className = "secondary";
  b.addEventListener("click", onClick);
  return b;
}

function resume(value) {
  show(pause, false);
  call(`/api/runs/${threadId}/resume`, { value });
}

function renderQuestions(questions) {
  pauseTitle.textContent = "A few questions before searching";
  pauseForm.replaceChildren(...questions.map((q, i) => field(q, `q${i}`)));
  pauseForm.appendChild(button("Continue", () => {
    resume(questions.map((_, i) => pauseForm.elements[`q${i}`].value));
  }));
}

function renderPlan(plan) {
  pauseTitle.textContent = "Search plan: approve or edit";
  pauseForm.replaceChildren(
    field("Titles (comma separated)", "titles", plan.titles.join(", ")),
    field("Where (empty for whole country)", "where", plan.where),
    field("Max days old", "max_days_old", plan.max_days_old),
  );
  pauseForm.appendChild(button("Approve", () => resume({ edits: {} })));
  pauseForm.appendChild(button("Search with edits", () => {
    const f = pauseForm.elements;
    resume({
      edits: {
        titles: f.titles.value.split(",").map((t) => t.trim()).filter(Boolean),
        where: f.where.value.trim(),
        max_days_old: parseInt(f.max_days_old.value, 10) || plan.max_days_old,
      },
    });
  }, true));
}

function handle(data) {
  threadId = data.thread_id;
  if (data.status === "paused") {
    if (data.interrupt.kind === "questions") renderQuestions(data.interrupt.questions);
    else renderPlan(data.interrupt.plan);
    show(pause, true);
    return;
  }
  brief.innerHTML = data.html;
  show(brief, true);
}

requestForm.addEventListener("submit", (e) => {
  e.preventDefault();
  show(brief, false);
  show(pause, false);
  const body = {};
  new FormData(requestForm).forEach((v, k) => { if (k !== "access_code" && v.trim()) body[k] = v.trim(); });
  localStorage.setItem("accessCode", codeInput.value.trim());
  call("/api/runs", body);
});

fetch("/api/config").then((r) => r.json()).then((cfg) => {
  if (!cfg.access_code_required) return;
  codeInput.required = true;
  codeInput.value = localStorage.getItem("accessCode") || "";
  show(codeField, true);
});
