import { $, button, clone, hint, pretty, saveFile, stamp } from "./energy-ui.js";
import { editor } from "./energy-editor.js";
import { results, brief } from "./energy-results.js";

const base = "/v1/energy/";
const cases = base + "cases";
const state = {};
let busy = false;
let retry = null;

const messages = {
  "different-calendar":"Choose two saved studies with the same area, time zone, day, first period, interval and duration.",
  "different-currency":"Choose two saved studies in the same currency. This workspace does no conversion.",
  "stale-reference":"The reference has changed. Reopen it and review its evidence before using it again.",
  "dispatch-required":"Choose two planning studies with dispatch results.",
  "economic-receipt":"Check the economic JSON report and its separately retained SHA-256.",
  "packet-mismatch":"Could not match the exported file to this review and its reports.",
  "large-case":"The combined file is too large. Export the reports separately.",
  "report-size":"Choose a compact report from the bounded worker, up to 96 KiB.",
  "ac-receipt":"Check the AC observation file and its separately retained SHA-256.",
  "feeder-pairs":"Use 1–64 independent identical pairs of parallel circuits.",
  "meter-var":"Use signed whole var up to 100 Mvar, or leave it unknown.",
  "native-disagreement":"A numerical value disagrees with the saved AC model. Review the source files.",
  "different-baseline":"This report used another baseline. Check the input, analysis time and code revision.",
  "economic-mismatch":"The reported intervals or totals disagree with the independently replayed schedule.",
  "session-expired":"Session expired. Open a new session and check recent studies.",
  "session-required":"Open a new session to continue.",
  "identity-required":"The host has not granted access.",
  "case-quota":"The case limit has been reached. Ask the host to preserve and review the archive.",
  "stale-head":"Another reviewer changed this case. Reopen the saved case before responding.",
  "different-reviewer-required":"A different analyst must respond to this proposal.",
  "evidence-held":"Evidence is held. Review the time window and withdrawn sources.",
  "unverifiable-case":"Stored evidence failed replay. Keep the original files for investigation.",
  "invalid-json":"Use a valid, non-duplicated JSON object.",
  "input-fields":"Import a v1 input file. Full case exports are for offline verification.",
  "invalid-id":"Use a unique lowercase ID, starting with a letter, up to 31 letters, numbers or hyphens.",
  "asset-mix":"Check unique IDs. Include a load, at most one turbine and at most three batteries.",
  "storage-bounds":"Check minimum, reserve, opening energy, maximum and capacity in that order. The end floor must fit.",
  "outside-day":"This window does not fit in one local day. Adjust the first period or count.",
  "profile-w":"Each profile value must be whole watts between zero and the rating.",
  "invalid-label":"Use 1–80 printable characters per label or assumption.",
  "source-window":"The expiry must follow the recorded time.",
  "interval-misaligned":"Check the period UTC keys against the selected local calendar.",
  "revision-or-mode":"Only synthetic mog.energy/v1 requests are accepted."
};
function errorText(error) {
  const code = error.message;
  return Object.hasOwn(messages, code) ? messages[code] :
    /^[a-z][a-z0-9_-]{1,48}$/.test(code) ? "Check " + pretty(code) + "." :
    "Request incomplete. Check the connection and recent studies before retrying.";
}

function notice(message="", warning=false) {
  $("notice").textContent = message;
  $("notice").classList.toggle("warning", warning);
}

function clear() {
  retry = null;
  for (const key of Object.keys(state)) delete state[key];
  for (const id of ["primary","leave","workspace","history","reader"]) $(id).hidden = true;
  for (const id of ["recent","inventory","profiles","settings","claims","fields","reader",
                    "dispatch","compare","evidence","template","topology"]) $(id).replaceChildren();
  for (const id of ["usage","notice","form-status","dialog-title","duration","count"]) $(id).textContent = "";
  for (const id of ["mode","objective","minutes"]) $(id).selectedIndex = 0;
  for (const id of ["series","limits","sources"]) $(id).open = false;
  $("file").value = "";
  $("editor").close();
  $("login").hidden = false;
}

