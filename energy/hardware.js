import { $, button, details, el, hint, saveFile, table } from "./energy-ui.js";
import { audit, fleet, format, inventory, panel, resizePlot, row, signals, stack, title } from "./hardware-view.js";
import { simulation, tools } from "./hardware-forms.js";

const prefix="/v1/energy/hardware/";
const panels={inventory, signals, orders, fleet, audit};
const errors=new Map([
  ["analyst-required","This workspace is limited to analysts."],
  ["origin","Use the origin configured for this workspace."],
  ["session-expired","Session expired. Open a session again."],
  ["session-required","Open a session to continue."],
  ["body-size","Choose a file below 96,000 bytes. Imported sites have a 72,000-byte limit."],
  ["site-size","This site exceeds 72,000 bytes. Split it into smaller study windows."],
  ["sample-count","This window holds at most 192 events. Export before starting another window."],
  ["source-sequence","Check the sequence or start another window. Source numbers end at 2,147,483,647."],
  ["time-out-of-range","Choose a time between 2000 and 2099 UTC."],
  ["binary-range","Use 1 for the active state and 0 for the inactive state."],
  ["loop-range","Set a higher value at 20 mA than at 4 mA."],
  ["percentage-range","Use a value between 0 and 100 percent."],
  ["absolute-zero","Use a temperature of at least −273.15 °C."],
  ["invalid-json","Invalid JSON. Check spelling, duplicate keys and number formats."],
  ["site-fields","Choose a MOG site or record. For an interchange file, select its import format."],
  ["record-mismatch","This record does not replay to its saved receipt. Check the original file."],
  ["capture-station","Compare two recorder exports for the same station."],
  ["capture-files","Choose matching CFG and DAT files with the same base name."],
  ["capture-length","Use at most 4,096 bytes of configuration and 48,000 bytes of samples."],
  ["capture-text","Use redacted ASCII text files. Binary recordings are unsupported."],
  ["capture-config","Use a redacted 1999 ASCII configuration and data pair."],
  ["capture-edition","Only the COMTRADE 1999 ASCII excerpt is accepted."],
  ["capture-source","This excerpt differs from the recorded import. Check its original envelope."],
  ["capture-profile","Use one uniform rate, 50 or 60 Hz, ASCII and a time multiplier of one."],
  ["capture-offset","Supply an explicit recorder offset such as +05:30 or +00:00."],
  ["capture-time-grid","Sample times disagree with the declared rate. Check the recording."],
  ["capture-window","Place the trigger within the sample window and evaluate after it ends."],
  ["export-clock-bound","Use a whole number from 1 to 86,400,000 ms or leave the clock bound unknown."],
  ["export-clock-format","Only historian CSV, PI and PubSub imports accept a millisecond clock bound."],
  ["series-count","Select 2–8 export envelopes from the same source."],
  ["series-size","Keep the combined export below 96,000 bytes, including the series wrapper."],
  ["series-format","Use one of the historian CSV, PI snapshot or PubSub formats."],
  ["series-window","Choose complete MOG import envelopes, one per file."],
  ["series-scope","The export format, owner, site ID, name and source label must match."],
  ["series-clock","Clock bounds differ. Review the timing evidence before combining exports."],
  ["series-map","Point definitions or source metadata differ. Keep these windows separate."],
  ["series-order","Put exports in strictly increasing evaluation order."],
  ["series-receipt","Each receipt must follow the previous cutoff and be at or before its own cutoff."],
  ["series-coverage","Check the event counts and final evaluation time against the source files."],
  ["series-binding","This series differs from its recorded projection. Check the original exports."],
  ["history-header","The historian CSV needs the complete MOG column header and 1–192 events."],
  ["bill-series","Use two revisions of the same bill, with stable component references."],
  ["bill-revision","A changed bill must have a later version. Check the baseline and proposed files."],
  ["bom-fields","Use the redacted CycloneDX 1.6 projection. References and metadata are limited."],
  ["dependency-cycle","Circular prerequisites need review. Check the direction and type of each link."],
  ["ua-metadata-changed","The dataset contract changed. Open a separate window with the new field map."],
  ["ua-new-window-required","Split the export at the writer restart or sequence rollover."],
  ["tag-fields","Use only permitted tag fields. Remove paths, scripts, values and configuration."],
  ["scl-edition","Use a redacted SCL 2007B4 inventory with the correct namespace."],
  ["study-unresolved","This study has no selected dispatch. Review the inputs and evidence first."],
  ["alarm-hysteresis","The reset value must be lower than the review threshold."],
  ["duplicate-point","This ID already names a signal. Choose a different ID."],
  ["duplicate-asset","Choose a unique asset ID."],
  ["unsupported-protocol-version","The selected codec cannot read this protocol edition."],
  ["stale-head","Study changed. Reopen it to read the current version."],
  ["record-full","The rehearsal history is full. Export the record and begin a new exercise."],
  ["different-twin-scope","Choose the same site, owner and data lane as the current record."],
  ["choose-study","Save an energy study first."],
  ["request-failed","Workspace unavailable. Check the host and your receipt. No automatic retry."]
]);
let busy=false, dirty=false, session, generation=0;
const u={
  asset:id=>u.doc.assets.find(a=>a.id===id),
  status:id=>u.report.inventory.find(s=>s.id===id),
  point:id=>u.doc.points.find(p=>p.id===id),
  signal:id=>u.report.signals.find(p=>p.id===id),
  api:(path,body,headers)=>workspace(prefix+path,body,headers), workspace,
  select(id) {
    u.selected=id;
    u.pointKey=u.status(id).points[0] || u.doc.points[0]?.id;
    u.order=u.status(id).alarm_points[0];
    show("inventory",true);
  },
  openOrder(id) {
    u.order=id;
    if (id) u.selected=u.point(id).asset;
    show("orders",true);
  },
  openSignal(id) { u.pointKey=id; show("signals",true); },
  choose(id,job=null) {u.robot=id;u.job=job;show("fleet",true);},
  load,run,message,act,discard,
  async draft(doc,id) {load(await u.api("replay",doc));dirty=true;u.select(id);},
  download:()=>saveFile("mog-hardware-report.json",JSON.stringify(u.view))
};
Object.assign(u,tools(u));

