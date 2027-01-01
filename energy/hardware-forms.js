// Drafts are browser-local. Only the host can produce the next replay record.
import { $, button, clone, details, el, fields, hint, saveFile, table } from "./energy-ui.js";
import { stack, time, title } from "./hardware-view.js";

const control = (type,value="",required=true) => {
  const node=el("input");
  node.type=type;
  node.required=required;
  node.value=value;
  return node;
};
function select(items, selected) {
  const node=el("select");
  for (const option of items) {
    const [value,label]=Array.isArray(option)?option:[option,title(option)];
    node.add(new Option(label,value));
  }
  if (selected!==undefined) node.value=selected;
  return node;
}
function decimal(value, min, max, step="0.001") {
  const node=control("number",String(value));
  node.min=min;
  node.max=max;
  node.step=step;
  return node;
}
function text(value="", size=64, required=true) {
  const node=control("text",value,required);
  node.maxLength=size;
  return node;
}
function field(name,node) {
  node.setAttribute("aria-label",name);
  return el("label",[name,node]);
}
const agree = label => el("label",[control("checkbox"),label]);
const scaled = node => Math.round(Number(node.value)*1000);
const ids = assets => assets.map(a=>[a.id,a.name+" · "+a.id]);
const family = u => select(Object.entries(u.catalog.families).map(([k,v])=>
  [k,title(k)+" · "+title(v.domain)]).sort((a,b)=>a[1].localeCompare(b[1])),"unclassified");
const idInput = () => {
  const node=text("",32);
  node.pattern="[A-Za-z][A-Za-z0-9_\\-]{0,31}";
  node.title="Start with a letter. Use letters, numbers, hyphens and underscores.";
  return node;
};
const today = () => new Date().toISOString().slice(0,16);
const epoch = node => Date.parse(node.value+"Z");

function dialog(u, heading, label, nodes, submit) {
  const form=$("dialog-form");
  $("dialog-title").textContent=heading;
  $("dialog-message").textContent="";
  const go=el("button",label,"primary");
  go.type="submit";
  form.replaceChildren(...nodes,go);
  form.onsubmit=e=>{
    e.preventDefault();
    u.run(async()=>{
      await submit();
      if ($("dialog").open) $("dialog").close();
    });
  };
  $("dialog").showModal();
}

function lifecycle(u, asset) {
  const state=u.status(asset.id);
  const stage=select(u.catalog.stages[state.stage]);
  const evidence=text("",64);
  evidence.pattern="[a-f0-9]{64}";
  const source=field("SHA-256 of supporting evidence",evidence);
  const plan=state.stage==="maintenance" && state.role!=="passive";
  const type=select([["lifecycle","Model a stage change"],...(plan?[["patch-plan","Record a patch plan"]]:[])]);
  const next=field("Next stage",stage);
  const version=text("",48), checksum=text("",64);
  checksum.pattern="[a-f0-9]{64}";
  const proposed=stack(field("Proposed firmware label",version),field("Package SHA-256",checksum));
  type.onchange=()=>{
    const patch=type.value==="patch-plan";
    next.hidden=patch;
    proposed.hidden=!patch;
    version.disabled=checksum.disabled=!patch;
  };
  type.onchange();
  dialog(u,"Lifecycle rehearsal","Record decision",[
    hint(asset.name+" · "+title(state.stage)),field("Decision",type),next,proposed,source,
    hint("No firmware files are read or installed. Evidence digests are declarations."),
    agree("Confirm this simulated change as the reviewing analyst.")
  ],()=>u.act({kind:type.value,asset:asset.id,confirmed:true,evidence:evidence.value,
    ...(type.value==="patch-plan"?{firmware:version.value,package:checksum.value}:{stage:stage.value})}));
}

