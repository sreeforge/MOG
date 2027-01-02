import {icon} from "./twin-icons.js";
import {$,el,text,p,button,item,input,field,line,group,fileEntry,save,read,link,cta,fillSelect,note,facts} from "./twin-ui.js";
import {siteMap} from "./twin-map.js";
import {panel} from "./twin-panels.js";
import {surveyDialog} from "./twin-survey.js";
import {settings} from "./twin-settings.js";

const endpoint="/v1/energy/twin/";
const sections=["Site","Assets","Missions","Power","Platform","Settings"];
const errors=new Map([
  ["record-mismatch","The record could not be reproduced. Check its version, original inputs and history."],
  ["stale-record","This record has changed. Export the current version before continuing."],
  ["baseline-fields","Check the baseline digest."],
  ["baseline-required","Supply a separately reviewed release digest to compare a file index."],
  ["baseline-file","Choose the file index from an offline self-check."],
  ["baseline-entry","Invalid release entry. Recreate the index offline."],
  ["baseline-binding","The index does not match the reviewed digest. Check both sources independently."],
  ["invalid-digest","Enter a 64-character lowercase SHA-256 digest."],
  ["reader-version","The file and reader versions differ. Compare the file with the selected template."],
  ["file-limit","Choose a nonempty file within the size limit."],
  ["reader-file","Choose a valid local UTF-8 file."],
  ["reader-encoding","The file is not UTF-8. Check the export format."],
  ["file-authorization-required","Confirm permission to review the local file."],
  ["reader-fields","Use the reader template. Remove extra fields and check all required values."],
  ["file-already-mapped","This file is already in the inventory. Check its source before adding another."],
  ["mapping-changed","Review the file again in this analyst session."],
  ["separate-inventory-required","Keep this source separate. Open the mapped asset to review it."],
  ["existing-state-changed","This reading would affect the base case. Open it in a separate inventory."],
  ["asset-mismatch","Review the ID, name and family before adding a point to this asset."],
  ["identity-mismatch","The manufacturer or product differs from the asset record."],
  ["product-version","This product listing has changed. Reload the directory and choose it again."],
  ["product-family","The listing and equipment family differ. Select the product again."],
  ["site-size","This inventory is full. Keep the new source in a separate inventory."],
  ["survey-size","The survey exceeds 96,000 file bytes or 144,000 bytes with this record. Choose Export positions only on the source site and import that file."],
  ["map-scope","The map refers to a different inventory. Check the site digest."],
  ["local-range","Use a local survey within 2 km of the origin and 300 m vertically."],
  ["no-positions","Place an asset before exporting the map."],
  ["origin-required","Set an explicit origin before exporting geographic positions."],
  ["geographic-range","Check longitude, latitude and ellipsoidal height."],
  ["antimeridian","Split this survey before crossing the antimeridian."],
  ["session-expired","Session expired. Open a new session."],
  ["session-required","Open a session to continue."],
  ["analyst-required","A direct analyst session is required for the digital twin."],
  ["request-failed","Workspace unavailable. Check the host and audit receipt before another attempt."],
  ["unconfirmed","Check the review confirmation to continue."],
  ["body-size","The file and record exceed the request limit. Use a smaller file."],
  ["rate-limited","Workspace request budget reached. Export your current record. No automatic retry."],
]);
const map=siteMap(id=>selectAsset(id));
let session, busy=false, dirty=false, generation=0, settingsView, notification;
const ui={
  asset:id=>ui.assets.get(id), state:id=>ui.inventory.get(id),
  signal:id=>ui.report.signals.find(s=>s.id===id),
  point:id=>ui.doc.points.find(p=>p.id===id),
  api:(name,body,headers)=>request(endpoint+name,body,headers),
  show, select:selectAsset, load, run, act, notify, dialog, close:()=> $("dialog").close(),
  company:manufacturer=>show("Settings",true,{manufacturer}),
  provider:listing=>show("Settings",true,{listing,overview:true}),
  discard, exportRecord, openSites:()=>openSites(), openCapture:openSites, locate, map, details:"overview",
};