function message(text="",failed=false) {
  const target=$("dialog").open && failed ? $("dialog-message") : $("notice");
  target.classList.toggle("error",failed);
  target.textContent=text;
  if (failed) target.focus();
}
function discard() {
  return !dirty || window.confirm("Leave this unexported exercise? Only the workspace audit receipts will remain.");
}
function clear() {
  generation++;
  session=null;
  dirty=false;
  if ($("dialog").open) $("dialog").close();
  for (const id of ["files","workspace","leave"]) $(id).hidden=true;
  for (const id of ["board","extra","dialog-form"]) $(id).replaceChildren();
  for (const id of ["view","doc","report","catalog","selected","pointKey","robot","order","job","filter"]) u[id]=null;
  $("login").hidden=false;
  $("boundary").textContent="Offline workspace · No equipment control";
  $("clock-at").textContent="";
}
async function workspace(path,payload,headers={}) {
  const token=generation;
  const options={cache:"no-store",mode:"same-origin",credentials:"same-origin",redirect:"error",headers};
  if (payload!==undefined) {
    options.method="POST";
    headers["Content-Type"]="application/json";
    if (session) headers["X-CSRF-Token"]=session.csrf;
    options.body=typeof payload==="string"?payload:JSON.stringify(payload);
  }
  const reply=await fetch(path,options);
  const data=await reply.json();
  if (generation!==token) throw new Error("session-expired");
  if (!reply.ok) {
    if ([401,403].includes(reply.status)) clear();
    throw new Error(data.error || "request-failed");
  }
  return data;
}
async function run(task) {
  if (busy) return;
  busy=true;
  message();
  $("dialog-message").textContent="";
  for (const id of ["files","leave","workspace","dialog-form","login"]) $(id).inert=true;
  try {
    await task();
  } catch(error) {
    const reason=/^[a-z][a-z0-9_-]{1,48}$/.test(error.message)?error.message:"request-failed";
    message(errors.get(reason) || "Input refused · "+title(reason)+". Check the file and its declared profile.",true);
  } finally {
    busy=false;
    for (const id of ["files","leave","workspace","dialog-form","login"]) $(id).inert=false;
  }
}
function load(view) {
  const {record,report}=view;
  if (report.operational_authority!==false || record.head!==report.head) throw new Error("record-mismatch");
  Object.assign(u,{view,report,doc:record.site,filter:"",selected:record.site.assets[0].id,
    pointKey:record.site.points[0]?.id,order:report.proposals[0]?.point,
    robot:record.site.inspection?.fleet[0].robot,job:null});
  dirty=false;
  $("files").hidden=$("workspace").hidden=false;
  $("boundary").textContent=({simulated:"Synthetic site",modeled:"Modeled study · Read only",
    "observed-export":"Unverified export · Read only"})[u.doc.lane]+" · No equipment control";
  const date=new Date(u.doc.now);
  const stamp=new Intl.DateTimeFormat("en-GB",{day:"2-digit",month:"short",year:"numeric",
    timeZone:"UTC"}).format(date);
  $("clock-at").dateTime=date.toISOString();
  $("clock-at").textContent=stamp+" · "+date.toISOString().slice(11,16)+" UTC";
  show("inventory");
}
function act(action) {
  const task=async()=>{
    const record=u.view.record;
    const key="K"+Array.from(crypto.getRandomValues(new Uint8Array(12)),x=>x.toString(16).padStart(2,"0")).join("");
    const next=await u.api("actions",{record,action},{"X-MOG-Head":record.head,"Idempotency-Key":key});
    const event=next.report.audit.at(-1);
    if (event.key!==key || event.before!==record.head) throw new Error("record-mismatch");
    Object.assign(u,{view:next,report:next.report,doc:next.record.site});
    dirty=true;
    if ($("dialog").open) $("dialog").close();
    if (event.accepted && action.kind==="inspect") u.choose(action.robot,key);
    else show(u.page,true);
    if (!event.accepted) message("Held · "+title(event.outcome)+". See Audit for the recorded decision.",true);
    else if (event.outcome==="held") message("Uncertain outcome recorded. No retry. Keep the robot and dock on hold.");
    else if (!["inspect","review"].includes(action.kind)) message("Recorded in this exercise. Export to keep the decision.");
  };
  return $("dialog").open ? task() : run(task);
}