function review(u, job) {
  const model=u.doc.response?.point===job.point ? u.doc.response : null;
  const decision=select([["refer","Refer for independent inspection"],["model-cooling","Model a temperature change"],
    ...(model?[["automatic","Simulate automatic cooling recovery"]]:[])]);
  const fault=select(u.catalog.response_faults);
  const policy=stack(field("Response fault",fault));
  if (model) policy.append(hint(model.source+" · "+model.seconds+" s steps · "+model.budget_wh+" Wh available"),
    hint("Thermal capacity "+model.capacity_j_per_k+" J/K · Heat gain "+model.gain_w+" W · Removal "+
    model.removal_w+" W · Auxiliary load "+model.auxiliary_w+" W"),
    hint("Horizon "+model.steps+" steps · Ceiling "+model.ceiling_milli/1000+" °C · Two readings at or below reset required."));
  const drop=decimal("",0.001,100);
  const input=field("Assumed reduction in °C",drop);
  const confirm=agree("Confirm my review and this one simulation decision.");
  decision.onchange=()=>{
    input.hidden=drop.disabled=decision.value!=="model-cooling";
    policy.hidden=fault.disabled=decision.value!=="automatic";
    confirm.querySelector("input").checked=false;
  };
  fault.onchange=decision.onchange;
  decision.onchange();
  dialog(u,"Review finding","Record review",[
    hint("Synthetic frame "+job.photo.sha256.slice(0,16)+" · "+u.asset(job.robot).name),
    field("Review outcome",decision),input,policy,
    hint("An assumed cooling response cannot change a reading or clear the alarm."),confirm
  ],()=>{
    const common={job:job.id,photo:job.photo.sha256,confirmed:true};
    return u.act(decision.value==="automatic" ? {...common,kind:"response",fault:fault.value} :
      {...common,kind:"review",decision:decision.value,drop_milli:drop.disabled?0:scaled(drop)});
  });
}

function thresholds(u,p) {
  if (u.view.record.steps.length) return u.message("Begin a new site version before changing a reviewed baseline.");
  const high=decimal(p.alarm ? p.alarm.high_milli/1000 : "",-1e9,1e9);
  const reset=decimal(p.alarm ? p.alarm.reset_milli/1000 : "",-1e9,1e9);
  dialog(u,"Edit simulation thresholds","Check new baseline",[hint(p.name+" · "+p.unit),
    fields(field("Raise at or above",high),field("Reset at or below",reset)),
    hint("A changed threshold replays all samples and produces a new site receipt.")],async()=>{
    const site=clone(u.doc);
    site.points.find(v=>v.id===p.id).alarm={high_milli:scaled(high),reset_milli:scaled(reset)};
    await u.draft(site,p.asset);
    u.openSignal(p.id);
  });
}

// Work on a copy of an unreviewed simulation. Replay remains the only source of derived state.
function advance(u,p) {
  if (u.doc.lane!=="simulated" || u.view.record.steps.length) return;
  const s=u.signal(p.id);
  const analog=p.codec==="loop/v1";
  const options=[["wait","Advance time only"]];
  if (s.online) {
    if (analog || p.codec==="contact/v1") options.push(["sample","Add sample"]);
    options.push(["down","Disconnect this signal"]);
  } else options.push(["up","Reconnect this signal"]);
  const mode=select(options,options[1][0]), step=decimal(1,1,604800,1);
  const value=analog ? decimal("",-100000,100000,1) : select([["","Choose contact state"],"open","closed"]);
  const quality=select(["good","uncertain","bad"]);
  const input=fields(field(analog?"Microamps":"Contact state",value),field("Sample quality",quality));
  const impact=hint("");
  function preview() {
    const next=u.doc.now+Number(step.value)*1000;
    impact.textContent=step.checkValidity() && next<=4102444799999 ?
      "New site time · "+time(next) : "Choose a whole number of seconds within the study calendar.";
  }
  step.oninput=preview;
  mode.onchange=()=>{
    input.hidden=value.disabled=quality.disabled=mode.value!=="sample";
    value.required=!input.hidden;
  };
  preview();
  mode.onchange();
  dialog(u,"Simulate a signal","Replay change",[
    hint(p.name+" · "+title(s.state)+" · "+time(u.doc.now)),
    field("Simulated event",mode),input,field("Advance by seconds",step),impact,
    hint("The whole site clock advances. Other signals and reviews can expire. Each new event has "+
      "the same source and receipt time. Reconnection requires another good sample."),
    hint("This changes the synthetic site and its receipt. Export first to keep the earlier version.")
  ],async()=>{
    const site=clone(u.doc);
    site.now+=Number(step.value)*1000;
    if (mode.value!=="wait") {
      const event={point:p.id,at:site.now,received:site.now,seq:s.last_seq+1,op:mode.value};
      if (event.op==="sample") {
        event.raw=analog?Number(value.value):value.value==="closed";
        event.quality=quality.value;
      }
      site.samples.push(event);
    }
    await u.draft(site,p.asset);
    u.openSignal(p.id);
  });
}