async function call(path, payload, key, headers={}, binary=false) {
  const options = {cache:"no-store", mode:"same-origin", redirect:"error", headers};
  if (payload !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    if (state.session) options.headers["X-CSRF-Token"] = state.session.csrf;
    if (key) options.headers["Idempotency-Key"] = key;
    options.body = typeof payload === "string" ? payload : JSON.stringify(payload);
  }
  const response = await fetch(path, options);
  if (binary && response.ok) return response.arrayBuffer();
  const value = await response.json();
  if (!response.ok) {
    if ([401,403].includes(response.status)) clear();
    throw new Error(value.error || "request-failed");
  }
  return value;
}

async function work(task) {
  if (busy) return;
  busy = true;
  const areas = ["primary","leave","workspace","history","reader","login"];
  for (const id of areas) $(id).inert = true;
  $("run").setAttribute("aria-busy","true");
  try {
    await task();
  } catch (error) {
    if (!state.session) clear();
    notice(errorText(error), true);
    $("notice").focus();
  } finally {
    busy = false;
    for (const id of areas) $(id).inert = false;
    $("run").removeAttribute("aria-busy");
  }
}

function tab(id, focus=false) {
  for (const t of $("tabs").children) {
    const key = t.getAttribute("aria-controls");
    const active = key === id;
    t.setAttribute("aria-selected", String(active));
    t.tabIndex = active ? 0 : -1;
    $(key).hidden = !active;
    if (focus && active) t.focus();
  }
}
for (const button of $("tabs").children) {
  button.onclick = () => tab(button.getAttribute("aria-controls"));
  button.onkeydown = event => {
    const tabs = [...$("tabs").children];
    const i = tabs.indexOf(button);
    const idx = {ArrowLeft:i-1, ArrowRight:i+1, Home:0, End:tabs.length-1}[event.key];
    if (idx === undefined) return;
    event.preventDefault();
    tab(tabs[(idx+tabs.length) % tabs.length].getAttribute("aria-controls"), true);
  };
}

function changed() {
  state.current = null;
  state.dirty = true;
  retry = null;
  for (const item of $("recent").children) item.removeAttribute("aria-current");
  notice("Draft changed. Run a study to update the results.");
  results(state);
}

const validate = input => call(base + "validate", input);
const render = editor(state, {changed, validate, errorText,
  calendar:async (time,count) => (await call(base + "calendar", {time,count})).periods});