function orders(u) {
  const a=u.asset(u.selected), status=u.status(a.id);
  const side=stack(el("h2","Work orders"));
  const body=stack();
  const active=u.report.proposals.find(v=>v.point===u.order);
  if (!u.report.proposals.length) side.append(hint("No active alarm."));
  for (const p of u.report.proposals) {
    const entry=button([el("b",u.asset(p.asset).name),el("small",u.point(p.point).name+" · "+title(p.state))],
      ()=>u.openOrder(p.point),"pick");
    entry.setAttribute("aria-pressed",String(p===active));
    side.append(entry);
  }
  side.append(el("h3","Lifecycle"),el("b",a.name),hint(title(status.stage)+" · "+a.owner));
  if (status.holds.length) side.append(hint(status.holds.map(title).join(", ")));
  if (u.doc.lane==="simulated" && u.catalog.stages[status.stage].length) {
    if (a.owner!==u.doc.owner) side.append(hint("This record belongs to another owner."));
    else if (["protected","unknown"].includes(a.zone) || status.role==="local" || a.kind==="nuclear-grid-boundary") {
      side.append(hint("Lifecycle authority stays with the local operator."));
    } else side.append(button("Plan lifecycle change",()=>u.lifecycle(a),"outline"));
  }
  if (u.report.plans[a.id]) side.append(hint("Patch proposed · "+u.report.plans[a.id].proposed+". No installation."));
  if (!active) {
    body.append(el("h2",a.name),hint("Select an alarm or review the lifecycle of this asset."),
      button("Open inventory",()=>u.select(a.id),"outline"));
  } else {
    const p=u.point(active.point);
    const cfg=p.alarm;
    const current=active.latest;
    body.append(row(el("h2",a.name),button("View signal",()=>u.openSignal(p.id),"outline")),
      el("h3",p.name+" · "+format(current?.milli,p.unit)),
      hint("Raised at sample "+active.alarm_seq+" · Review at "+format(cfg.high_milli,p.unit)+
        " · Reset at "+format(cfg.reset_milli,p.unit)+" · "+title(active.state)));
    if (u.report.acknowledged.includes(p.id)) body.append(hint("Acknowledged. The alarm remains active."));
    else if (u.doc.lane==="simulated") body.append(
      button("Acknowledge alarm",()=>u.act({kind:"acknowledge",point:p.id}),"outline"));
    if (active.options.length) {
      body.append(el("h3","Inspection options"),
        hint("Ranked by remaining charge above reserve after one assumed trip. Percentage points do not estimate flight time."),
        table("Trip comparison",["Robot","Charge","Trip cost","Reserve","Margin","Eligibility"],active.options.map(r=>
          [u.asset(r.robot).name,format(r.before_milli,"%"),format(r.cost_milli,"%"),format(r.reserve_milli,"%"),
            format(r.margin_milli,"%"),r.reasons.map(title).join(", ") || "Eligible in model"])));
      if (active.reason==="review-open") {
        const job=u.report.jobs.find(v=>v.point===p.id && ["review","held"].includes(v.state));
        body.append(hint(job.state==="held" ? "Unresolved mission. Do not retry." : "Review the last frame first."),
          button("Open mission",()=>u.choose(job.robot,job.id),"primary"));
      } else {
        if (active.recommended) body.append(el("b","Suggested for simulation · "+u.asset(active.recommended).name));
        body.append(simulation(u,active));
      }
    } else body.append(hint("No inspection profile. Refer the finding to an authorized person."));
  }
  panel(side,body);
}