function add(u) {
  if (u.view.record.steps.length) return u.message("Export this record before starting a new version from the original site.");
  const key=idInput(), label=text(), kind=family(u), zone=select(u.catalog.zones,"station");
  const parents=u.doc.assets.filter(a=>a.kind!=="nuclear-grid-boundary");
  const parent=select([["","Top-level asset"],...ids(parents)]);
  const ref=text("Analyst inventory",96);
  const mode=select([["none","Inventory only"],["declared","Declare a port"],["loop","Simulated current loop"],
    ["contact","Simulated contact"]]);
  const link=select(u.catalog.links,"unknown"), profile=text("",48), edition=text("",48);
  const port=stack(field("Physical link",link),fields(field("Protocol",profile),field("Version",edition)));
  const unit=select(u.catalog.units.filter(k=>k!=="state").map(k=>[k,k]),"C");
  const low=decimal(0,-1e9,1e9), high=decimal(100,-1e9,1e9), raw=decimal(12000,0,30000,1);
  const loop=stack(fields(field("Low",low),field("High",high)),
    fields(field("Unit",unit),field("Microamps",raw)));
  const contact=select([["open","Open"],["closed","Closed"]]);
  const polarity=select([["closed","Closed means active"],["open","Open means active"]]);
  const binary=fields(field("Contact state",contact),field("Polarity",polarity));
  const lifetime=decimal(60,1,604800,1), uncertainty=decimal(0,0,86400000,1);
  uncertainty.required=false;
  const timing=stack(fields(field("Lifetime in seconds",lifetime),field("Clock error bound in ms",uncertainty)),
    hint("Source and receipt share the simulation clock. Zero assumes exact model time. "+
      "Leave the bound blank to rehearse an unverified clock."));
  const onParent=select([["self","This asset"],["parent","Parent asset"]]);
  const observes=field("Observation target",onParent);
  function config() {
    const passive=["passive","component"].includes(u.catalog.families[kind.value].role);
    if (passive) mode.value="none";
    mode.disabled=passive;
    port.hidden=profile.disabled=edition.disabled=mode.value!=="declared";
    loop.hidden=low.disabled=high.disabled=raw.disabled=mode.value!=="loop";
    binary.hidden=mode.value!=="contact";
    timing.hidden=lifetime.disabled=uncertainty.disabled=loop.hidden && binary.hidden;
    observes.hidden=!parent.value || timing.hidden;
    if (observes.hidden) onParent.value="self";
  }
  kind.onchange=mode.onchange=parent.onchange=config;
  config();
  dialog(u,"Add asset","Check and add",[
    fields(field("Asset ID",key),field("Display name",label)),
    fields(field("Family",kind),field("Zone",zone)),
    fields(field("Part of",parent),field("Source label",ref)),
    field("Interface",mode),port,loop,binary,timing,observes,
    hint("New assets are planned and uncommissioned. Use a separate instrument for a passive asset. "+
      "Software components have no device ports.")
  ],async()=>{
    const site=clone(u.doc);
    const asset={id:key.value,name:label.value,kind:kind.value,zone:zone.value,owner:site.owner,
      parent:parent.value||null,source:ref.value,stage:"planned"};
    const bind={id:"signal",clock:"unknown",security:"unknown"};
    if (mode.value==="declared") asset.ports=[{...bind,link:link.value,protocol:profile.value,version:edition.value}];
    if (["loop","contact"].includes(mode.value)) {
      const analog=mode.value==="loop";
      const codec=mode.value+"/v1", spec=u.catalog.codecs[codec];
      asset.ports=[{...bind,clock:"model",link:analog?"analog":"contact",security:"isolated",
        protocol:spec.protocol,version:spec.version}];
      if (uncertainty.value!=="") asset.ports[0].uncertainty_ms=Number(uncertainty.value);
      const target=onParent.value==="parent"?parent.value:asset.id;
      site.points.push({id:asset.id,name:asset.name,asset:target,via:asset.id,port:"signal",codec,
        map:analog?{low_milli:scaled(low),high_milli:scaled(high)}:{closed_means_active:polarity.value==="closed"},
        unit:analog?unit.value:"state",ttl_ms:Number(lifetime.value)*1000});
      site.samples.push({point:asset.id,at:site.now,received:site.now,seq:1,quality:"good",op:"sample",
        raw:analog?Number(raw.value):contact.value==="closed"});
    }
    site.assets.push(asset);
    await u.draft(site,asset.id);
  });
}