function notify(message="",error=false) {
  clearTimeout(notification);
  const n=$("notice"), d=$("dialog-error");
  d.hidden=true;
  n.hidden=true;
  if (!message) return;
  if (error && $("dialog").open) {
    d.textContent=message; d.hidden=false; d.focus();
    return;
  }
  const close=button(null,()=>notify(),"","close");
  close.setAttribute("aria-label","Dismiss message");
  n.replaceChildren(text(message),close);
  n.classList.toggle("success",!error);
  n.hidden=false;
  if (error) n.focus();
  else notification=setTimeout(()=>notify(),4500);
}
function dialog(heading,...content) {
  notify();
  $("dialog-heading").textContent=heading;
  $("dialog-body").replaceChildren(group(...content));
  $("dialog").showModal();
  $("dialog").scrollTop=0;
}
function discard() {
  return !dirty || window.confirm("Leave the unsaved exercise? Export it first to keep your work. Audit receipts remain in the workspace.");
}
function positionScope() {
  const main=$("workspace");
  $("scope").parentElement.classList.toggle("condensed",!main.hidden && ui.section!=="Settings" && main.scrollTop>2);
}
$("workspace").addEventListener("scroll",positionScope,{passive:true});
function clear() {
  generation++;
  session=null;dirty=false;
  map.clear();
  settingsView?.destroy();settingsView=null;
  if ($("dialog").open) $("dialog").close();
  for (const key of ["workspace","logout"]) $(key).hidden=true;
  positionScope();
  for (const key of ["site-name","site-detail","inspector","dialog-body","dialog-error","scope",
                      "settings","tags","leaders"]) $(key).replaceChildren();
  for (const key of ["record","report","digest","doc","facility","assets","inventory","directory",
                      "selected","reading","job","profile","platform","comparison","receipt","query","minute"]) ui[key]=null;
  $("site-name").removeAttribute("title");
  $("site-name").removeAttribute("aria-label");
  document.title="MOG · Digital twin";
  $("signed-out").hidden=false;$("login").hidden=false;
  $("reason").textContent="Open a direct analyst session to continue.";
  notify();
}
async function request(path,payload,headers={}) {
  const token=generation;
  const options={cache:"no-store",mode:"same-origin",credentials:"same-origin",redirect:"error",headers};
  if (payload!==undefined) {
    options.method="POST";headers["Content-Type"]="application/json";
    if (session) headers["X-CSRF-Token"]=session.csrf;
    options.body=typeof payload==="string"?payload:JSON.stringify(payload);
  }
  const response=await fetch(path,options);
  const data=await response.json();
  if (token!==generation) throw Error("session-expired");
  if (!response.ok) {
    if (response.status===401 || response.status===403) clear();
    throw Error(data.error || "request-failed");
  }
  return data;
}
async function run(task) {
  if (busy) return;
  notify();busy=true;document.body.classList.add("busy");
  const areas=[$("workspace"),$("login"),$("logout"),$("dialog-body")];
  for (const a of areas) a.setAttribute("aria-busy","true");
  try { await task(); }
  catch(error) {
    const reason=/^[a-z][a-z0-9_-]{1,48}$/.test(error.message)?error.message:"request-failed";
    notify(errors.get(reason) || "Review the input · "+reason.replaceAll("-"," ")+". No change was applied.",true);
  } finally {
    for (const a of areas) a.removeAttribute("aria-busy");
    document.body.classList.remove("busy");busy=false;
  }
}
document.addEventListener("click",e=>{
  if (busy && e.isTrusted && e.target.closest("button,a")) {
    e.preventDefault();e.stopImmediatePropagation();
  }
},true);