function show(page,focus=false) {
  const old=$("board").querySelector(".roster");
  const scroll=page===u.page && old ? old.scrollTop : 0;
  u.page=page;
  for (const tab of $("tabs").children) {
    if (tab.dataset.view===page) tab.setAttribute("aria-current","page");
    else tab.removeAttribute("aria-current");
  }
  panels[page](u);
  const roster=$("board").querySelector(".roster");
  if (roster) roster.scrollTop=scroll;
  const lead=$("board").querySelector(".detail");
  lead.tabIndex=-1;
  if (focus) {
    lead.focus({preventScroll:true});
    if (lead.getBoundingClientRect().top<0 || innerWidth<=960) lead.scrollIntoView({block:"start"});
  }
  $("extra").append(details("Site record and limitations",hint(u.doc.reference),
    hint("Evaluation time "+new Date(u.doc.now).toISOString()+" · "+u.doc.assets.length+" assets · "+
      u.doc.points.length+" signals. Quality is evaluated at that time."),
    hint("Replays are unverified. There is no live telemetry, device write path or engineering signoff."),
    hint("Each export stays with you. This workspace retains audit receipts. Export before leaving."),
    ...(u.doc.study_sha256?[el("code","Study "+u.doc.study_sha256,"digest")]:[]),
    ...(u.doc.source_sha256?[el("code","Import "+u.doc.source_sha256,"digest")]:[])));
}

function start() {
  run(async()=>{
    clear();
    session=await workspace("/v1/session",{});
    if (!session.energy || session.role!=="analyst") {
      await workspace("/v1/logout",{});
      clear();
      throw new Error("analyst-required");
    }
    $("login").hidden=true;
    $("leave").hidden=false;
    u.catalog=await u.api("catalog");
    load(await u.api("example"));
  });
}
for (const tab of $("tabs").children) tab.onclick=()=>{message();show(tab.dataset.view);};
$("import").onclick=()=>u.open();
$("export").onclick=()=>{
  saveFile("mog-hardware-record.json",JSON.stringify(u.view.record));
  dirty=false;
};
$("close").onclick=()=>$("dialog").close();
$("dialog").oncancel=e=>{if (busy) e.preventDefault();};
$("dialog").onclose=()=>$("dialog-form").replaceChildren();
$("login").onclick=start;
$("leave").onclick=()=>run(async()=>{
  if (!discard()) return;
  try { await workspace("/v1/logout",{}); } finally { clear(); }
  message("Session ended in this browser.");
});
window.addEventListener("beforeunload",e=>{if (dirty) {e.preventDefault();e.returnValue=true;}});
window.addEventListener("pagehide",clear);
window.addEventListener("pageshow",e=>{if(e.persisted) start();});
matchMedia("(max-width: 740px)").addEventListener("change",()=>resizePlot(u));
start();