function sequenceFiles(policy) {
  const pick=control("file");
  pick.accept=".json"; pick.multiple=true;
  const list=el("div",[],"stack");
  const help=hint("Select 2–"+policy.max_windows+" historian CSV, PI or PubSub import envelopes of one format. "+
    "Review the order, oldest first. Use the same site, source label, point map and clock bound throughout.");
  const note=hint("");
  note.setAttribute("role","status");
  const body=stack(help,field("Export envelopes",pick),list,note);
  let files=[];
  function redraw() {
    list.replaceChildren();
    files.forEach((file,i)=>{
      const item=el("bdi",file.name);
      const line=stack(el("span",[(i+1)+". ",item]));
      if (i) line.append(button("Move file "+(i+1)+" earlier",()=>{
        [files[i-1],files[i]]=[files[i],files[i-1]];
        redraw();
        note.textContent="File moved to position "+i+". Check the order before opening.";
        list.querySelectorAll("button")[Math.max(0,i-2)].focus();
      },"outline"));
      list.append(line);
    });
  }
  pick.onchange=()=>{
    files=Array.from(pick.files);
    note.textContent="";
    if (files.length<2 || files.length>policy.max_windows) {
      files=[]; note.textContent="Select 2–"+policy.max_windows+" export files.";
    }
    redraw();
  };
  return {body,pick,async read(){
    if (!files.length) throw new Error("series-count");
    if (files.reduce((n,f)=>n+f.size,0)>96000) throw new Error("body-size");
    const raw=[];
    for (const file of files) {
      const s=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
      // One complete object per file. Send the original tokens for strict server validation.
      let doc;
      try { doc=JSON.parse(s); } catch { throw new Error("invalid-json"); }
      if (doc?.revision!=="mog.hardware-import/v1") throw new Error("series-window");
      raw.push(s);
    }
    return '{"revision":'+JSON.stringify(policy.revision)+',"windows":['+raw.join(",")+']}';
  }};
}