function discard() {
  return !state.dirty || window.confirm("Replace the unsaved draft? Saved studies will remain available.");
}
function load(draft, template, saved=null) {
  state.draft = clone(draft);
  state.template = template;
  state.dirty = false;
  state.current = saved;
  retry = null;
  $("template").replaceChildren();
  for (const [key, obj] of Object.entries(state.setup.examples)) {
    $("template").add(new Option(obj.name, key));
  }
  if (template === "custom") $("template").add(new Option(draft.name, "custom"));
  render();
  results(state, annotate, () => work(() => open(saved.id, "evidence")), download, checkWorker, compareSaved, exportPacket);
}
function show(saved, view) {
  const report = saved.package.artifact;
  if (report.mode !== "synthetic" || report.operational_authority !== false ||
      report.revision !== "mog.energy-report/v1") throw new Error("revision-or-mode");
  load(report.request, "custom", saved);
  const alerts = [];
  if (saved.brief.at_capture.length) alerts.push("held at capture");
  if (saved.brief.current_holds.length) alerts.push("current evidence held");
  if (saved.brief.response_pending) alerts.push("response pending");
  if (saved.package.case.notes.some(n => n.action === "respond" && n.reason === "challenge")) {
    alerts.push("challenge in review history");
  }
  notice(["Saved study " + saved.id.slice(0,8), pretty(report.status), ...alerts,
    stamp(saved.brief.as_of)].join(" · "), report.status !== "modeled" || alerts.length > 0);
  tab(view);
  for (const item of $("recent").children) {
    if (item.dataset.id === saved.id) item.setAttribute("aria-current", "true");
    else item.removeAttribute("aria-current");
  }
}
async function open(id, view="dispatch") {
  if (!discard()) return;
  if (state.session.role === "reader") {
    // A failed recheck must not leave an older brief on display as the current one.
    const root = $("reader");
    root.hidden = true;
    root.replaceChildren();
    const data = await call(cases + "/" + id + "/brief");
    brief(root, data, () => work(() => open(id)));
    root.hidden = false;
    notice("Study " + id.slice(0,8) + " · " + pretty(data.status),
      data.current_holds.length > 0 || data.at_capture.length > 0);
    requestAnimationFrame(() => {
      if (!root.hidden && !busy) root.querySelector("h2")?.focus();
    });
    return;
  }
  show(await call(cases + "/" + id), view);
}
async function recent(cursor) {
  const {cases:items,usage,before} = await call(cases + (cursor ? "/before/" + cursor : ""));
  $("usage").textContent = usage ? usage.cases + " of " + usage.case_limit + " studies · " +
    usage.revisions + " review records including captures · " +
    Math.ceil(usage.artifact_bytes / 1024) + " KiB of study data · results verified on opening" : "";
  $("recent").replaceChildren();
  if (!items.length) $("recent").append(hint("No studies saved in this workspace yet."));
  for (const item of items) {
    const node = button(item.id.slice(0,8) + " · " + stamp(item.created),
      () => work(() => open(item.id)), "");
    node.dataset.id = item.id;
    if (state.current?.id === item.id) node.setAttribute("aria-current","true");
    $("recent").append(node);
  }
  if (before) $("recent").append(button("Older studies", () => work(() => recent(before))));
  if (cursor) $("recent").append(button("Newest studies", () => work(recent)));
  $("history").hidden = false;
}

async function write(path, data, view) {
  const signature = JSON.stringify([path,data]);
  if (!retry || retry.signature !== signature) retry = {signature,key:crypto.randomUUID()};
  const value = await call(path, data, retry.key);
  show(value, view);
  await recent();
}
function download(file) {
  work(async () => {
    const saved = state.current;
    const response = await fetch(cases + "/" + saved.id + "/" + file, {
      mode:"same-origin", cache:"no-store", redirect:"error", headers:{"X-MOG-Head":saved.brief.head}
    });
    if (!response.ok) {
      if ([401,403].includes(response.status)) clear();
      throw new Error((await response.json()).error);
    }
    const csv = file === "intervals.csv";
    const type = csv ? "text/csv" : "application/json";
    if (!response.headers.get("Content-Type")?.startsWith(type)) throw new Error("export-format");
    saveFile(saved.id + "-" + file + (csv ? "" : ".json"), await response.arrayBuffer(), type);
  });
}
function compareSaved(display) {
  work(async () => {
    const ref = state.reference;
    const saved = state.current;
    const {comparison, receipt} = await call(cases + "/" + saved.id + "/compare", {
      head:saved.brief.head, reference_id:ref.id, reference_head:ref.head
    });
    if (comparison.revision !== "mog.energy-alternatives/v1" || comparison.operational_authority !== false ||
        comparison.reference.head !== ref.head || comparison.candidate.head !== saved.brief.head ||
        !/^[a-f0-9]{64}$/.test(receipt)) throw new Error("different-comparison");
    display(comparison, receipt);
    notice("Compared both saved revisions. Review service levels and unmet constraints alongside cost.");
  });
}