function load(data,modified=false,preserve=false) {
  const {record,report}=data;
  if (report.operational_authority!==false || report.head!==record.head ||
      record.revision!=="mog.facility-record/v1") throw Error("record-mismatch");
  const f=record.facility;
  const doc=f.site.revision==="mog.hardware-record/v1"?f.site.site:f.site;
  const assets=new Map(doc.assets.map(a=>[a.id,a]));
  const inventory=new Map(report.inventory.map(s=>[s.id,s]));
  const selected=preserve && assets.has(ui.selected)?ui.selected:
    (report.inventory.find(s=>s.alarm_points.length)?.id || doc.assets[0].id);
  Object.assign(ui,{record,report,doc,facility:f,assets,inventory,selected,digest:data.report_sha256,
    receipt:data.receipt || (preserve && ui.receipt?.site_sha256===report.site_sha256?ui.receipt:null),
    comparison:null,minute:null});
  settingsView?.destroy();settingsView=null;
  $("settings").replaceChildren();
  if (!preserve) Object.assign(ui,{job:null,profile:null,reading:null,details:"overview",query:""});
  dirty=modified;
  $("site-name").replaceChildren(text(doc.name),icon("down"));
  const label=doc.lane==="simulated"?"Synthetic site":doc.lane==="modeled"?"Modeled":"Unverified export";
  const kind=f.facility==="Fictional profile"?"Separate inventory":f.facility;
  $("site-detail").textContent=kind+"  ·  "+label;
  $("site-name").title=doc.name+" · Open sites, files and exports";
  $("workspace").hidden=false;$("signed-out").hidden=true;$("logout").hidden=false;
  map.load(ui,preserve);
  if (!preserve) {
    $("workspace").scrollTop=0;
    show("Site",false);
  }
}
function show(section,focus=true,route=null) {
  const leaving=ui.section==="Settings";
  ui.section=section;
  notify();
  const gear=section==="Settings";
  document.querySelector(".skip").textContent=gear?"Skip to settings":"Skip map";
  $("scope").replaceChildren(icon("cube"),gear?"Local files only":ui.doc.lane==="simulated"?"Simulation only":"Read only");
  if (section!=="Power") map.interval(null);
  $("settings").hidden=!gear;$("viewport").hidden=gear;$("inspector").hidden=gear;
  $("workspace").classList.toggle("configuring",gear);
  positionScope();
  [...$("rail").children].forEach((b,i)=>fillSelect(b,sections[i]===section));
  if (gear) {
    if (!settingsView) settingsView=settings(ui);
    settingsView.resume(route);
    return;
  }
  if (leaving) {
    if (location.hash) history.replaceState(null,"",location.pathname);
    document.title="MOG · Digital twin";
  }
  settingsView?.pause();
  panel(ui);
  $("inspector").scrollTop=0;
  const mission=section==="Missions" && (ui.report.jobs.find(j=>j.id===ui.job) ||
    ui.report.proposals.find(p=>p.profile===ui.profile));
  map.select(ui.selected,mission || null);
  if (focus) $("inspector").focus({preventScroll:true});
}
function selectAsset(id,reading=null) {
  if (!ui.assets?.has(id)) return;
  Object.assign(ui,{selected:id,reading,details:"overview",job:null,profile:null});
  show("Site");
}
function act(action) {
  run(async()=>{
    const key="E"+crypto.randomUUID().replaceAll("-","").slice(0,26);
    const previous=ui.record;
    const result=await ui.api("actions",{record:previous,action},
      {"Idempotency-Key":key,"X-MOG-Head":previous.head});
    const last=result.report.audit.at(-1);
    if (last?.key!==key) throw Error("record-mismatch");
    load(result,true,true);
    ui.close();
    const inspection=action.kind==="index-image" || action.kind==="assess-image";
    ui.job=inspection?null:action.job || (last.accepted?key:null);
    if (inspection && last.accepted && action.kind==="index-image") selectAsset(action.asset);
    else show(inspection?"Site":"Missions");
    if (!last.accepted) notify("Request refused · "+last.outcome.replaceAll("-"," "),true);
    if (inspection && last.accepted) notify("Inspection note recorded. Export the record and retain the original separately.");
    // A hold has a persistent status and review action in the inspector.
  });
}
function exportRecord() {
  save("mog-facility.json",ui.record);dirty=false;
}
function openSites(capture) {
  const list=el("div");
  for (const [key,[name,facility]] of Object.entries(ui.directory.sites)) {
    list.append(item(name,facility,()=>run(async()=>{
      if (!discard()) return;
      const next=await ui.api("examples/"+key);
      ui.close();load(next);
    }),"site",ui.doc.id===key?"active":""));
  }
  const [choose,source]=fileEntry("Choose a site");
  dialog("Sites and files",list,p("Open a MOG facility or hardware site or record. Imported histories are unverified. Up to 144 KB."),
    choose,button("Open local file",()=>run(async()=>{
      const content=await read(source,ui.directory.max_bytes);
      if (!discard()) return;
      const next=await ui.api("replay",content);
      ui.close();load(next,true);
      if (capture && ui.doc.lane==="observed-export") show("Settings",true,{listing:capture});
    }),"secondary","upload"),
    cta("Export record",exportRecord),
    button("Export analysis",()=>save("mog-analysis.json",{record:ui.record,report:ui.report,
      report_sha256:ui.digest,receipt:ui.receipt}),"secondary","save"),
    button("Export for Hardware",()=>run(async()=>save("mog-hardware.json",await ui.api("hardware",ui.record))),
      "secondary","save"),link("Transfer study","/"),link("Energy planning","/energy"),link("Hardware","/hardware"));
}
function locate() {surveyDialog(ui);}