function open(u) {
  const mode=select([["record","Site or replay record (JSON)"],["import","Import envelope (JSON)"],
    ["series","Consecutive SCADA exports (JSON files)"],
    ["history-csv/v1","SCADA historian (MOG CSV)"],["cim16-pair/v1","CIM16 model pair (JSON)"],["tag-inventory/v1","Ignition tag projection (JSON)"],
    ["ua-pubsub/v1","OPC UA PubSub key frames (JSON)"],["cyclonedx-16/v1","CycloneDX 1.6 inventory (JSON)"],
    ["comtrade-1999/v1","COMTRADE 1999 excerpt (CFG and DAT)"],
    ["pi-snapshot/v1","PI snapshot bundle (JSON)"],["scl-2007b4/v1","SCL 2007B4 inventory (XML)"],
    ["energy","Saved energy study"],["new","Create a synthetic site"],["example","Reload North station"],
    ...u.catalog.lessons.map(t=>["lesson-"+t.id,"Example · "+t.title])]);
  const lesson=hint("");
  const file=control("file");
  file.accept=".json,.csv,.xml,.scl,.icd,.scd";
  const upload=field("Local file",file);
  const series=sequenceFiles(u.catalog.series);
  const uncertainty=decimal("",1,86400000,1);
  uncertainty.required=false;
  // A replacement file never inherits a bound entered for the previous one.
  file.onchange=()=>{ uncertainty.value=""; };
  const clock=stack(field("Clock error bound in ms (blank if unknown)",uncertainty),
    hint("Use a documented upper bound for the whole export. Without one, good readings remain unverified and cannot raise or clear alarms."));
  const cfg=control("file"), dat=control("file"), offset=text("",6);
  cfg.accept=".cfg"; dat.accept=".dat";
  offset.placeholder="±HH:MM";
  const error=decimal("",0,60000000,1);
  error.required=false;
  const pair=stack(hint("Choose one matching 1999 ASCII pair with redacted aliases. Only the file contents are sent."),
    field("Configuration (.cfg)",cfg),field("Samples (.dat)",dat),
    field("Recorder UTC offset",offset),field("Clock error bound in µs (blank if unknown)",error),
    hint("Use the recording offset, including any daylight saving adjustment. Confirm the source before comparing."));
  const evaluation=control("datetime-local",today()), site=text("Local site"), ref=text("",96);
  const source=stack(field("Site name",site),field("Source label",ref),field("Evaluate at UTC",evaluation));
  const name=text("First asset"), kind=family(u);
  const initial=fields(field("First asset",name),field("Family",kind));
  const caseId=select([]), end=decimal("",1,48,1);
  end.required=false;
  const earlier=button("Earlier studies",()=>u.run(()=>recent(cursor)),"outline");
  const saved=stack(field("Saved case · creation time UTC",caseId),earlier,
    field("End interval, blank for last",end),hint("MOG replays the saved case before showing up to eight intervals."));
  let cursor;
  async function recent(before) {
    const page=await u.workspace("/v1/energy/cases"+(before?"/before/"+before:""));
    caseId.replaceChildren(...page.cases.map(c=>new Option(
      new Date(c.created*1000).toISOString()+" · "+c.id.slice(0,10),c.id)));
    if (!page.cases.length) caseId.add(new Option("No saved studies",""));
    cursor=page.before;
    earlier.hidden=!cursor;
  }
  mode.onchange=()=>{
    const v=mode.value;
    $("dialog-message").textContent="";
    uncertainty.value="";
    clock.hidden=uncertainty.disabled=!u.catalog.series.formats.includes(v);
    series.body.hidden=series.pick.disabled=v!=="series";
    pair.hidden=cfg.disabled=dat.disabled=offset.disabled=error.disabled=v!=="comtrade-1999/v1";
    const selected=u.catalog.lessons.find(t=>v==="lesson-"+t.id);
    lesson.textContent=selected?"Invented data · "+selected.goal:"";
    upload.hidden=file.disabled=!!selected || !pair.hidden || ["new","energy","example","series"].includes(v);
    source.hidden=site.disabled=ref.disabled=evaluation.disabled= !v.endsWith("/v1") && v!=="new";
    initial.hidden=name.disabled=v!=="new";
    saved.hidden=end.disabled=v!=="energy";
    if (!saved.hidden) u.run(()=>recent());
  };
  mode.onchange();
  dialog(u,"Import site","Open site",[
    hint("Use synthetic, redacted data only. Never include site addresses, credentials or personal details."),
    field("Source",mode),lesson,upload,series.body,pair,source,clock,initial,saved,
    hint("Opening replaces the draft in this tab. Export any work you need first.")
  ],async()=>{
    if (!u.discard()) return;
    const type=mode.value;
    if (type.startsWith("lesson-")) return u.load(await u.api("examples/"+type.slice(7)));
    if (type==="example") return u.load(await u.api("example"));
    if (type==="series") return u.load(await u.api("import",await series.read()));
    if (type==="energy") {
      if (!caseId.value) throw new Error("choose-study");
      const current=await u.workspace("/v1/energy/cases/"+caseId.value);
      const data={id:caseId.value,head:current.brief.head,end:end.value?Number(end.value):null};
      return u.load(await u.api("study",data));
    }
    const base={id:"Local",owner:"station",name:site.value,reference:ref.value,now:epoch(evaluation)};
    if (u.catalog.series.formats.includes(type)) {
      base.clock_error_ms=uncertainty.value===""?null:Number(uncertainty.value);
    }
    if (type==="new") {
      const a={id:"Asset1",owner:base.owner,kind:kind.value,name:name.value,parent:null,zone:"station",
        source:base.reference,stage:"planned"};
      return u.draft({...base,revision:u.catalog.revision,lane:"simulated",assets:[a],links:[],points:[],samples:[]},a.id);
    }
    if (type==="comtrade-1999/v1") {
      const [a,b]=[cfg.files[0],dat.files[0]];
      if (!a || !b || !/^.+\.cfg$/i.test(a.name) || !/^.+\.dat$/i.test(b.name) ||
          a.name.slice(0,-4)!==b.name.slice(0,-4)) throw new Error("capture-files");
      if (a.size>4096 || b.size>48000) throw new Error("capture-length");
      async function ascii(f) {
        const bytes=new Uint8Array(await f.arrayBuffer());
        if (bytes.some(v=>v>127)) throw new Error("capture-text");
        return new TextDecoder().decode(bytes);
      }
      const data={cfg:await ascii(a),dat:await ascii(b),utc_offset:offset.value,
        clock_error_us:error.value===""?null:Number(error.value)};
      return u.load(await u.api("import",{...base,revision:"mog.hardware-import/v1",format:type,data}));
    }
    const data=file.files[0];
    if (!data || data.size>96000) throw new Error("body-size");
    const raw=new TextDecoder("utf-8",{fatal:true}).decode(await data.arrayBuffer());
    if (type==="record" || type==="import") {
      return u.load(await u.api(type==="record"?"replay":"import",raw));
    }
    const meta=JSON.stringify({...base,revision:"mog.hardware-import/v1",format:type});
    // Preserve JSON tokens so the server can reject duplicate keys before parsing values.
    const structured=["cim16-pair/v1","tag-inventory/v1","pi-snapshot/v1","ua-pubsub/v1",
      "cyclonedx-16/v1"].includes(type);
    const payload=meta.slice(0,-1)+',"data":'+(structured?raw:JSON.stringify(raw))+'}';
    u.load(await u.api("import",payload));
  });
}