function checkWorker(kind, file, receipt, showComparison) {
  work(async () => {
    const saved = state.current;
    if (!file || !/^[a-f0-9]{64}$/.test(receipt)) throw new Error(kind + "-receipt");
    if (file.size > state.setup.max_check) throw new Error("report-size");
    const raw = new TextDecoder("utf-8", {fatal:true}).decode(await file.arrayBuffer());
    const checked = await call(cases + "/" + saved.id + "/" + kind + "-check", raw, null,
      {"X-MOG-Head":saved.brief.head,"X-MOG-Receipt":receipt});
    const revision = kind === "ac" ? "mog.meter-comparison/v1" : "mog.energy-comparison/v1";
    if (checked.revision !== revision || checked.head !== saved.brief.head ||
        checked[kind + "_sha256"] !== receipt || checked.operational_authority !== false ||
        checked.original_sha256 !== saved.package.case.base.binding.result_sha256)
      throw new Error(kind + "-mismatch");
    showComparison(checked, {receipt, content:raw});
    notice((kind === "ac" ? "AC observations checked." : "Candidate schedule replayed.") +
      " Open Evidence to save a linked case. The original remains unchanged.");
  });
}
function exportPacket(checks, showHead) {
  work(async () => {
    const saved = state.current;
    const raw = await call(cases + "/" + saved.id + "/packet", checks, null,
      {"X-MOG-Head":saved.brief.head}, true);
    // Save the original bytes. Parsing and re-serializing can alter numerical tokens.
    const {artifact, case:review} = JSON.parse(new TextDecoder("utf-8", {fatal:true}).decode(raw));
    if (artifact.revision !== "mog.energy-evidence/v1" || artifact.original_head !== saved.brief.head ||
        artifact.operational_authority !== false || !/^[a-f0-9]{64}$/.test(review.head) ||
        Object.keys(artifact.checks).length !== Object.keys(checks).length ||
        Object.entries(checks).some(([kind, file]) => artifact.checks[kind]?.receipt !== file.receipt))
      throw new Error("packet-mismatch");
    const stem = saved.id + "-" + review.head.slice(0,12);
    saveFile(stem + ".json", raw);
    showHead(review.head, stem);
    notice("Linked case prepared. Keep the new head and original receipts separately.");
  });
}

function annotate(data) {
  work(() => write(cases + "/" + state.current.id + "/reviews", data, "evidence"));
}

function start() {
  work(async () => {
    clear();
    state.session = await call("/v1/session", {});
    if (!state.session.energy) {
      clear();
      throw new Error("analyst-or-reader-required");
    }
    $("login").hidden = true;
    $("leave").hidden = false;
    if (state.session.role === "analyst") {
      state.setup = await call(base + "examples");
      load(state.setup.examples.home, "home");
      tab("site");
      $("workspace").hidden = $("primary").hidden = false;
      notice();
    } else notice("Read-only study briefs. Choose a saved study.");
    await recent();
  });
}

$("template").onchange = event => {
  const key = event.target.value;
  if (key === "custom" || !discard()) {
    event.target.value = state.template;
    return;
  }
  load(state.setup.examples[key], key);
  tab("site");
  notice();
};
$("run").onclick = () => work(() => write(cases, state.draft, "dispatch"));
$("import").onclick = () => $("file").click();
$("file").onchange = () => work(async () => {
  const file = $("file").files[0];
  $("file").value = "";
  if (!file || !discard()) return;
  if (file.size > state.setup.max_input) throw new Error("input-size");
  const raw = new TextDecoder("utf-8", {fatal:true}).decode(await file.arrayBuffer());
  const checked = await validate(raw);
  load(checked.request, "custom");
  state.dirty = true;
  tab("site");
  const missing = checked.missing.length + checked.holds.length;
  notice(missing ? "Imported draft has missing or held inputs. Review sources before use." :
    "Imported draft. Review the input source declarations before running.", !!missing);
});
$("leave").onclick = () => work(async () => {
  if (!discard()) return;
  try { await call("/v1/logout", {}); } finally { clear(); }
  notice("Session ended on this browser.");
});
$("refresh").onclick = () => work(recent);
$("login").onclick = start;
window.addEventListener("pagehide", clear);
window.addEventListener("pageshow", event => { if (event.persisted) start(); });
start();
