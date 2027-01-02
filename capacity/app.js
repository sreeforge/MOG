"use strict";
const $ = id => document.getElementById(id);
const number = n => n.toLocaleString("en-US") + " kW";
let session, busy = false, pending;
function clearResult() {
  $("output").hidden = true;
  $("record").textContent = "";
  for (const id of ["numbers","explain","cut","downloads"]) $(id).replaceChildren();
  for (const el of $("history").children) el.removeAttribute("aria-current");
}
function reset() {
  session = pending = null;
  $("planning").hidden = $("facility").hidden = true;
  $("workspace").hidden = $("logout").hidden = true;
  $("start").hidden = false;
  $("history").replaceChildren();
  clearResult();
}
async function call(path, data, key) {
  const options = {cache:"no-store", mode:"same-origin", redirect:"error", headers:{}};
  if (data) {
    options.method = "POST";
    options.body = JSON.stringify(data);
    options.headers["Content-Type"] = "application/json";
    if (session) options.headers["X-CSRF-Token"] = session.csrf;
    if (key) options.headers["Idempotency-Key"] = key;
  }
  const response = await fetch("/v1/" + path, options);
  const value = await response.json();
  if (!response.ok) {
    if ([401,403].includes(response.status)) reset();
    throw new Error(value.error || "unavailable");
  }
  return value;
}
async function action(work) {
  if (busy) return;
  busy = true;
  $("workspace").inert = true;
  $("start").disabled = $("logout").disabled = true;
  try { await work(); }
  catch (e) {
    clearResult();
    if (!session) reset();
    $("notice").textContent = "Request incomplete · " + e.message + ". Check recent studies before retrying.";
  } finally {
    $("workspace").inert = false;
    $("start").disabled = $("logout").disabled = busy = false;
    if (!$("output").hidden) $("summary").focus({preventScroll:true});
  }
}
function select(req) {
  $("case").value = req.scenario;
  $("district").value = req.district_kw;
  $("reserve").value = req.reserve_kwh;
}
function template() { return session.scenarios.find(x => x.scenario === $("case").value); }
function show(saved) {
  clearResult();
  const {report, id, origin} = saved, r = report.result;
  if (report.mode !== "synthetic" || report.revision !== "mog.transfer/v1" ||
      !session.scenarios.some(x => x.template_sha256 === report.request.template_sha256)) {
    throw new Error("unsupported revision");
  }
  select(report.request);
  $("summary").textContent = "Study " + id.slice(0,8) + " · " + origin;
  for (const [label, key] of [["Demand","demand_kw"],["Available","available_kw"],
      ["At most delivered","deliverable_upper_kw"],["Minimum gap","shortfall_lower_kw"]]) {
    const box = document.createElement("div"), value = document.createElement("strong");
    value.textContent = number(r[key]);
    box.append(label,value);
    $("numbers").append(box);
  }
  $("explain").textContent = "Supply alone leaves " + number(r.supply_gap_kw) +
    " unmet. Transfer limits add " + number(r.transfer_gap_kw) + ".";
  $("cut").textContent = "One minimum cut · " + r.minimum_cut.map(x => x.id + " (" +
      number(x.capacity_kw) + ")").join(" + ") + ". Battery contribution is capped at " +
      number(r.battery_limit_kw) + ".";
  $("record").textContent = JSON.stringify(saved,null,2);
  for (const series of session.role === "advisor" ? [] : ["demand_kw","deliverable_upper_kw","shortfall_lower_kw"]) {
    const link = document.createElement("a");
    link.href = "/v1/studies/" + id + "/" + series + ".csv";
    link.textContent = series + ".csv";
    link.download = "";
    $("downloads").append(link);
  }
  $(id)?.setAttribute("aria-current","true");
  $("notice").textContent = "Saved · " + new Date(saved.created_unix*1000).toISOString() + " · synthetic";
  $("output").hidden = false;
}
async function recent() {
  const {studies} = await call("studies");
  $("history").replaceChildren();
  if (!studies.length) $("history").textContent = "No studies saved yet.";
  for (const row of studies) {
    const b = document.createElement("button");
    b.id = row.id;
    b.textContent = row.id.slice(0,8) + " · " + new Date(row.created_unix*1000).toISOString();
    b.onclick = () => action(async () => { pending = null; show(await call("studies/" + row.id)); });
    $("history").append(b);
  }
}
function start() {
  action(async () => {
    session = await call("session",{});
    $("planning").hidden = !session.energy;
    $("facility").hidden = !session.energy || session.role !== "analyst";
    select(session.scenarios[0]);
    $("history").parentElement.hidden = session.role === "advisor";
    $("downloads").parentElement.hidden = session.role === "advisor";
    document.querySelector(".run").textContent = session.role === "advisor" ? "Save proposal" : "Run study";
    for (const el of $("inputs").elements) el.disabled = session.role === "reader";
    $("notice").textContent = session.local ? "Single-user local lab · Synthetic inputs only" :
      "Study access · " + session.role;
    if (session.role !== "advisor") await recent();
    $("start").hidden = true;
    $("workspace").hidden = $("logout").hidden = false;
  });
}
$("inputs").oninput = () => {
  clearResult();
  pending = null;
  $("notice").textContent = "Inputs changed · Run to calculate.";
};
$("case").onchange = () => select(template());
$("inputs").onsubmit = event => {
  event.preventDefault();
  action(async () => {
    const data = {...template(), district_kw:$("district").valueAsNumber, reserve_kwh:$("reserve").valueAsNumber};
    pending ||= crypto.randomUUID();
    const saved = await call("studies",data,pending);
    if (session.role !== "advisor") await recent();
    show(saved);
    pending = null;
  });
};
$("logout").onclick = () => action(async () => {
  await call("logout",{});
  reset();
  $("notice").textContent = "Session ended on this browser.";
});
$("start").onclick = start;
start();