function compare(u) {
  const file=control("file");
  file.accept=".json";
  dialog(u,"Compare configuration","Compare records",[
    hint("Select an earlier export from this site, owner and data lane. Your open record stays in place."),
    field("Baseline record",file)
  ],async()=>{
    const source=file.files[0];
    if (!source || source.size>96000) throw new Error("body-size");
    const raw=new TextDecoder("utf-8",{fatal:true}).decode(await source.arrayBuffer());
    const pair='{"baseline":'+raw+',"candidate":'+JSON.stringify(u.view.record)+'}';
    const result=await u.api("compare",pair);
    const s=result.summary;
    const timing=s.trigger_comparison;
    const box=stack(el("h3","Configuration comparison"),
      hint(s.changes.length+" assets changed · "+s.added_links.length+" links added · "+
        s.removed_links.length+" links removed · Inspection settings "+(s.inspection_changed?"changed":"unchanged")+
        " · Response settings "+(s.response_changed?"changed":"unchanged")),
      ...(s.bill_versions?[hint("Bill versions "+s.bill_versions.join(" → ")+
        ". Verify that component references kept the same meaning.")]:[]),
      ...(timing?[el("b","Recorded trigger comparison"),
        hint(timing.baseline+" → "+timing.candidate+" · Difference "+timing.delta_us+" µs · "+
          (timing.combined_error_us==null?"Unknown clock bound":"Combined ±"+timing.combined_error_us+" µs")),
        hint(["unknown","overlap"].includes(timing.candidate_trigger)?
          "Trigger order unresolved. Check both recorder clocks.":
          "The open recording triggered "+timing.candidate_trigger+" under the declared clock bounds. "+
          "Order alone does not establish cause.")]:[]),
      hint(s.chronological?"Scope matched. Telemetry values are excluded.":"The baseline is later than the open record."),
      table("Asset changes",["Asset","Fields changed","Current holds","Declared dependents"],s.changes.map(v=>
        [v.id,v.changed.map(title).join(", "),v.holds.map(title).join(", ")||"—",
          v.dependent_assets.join(", ")||"—"])),
      button("Download comparison",()=>saveFile("hardware-comparison.json",JSON.stringify(result)),"outline"));
    $("comparison").replaceChildren(box);
    box.scrollIntoView({block:"center"});
  });
}

export function tools(u) {
  return {add:()=>add(u),open:()=>open(u),compare:()=>compare(u),lifecycle:a=>lifecycle(u,a),review:j=>review(u,j),
    thresholds:p=>thresholds(u,p),advance:p=>advance(u,p)};
}

export function simulation(u,p) {
  const options=p.options;
  const chosen=select(options.map(r=>[r.robot,u.asset(r.robot).name]),p.recommended||options[0].robot);
  const fault=select(u.catalog.faults);
  const intent=el("p");
  const confirm=control("checkbox");
  const check=el("label",[confirm,"Confirm this one simulated inspection as the reviewing analyst."]);
  const send=button("Run simulation",()=>u.act({kind:"inspect",point:p.point,proposal:p.sha256,
    robot:chosen.value,fault:fault.value,confirmed:confirm.checked}),"primary");
  function explain() {
    const v=options.find(r=>r.robot===chosen.value);
    const blocked=v.reasons.length>0;
    intent.textContent=blocked?"Held · "+v.reasons.map(title).join(", "):
      (v.air?"Automatic takeoff":"Walk out")+" → Photograph → Return to dock → Human review";
    send.disabled=blocked || !confirm.checked;
    confirm.disabled=blocked;
    if (blocked) confirm.checked=false;
  }
  chosen.onchange=fault.onchange=()=>{confirm.checked=false;explain();};
  confirm.onchange=explain;
  explain();
  return stack(fields(field("Inspection robot",chosen),field("Simulated fault",fault)),
    intent,check,send,details("Proposal receipt",el("code",p.sha256,"digest"),
      hint("Source sample "+(p.latest?.sample_sha256 || "missing"))));
}