async function start() {
  run(async()=>{
    clear();
    session=await request("/v1/session",{});
    if (!session.energy || session.role!=="analyst") {
      try {await request("/v1/logout",{});} finally {clear();}
      throw Error("analyst-required");
    }
    ui.directory=await ui.api("directory");
    const fragment=location.hash;
    load(await ui.api("examples/ridge"));
    if (isDirectory(fragment)) show("Settings",true,{fragment});
  });
}
const isDirectory=fragment=>/^#(?:companies|connectors)(?:\/|$)/.test(fragment);
document.querySelector(".skip").addEventListener("click",e=>{
  if (ui.section!=="Settings" || !settingsView) return;
  e.preventDefault();
  $("settings").querySelector($("settings").classList.contains("selected")?".binding h2":"input[type=search]").focus();
});
window.addEventListener("hashchange",()=>{
  if (!ui.report) return;
  if (busy || $("dialog").open) {
    const current=ui.section==="Settings" && settingsView?.path();
    history.replaceState(null,"",current || location.pathname);
  } else if (isDirectory(location.hash)) show("Settings",true,{fragment:location.hash});
  else if (ui.section==="Settings") show("Site");
});
for (const s of sections) $("rail").append(button(s,()=>show(s),"",s.toLowerCase()));
$("site-name").onclick=()=>openSites();
$("coordinates").onclick=locate;
$("unplaced").onclick=locate;
$("close-dialog").append(icon("close"));
$("close-dialog").onclick=ui.close;
$("dialog").oncancel=e=>{if(busy)e.preventDefault();};
$("dialog").onclose=()=>{if (!$("dialog").open) $("dialog-body").replaceChildren();};
$("logout").append(icon("arrow"));
$("logout").onclick=()=>run(async()=>{
  if (!discard()) return;
  try {await request("/v1/logout",{});} finally {clear();}
  $("reason").textContent="Session ended in this browser.";
});
$("login").onclick=start;
matchMedia("(max-width:820px)").addEventListener("change",()=>{
  if (ui.report && ui.section==="Site" && !$("dialog").open) panel(ui);
});
window.addEventListener("pagehide",clear);
window.addEventListener("pageshow",e=>{if(e.persisted)start();});
window.addEventListener("beforeunload",e=>{if(dirty){e.preventDefault();e.returnValue=true;}});
start();
