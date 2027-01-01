// Everything from the server is placed with textContent, never parsed as HTML:
// run ids, step ids and notes are chosen by agents and cannot be trusted.
const $ = (id) => document.getElementById(id);

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function call(path, method = "GET") {
  const response = await fetch(path, { method, headers: { "X-API-Key": $("key").value } });
  const body = await response.json();
  if (!response.ok) throw new Error(`${response.status}: ${body.detail}`);
  return body;
}

function row(cells, tag = "td") {
  const tr = element("tr");
  for (const [text, className] of cells) tr.append(element(tag, text, className));
  return tr;
}

function table(headings, rows) {
  const node = element("table");
  node.append(row(headings.map((h) => [h]), "th"), ...rows);
  return node;
}

async function showRun(runId) {
  const data = await call(`/runs/${encodeURIComponent(runId)}/timeline`);
  const steps = data.actions.map((a) =>
    row([[a.step_id], [a.tool], [a.status, `status ${a.status}`], [a.attempts], [a.undo_status]]));
  const events = data.events.map((e) =>
    row([[new Date(e.at).toLocaleTimeString()], [e.kind, `status ${e.kind}`], [e.step_id],
         [e.actor], [e.detail]]));
  $("timeline").replaceChildren(
    element("h2", runId),
    table(["Step", "Tool", "Status", "Attempts", "Undo"], steps),
    element("h3", "History"),
    table(["Time", "Event", "Step", "By", "Detail"], events));
}

async function showRuns() {
  const runs = await call("/runs");
  $("runs").replaceChildren(...runs.map((run) => {
    const states = Object.entries(run.statuses).map(([s, n]) => `${n} ${s}`).join(", ");
    const button = element("button", run.run_id);
    button.append(element("small", states));
    button.addEventListener("click", () => attempt(async () => {
      await showRuns(); // so the counts on the left are current too
      await showRun(run.run_id);
    }));
    return button;
  }));
  $("message").textContent = runs.length ? "Choose a run." : "No runs yet.";
}

async function attempt(work) {
  $("message").textContent = "";
  try {
    await work();
  } catch (error) {
    $("message").textContent = error.message;
  }
}

$("login").addEventListener("submit", (event) => {
  event.preventDefault();
  attempt(showRuns);
});

$("sample").addEventListener("click", () => attempt(async () => {
  const made = await call("/demo/sample-run", "POST");
  await showRuns();
  await showRun(made.run_id);
}));
