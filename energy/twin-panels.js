import {icon,svg} from "./twin-icons.js";
import {evidence,cueEditor,cueLabel,markedFrame} from "./twin-evidence.js";
import {$,el,text,p,button,item,input,field,line,group,save,link,cta,fillSelect,note,facts,
  checkbox,heading,assetIcon,unit,title,date,time,value,format,select,disclosure,fileEntry,read} from "./twin-ui.js";

function pair(name,detail) {
  return el("div","heading-pair",el("h2","",name),p(detail));
}
function tag(s) {return text(s,"tag");}
function alert(s) {return el("span","alert",icon("alarm"),s);}
function sub(name,fn,glyph) {return button(name,fn,"secondary",glyph);}
function returnTo(name,fn) {return button(name,fn,"link","back");}
function hash(s) {return el("code","",s);}
function jump(u,id) {return button(u.asset(id).name,()=>u.select(id),"link");}
function linkRow(u,id,detail) {
  const a=u.asset(id);
  return item(a.name,id+" · "+detail,()=>u.select(id),assetIcon(a.kind));
}
function alarmRule(point) {
  const high=value(point.alarm.high_milli,point.unit),reset=value(point.alarm.reset_milli,point.unit);
  return "A fresh reading at or above "+high+" raises the alarm. A fresh reading at or below "+reset+" clears it.";
}

function chart(data,point,warning) {
  const uom=point.unit, threshold=point.alarm?.high_milli;
  const rows=data.slice(-16);
  const short=matchMedia("(max-width:820px)").matches;
  const W=356,H=short?138:202,x0=53,x1=340,y0=short?9:15,y1=short?113:164;
  const ticks=rows.filter(r=>r.milli!=null).map(r=>r.milli);
  if (ticks.length<2) return p("A trend needs two readings.","muted small");
  const delta=rows.at(-1).at-rows[0].at;
  if (!delta) return p("These samples share a timestamp. Check their sequence in Evidence and time.","muted small");
  // Keep axis arithmetic in the same integer milli-units as the readings.
  if (threshold!=null) ticks.push(threshold);
  const span=Math.max(...ticks)-Math.min(...ticks);
  const exponent=10**Math.floor(Math.log10(Math.max(1,span/4)));
  const step=span===0?[1000,100,10,1].find(n=>ticks[0]%n===0):
    ([1,2,4,5,10].find(m=>m*exponent>=span/4) || 10)*exponent;
  const low=(Math.floor(Math.min(...ticks)/step)-(span===0?2:0))*step;
  const high=low+5*step;
  const precise=rows.some(r=>r.at%60000!==0);
  const multiDay=delta>=86400000;
  const tick=ms=>multiDay?new Date(ms).toISOString().slice(5,10)+" "+time(ms):
    precise?date(ms).slice(11,-4):time(ms);
  const gap=precise || multiDay?94:38;
  const x=r=>x0+(x1-x0)*(r.at-rows[0].at)/delta;
  const y=m=>y1-(m-low)/(high-low)*(y1-y0);
  const color=warning?"#ffb914":"#1aedda";
  // Include the segment entering the label area. Its endpoints can straddle the
  // threshold even when neither point would cover the text by itself.
  const limit=threshold==null?null:y(threshold);
  const limitText=value(threshold,uom);
  const start=rows.findIndex(r=>x(r)>=x1-62);
  const tail=rows.slice(Math.max(0,start-1)).filter(r=>r.milli!=null).map(r=>y(r.milli));
  const inline=limit!=null && limitText.length<=5 && limit<y1-12 &&
    (tail.every(v=>v<limit-15) || tail.every(v=>v>limit+15));
  const rule=point.alarm?alarmRule(point)+" ":"";
  const graph=svg("svg",{viewBox:"0 0 "+W+" "+H,class:"trend",role:"img",
    "aria-label":rule+"Readings in "+unit(uom)+" · UTC · "+rows.map(r=>date(r.at)+" "+value(r.milli,uom)+" "+r.quality).join(", ")});
  const add=(tag,props,copy)=>{
    const elem=svg(tag,props);
    if (copy!=null) elem.textContent=copy;
    graph.append(elem);
    return elem;
  };
  const defs=add("defs",{});
  const fade=svg("linearGradient",{id:"trend-fill",x1:0,y1:0,x2:0,y2:1});
  for (const [offset,alpha] of [[0,.44],[1,.04]]) fade.append(svg("stop",{offset,"stop-color":color,"stop-opacity":alpha}));
  defs.append(fade);
  for (let i=0;i<=5;i++) {
    const t=low+i*step, yy=y(t);
    const caption=format(t/1000);
    const end=inline && Math.abs(yy-limit)<10?x1-56:x1;
    add("path",{d:"M"+x0+" "+yy+"H"+end,stroke:"#213343"});
    const label=add("text",{x:x0-10,y:yy+4,"text-anchor":"end"},caption+(uom==="C"?" °C":""));
    if(label.textContent.length>6) {label.setAttribute("textLength","42");label.setAttribute("lengthAdjust","spacingAndGlyphs");}
  }
  add("path",{d:"M"+x0+" "+y0+"V"+y1+"H"+x1,stroke:"#6a889c",fill:"none"});
  if (limit!=null && !inline)
    add("path",{d:"M"+x0+" "+limit+"H"+x1,stroke:"#fbfdff","stroke-width":1.4,"stroke-dasharray":"5 5"});
  let segment=[],lastTick=-100;
  function trace() {
    if (segment.length>1) {
      const d="M"+segment.map(pair=>pair.join(" ")).join("L");
      add("path",{d:d+"V"+y1+"H"+segment[0][0]+"Z",fill:"url(#trend-fill)"});
      add("path",{d,stroke:color,fill:"none","stroke-width":3,"stroke-linejoin":"round"});
    }
    segment=[];
  }
  for (let i=0;i<rows.length;i++) {
    const r=rows[i],xx=x(r);
    if (r.quality!=="good" || r.milli==null || (i && r.seq!==rows[i-1].seq+1)) trace();
    if (r.quality==="good" && r.milli!=null) segment.push([xx,y(r.milli)]);
    if (xx-lastTick>=gap && (x1-xx>=(gap>38?gap*1.5:gap) || i===rows.length-1)) {
      add("path",{d:"M"+xx+" "+y1+"v5",stroke:"#91a5b9"});
      const anchor=gap>38 && x1-xx<gap?"end":"middle";
      add("text",{x:xx,y:H-(short?6:14),class:"tick","text-anchor":anchor},tick(r.at));
      lastTick=xx;
    }
  }
  trace();
  if (inline) {
    add("path",{d:"M"+x0+" "+limit+"H"+(x1-56),stroke:"#fbfdff","stroke-width":1.4,"stroke-dasharray":"5 5"});
    add("text",{x:x1-6,y:limit+4,"text-anchor":"end",class:"limit"},limitText);
  }
  rows.forEach(r=>{
    if (r.milli==null) return;
    const c=add("circle",{cx:x(r),cy:y(r.milli),r:4.4,fill:r.quality==="good"?color:"#8295aa"});
    const tip=svg("title");tip.textContent=date(r.at)+" · "+value(r.milli,uom)+" · "+r.quality;c.append(tip);
  });
  if (limit!=null && !inline) {
    return el("div","",graph,p("Alarm ≥ "+limitText+" · Reset ≤ "+value(point.alarm.reset_milli,uom),"alarm-limits"));
  }
  return graph;
}

function dependencies(u,a) {
  const body=el("div");
  const s=u.state(a.id);
  for (const e of u.doc.links) {
    const target=e.from===a.id?e.to:e.to===a.id?e.from:null;
    if (target) body.append(linkRow(u,target,(e.from===a.id?"→ ":"← ")+title(e.relation)));
  }
  for (const part of u.assets.values()) {
    if (part.parent===a.id || a.parent===part.id) body.append(linkRow(u,part.id,part.parent===a.id?"Component":"Parent"));
  }
  if (!body.children.length) body.append(p("No declared links."));
  return group(heading("Direct links"),body,heading("Required assets"),
    ...(s.requires.length?s.requires.map(id=>jump(u,id)):[p("No hard prerequisites declared.")]),
    heading("Dependent assets"),...(s.required_by.length?s.required_by.map(id=>jump(u,id)):[p("None declared.")]),
    note("Ownership and explicit dependencies determine impact. Physical links alone do not establish availability."));
}

function asset(u) {
  const a=u.asset(u.selected), s=u.state(a.id);
  const key=s.points.includes(u.reading)?u.reading:s.alarm_points[0] || s.points[0];
  const reading=u.signal(key), point=u.point(key), high=s.alarm_points.includes(key);
  const above=high && reading.usable && reading.latest.milli>=point.alarm.high_milli;
  const state=above && point.unit==="C"?"High temperature":high?"Active alarm":
    s.alarm_points.length?"Other active alarm":s.health==="current"?"Fresh at file time":title(s.health);
  const top=line(text(a.id,"code"),s.alarm_points.length?alert(state):text(state,"muted"));
  const family=a.kind==="transformer"?"Power transformer":title(a.kind);
  const stats=pair(a.name,a.name===family?title(a.zone)+" · "+u.doc.name:family);
  function tab(key,copy) {
    return fillSelect(button(copy,()=>{
      u.details=key;panel(u);
      $("inspector").querySelector(".tabs [aria-pressed=true]").focus({preventScroll:true});
    }),u.details===key);
  }
  const tabs=el("div","tabs",tab("overview","Overview"),tab("links","Dependencies"));
  const wrap=el("div","insight",top,stats,tabs);
  if (u.details==="links") {
    wrap.append(dependencies(u,a));return wrap;
  }
  const details=[];
  if (s.points.length>1) {
    const pick=select(s.points.map(k=>[k,u.point(k).name+" · "+k]),key);
    pick.onchange=()=>{
      u.reading=pick.value;
      panel(u);
      $("inspector").querySelector(".reading-switch select").focus({preventScroll:true});
    };
    wrap.append(field("Reading",pick,"entry reading-switch"));
  }
  if (point) {
    const sample=reading.latest;
    const first=reading.history.slice(-16)[0];
    const delta=sample?.milli!=null && first?.milli!=null && sample.at>first.at && reading.usable &&
      reading.history.slice(-16).every((s,i,list)=>s.quality==="good" && (!i||s.seq===list[i-1].seq+1))?
      sample.milli-first.milli:null;
    const trend=el("div","reading",el("h3","",point.name),
      line(text(reading.usable?value(sample.milli,point.unit):"Unavailable","big"),
        delta!=null && text((delta>0?"↑ ":delta<0?"↓ ":"")+value(Math.abs(delta),point.unit),"delta "+(high?"hot":"good")) || null));
    if (!reading.usable) trend.append(note(title(reading.state)+" at file time. Last sample is historical.",true));
    if (high && reading.usable && !above)
      trend.append(note("Alarm remains active until a fresh reading reaches "+value(point.alarm.reset_milli,point.unit)+" or below.",true));
    trend.append(chart(reading.history,point,high));
    wrap.append(trend);
    details.push(["Source",u.asset(point.via).name],["Quality",reading.usable?title(sample.quality):title(reading.state)]);
  } else {
    wrap.append(note(s.health==="unmonitored"?"No telemetry bound. The inventory describes this asset.":title(s.health)));
    details.push(["Owner",a.owner],["Source",a.source]);
  }
  if (a.manufacturer) {
    const maker=button(a.manufacturer,()=>u.company(a.manufacturer),"link maker-link",null,"next");
    maker.dir="auto";
    details.push(["Manufacturer",maker]);
  }
  if (a.product) details.push(["Product",a.product]);
  details.push(["Lifecycle",title(s.stage)],["Zone",title(a.zone)]);
  wrap.append(facts(details));
  const room=u.map.room(a.id);
  if(room) wrap.append(sub(room==="WORKS"?"Explore warehouse":"Explore data hall",()=>u.map.interior(a.id),"cube"));
  if (u.report.spatial.unplaced.includes(a.id)) wrap.append(
    sub(u.record.steps.length?"Unplaced · survey details":"Place on site",u.locate,"grid"));
  const outage=u.report.power?.first_interruption;
  if(outage && Object.hasOwn(outage,a.id)) wrap.append(note("Power case affects this asset from minute "+
    outage[a.id]+". Assess recovery separately.",true),sub("Inspect supply",()=>u.show("Power"),"power"));
  const active=u.report.jobs.find(j=>j.point===key && j.task==="inspect");
  const candidate=u.report.proposals.find(z=>z.task==="inspect" && z.target===a.id && z.point===key);
  if (candidate && high) {
    wrap.append(cta(active?"Inspection record":"Plan inspection",()=>{
      u.profile=candidate.profile;u.job=active?.id;u.show("Missions");
    }));
  } else if (u.report.proposals.some(z=>z.vehicle===a.id || z.target===a.id)) {
    wrap.append(cta("Open missions",()=>{
      u.profile=u.report.proposals.find(z=>z.vehicle===a.id || z.target===a.id).profile;
      u.job=null;u.show("Missions");
    }));
  } else wrap.append(cta("Browse assets",()=>u.show("Assets")));
  if (u.doc.lane==="observed-export" && a.kind!=="nuclear-grid-boundary") wrap.append(evidence(u,a));
  const scope=u.doc.lane==="simulated"?"Simulation only. No equipment control.":"File review only. No equipment control.";
  wrap.append(p(scope,"footnote"));
  wrap.append(disclosure("Evidence and time",p(date(u.doc.now)),p(u.doc.reference),
    p("All chart times use UTC. Freshness is evaluated at the file’s reference time."),
    ...s.points.map(k=>{
      const point=u.point(k),signal=u.signal(k);
      const port=u.asset(point.via).ports.find(port=>port.id===point.port);
      const uncertainty=port?.uncertainty_ms;
      return group(heading(point.name),p(point.codec+" · "+title(signal.state)),p(u.asset(point.via).source),
        point.alarm?p(alarmRule(point)):null,
        p("Valid for "+format(point.ttl_ms)+" ms · "+(uncertainty==null?"Clock uncertainty unknown":"Clock ±"+format(uncertainty)+" ms")),
        ...signal.history.slice(-16).map(r=>disclosure(date(r.at)+" · "+value(r.milli,point.unit)+" · "+r.quality,
          p("Sample "+r.seq+" · "+title(r.detail)),p("Received "+date(r.received)),hash(r.sample_sha256))));
    }),p("Asset binding"),hash(s.binding)));
  if (u.receipt?.asset===a.id) {
    const added=u.receipt.revision==="mog.inventory-addition/v1";
    wrap.append(disclosure(added?"Site addition":"Mapping receipt",p("Unverified file · "+u.receipt.evidence),
      hash(u.receipt.file_sha256),sub("Save source receipt",()=>save("mog-source.json",u.receipt),"save")));
  }
  if (s.holds.length) wrap.append(disclosure("Review concerns",...s.holds.map(h=>p(title(h)))));
  return wrap;
}

function assets(u) {
  const query=input("search",{placeholder:"Find an asset",value:u.query || ""});
  query.setAttribute("aria-label","Find an asset");
  const list=el("div"), summary=p("");
  const render=()=>{
    const q=query.value.toLowerCase().trim();
    u.query=query.value;
    const matches=u.doc.assets.filter(a=>[a.id,a.name,a.kind,a.zone].join(" ").toLowerCase().includes(q));
    summary.textContent=matches.length+" of "+u.doc.assets.length+" assets · "+u.report.spatial.placed+" placed";
    list.replaceChildren(...matches.map(a=>{
      const state=u.state(a.id);
      const b=linkRow(u,a.id,state.alarm_points.length?"Active alarm":title(a.kind));
      if (state.alarm_points.length) b.classList.add("alarm-row");
      return b;
    }));
  };
  query.oninput=render;render();
  return group(line(el("h2","","Assets"),button("Files",u.openSites,"link","folder")),
    el("div","search",icon("find"),query),summary,list,sub("Import or export",u.openSites,"save"),
    sub("Set up a connector",()=>u.show("Settings"),"settings"));
}

const taskNames={inspect:"Inspection",maintain:"Maintenance",deliver:"Parts delivery",flight:"Piloted flight"};
const gateNames={
  operator:"Operator assigned",release:"Site release",communications:"Communications available",
  separation:"Separation reviewed",emergency_ready:"Emergency arrangements reviewed",pilot:"Pilot assigned",
  airspace:"Airspace review",weather:"Weather reviewed",preflight:"Preflight review",
  aircraft_records:"Aircraft records reviewed",landing_clear:"Landing area clear",right_of_way:"Right of way reviewed",
  visual_contact:"Visual contact",identification:"Registration and identification reviewed",
  people_and_vehicles:"People and vehicles reviewed",lighting:"Lighting reviewed",camera:"Imager available",
  private_access:"Private site access",path_clear:"Travel area clear",vehicle_release:"Vehicle released for exercise",
  isolated_bench:"Isolated training bench",tools_reviewed:"Service tool reviewed",load_secured:"Part secured",
  aisle_reserved:"Aisle reserved",guide_path:"Guide path available",
};
function checks(u,proposal) {
  const ops=u.facility.operations, conditions={...ops.conditions};
  const fields=proposal.checks.map(key=>{
    const [label,box]=checkbox(gateNames[key] || title(key),conditions[key]);
    box.disabled=!!u.record.steps.length;
    box.onchange=()=>{conditions[key]=box.checked;};
    return label;
  });
  const apply=cta("Apply to exercise",()=>u.run(async()=>{
    const f={...u.facility,operations:{...ops,conditions}};
    const current=u.profile;
    const result=await u.api("replay",f);
    u.close();u.load(result,true);u.profile=current;u.show("Missions");
  }));
  u.dialog("Modeled prerequisites",p(ops.jurisdiction),p(ops.reference),
    p("Checked "+date(ops.checked_at)+" · window "+ops.ttl_ms/1000+" s"),
    ...fields,note("Assumptions only. These checks cannot grant airspace access, permit work or establish regulatory compliance."),
    u.record.steps.length?p("Reopen the initial site to change a recorded exercise."):apply);
}

function orderList(u) {
  const list=el("div");
  for (const job of [...u.report.jobs].reverse()) {
    list.append(item(taskNames[job.task],job.vehicle+" · "+title(job.state),()=>{
      u.job=job.id;u.show("Missions");
    },assetIcon(u.asset(job.vehicle).kind)));
  }
  return list;
}
function labelStep(s) {
  return ({"photograph":"Photograph","return-and-land":"Return and land",
    "review-required":"Review required","replace-isolated-filter":"Replace isolated filter"})[s] || title(s);
}
function timeline(steps,finished,fault) {
  const ol=el("ol","timeline");
  steps.forEach((step,i)=>{
    const hold=step==="hold-for-operator" || step===fault, pending=step==="review-required" && !finished;
    ol.append(el("li",hold?"halt":pending?"pending":"",
      el("span","marker",icon(hold?"alarm":pending?"clock":"check")),labelStep(step)));
  });
  return ol;
}

async function picture(u,job,target,control) {
  try {
    const frame=await u.api("photo",{record:u.record,job:job.id,photo:job.photo.sha256});
    const raw=Uint8Array.from(atob(frame.pixels),s=>s.charCodeAt(0));
    const bytes=new Uint8Array(await crypto.subtle.digest("SHA-256",raw));
    const pin=[...bytes].map(b=>b.toString(16).padStart(2,"0")).join("");
    if (!target.isConnected) return;
    if (pin!==job.photo.pixels_sha256 || frame.sha256!==job.photo.sha256 ||
        raw.length!==job.photo.width*job.photo.height || !frame.synthetic) throw Error("photo-mismatch");
    const canvas=el("canvas","thermal");
    canvas.width=job.photo.width;canvas.height=job.photo.height;
    canvas.setAttribute("role","img");
    canvas.setAttribute("aria-label","Simulated transformer illustration · "+title(frame.example));
    const ctx=canvas.getContext("2d");
    const image=ctx.createImageData(canvas.width,canvas.height);
    raw.forEach((n,i)=>{
      const j=n/255*7, a=Math.min(6,Math.floor(j)), f=j-a;
      const c=frame.palette[a].map((x,k)=>x*(1-f)+frame.palette[a+1][k]*f);
      image.data.set([...c,255],i*4);
    });
    ctx.putImageData(image,0,0);
    const marker=u.report.orders.find(order=>order.id===job.id)?.marker;
    target.replaceChildren(marker?markedFrame(canvas,marker).wrap:canvas,
      el("figcaption","small muted",line(text("Synthetic image"),button("Save",()=>{
        save("mog-synthetic-photo.json",frame);
      },"link","save"))));
    if (control) control.disabled=false;
  } catch {
    target.replaceChildren(note("Image unavailable or mismatched. Review is held.",true));
  }
}
function authorize(u,heading,body,action,submit,image=null) {
  const [label,box]=checkbox("I authorize this simulation only.");
  let editor;
  const confirm=cta(submit,()=>{
    if(!box.checked || (editor && editor.value()===undefined)) return;
    const marker=editor?.value();
    u.act({...action,confirmed:true,...(marker?{marker}:{})});
  });
  const changed=()=>{
    box.checked=false;confirm.disabled=true;
    box.disabled=!!editor && editor.value()===undefined;
  };
  if(image) {
    const canvas=el("canvas","thermal");
    canvas.width=image.source.width;canvas.height=image.source.height;
    canvas.setAttribute("role","img");canvas.setAttribute("aria-label","Simulated inspection image");
    canvas.getContext("2d").drawImage(image.source,0,0);
    editor=cueEditor(u.directory,canvas,image.digest,changed);
    body.append(disclosure("Mark image",editor.body));
  }
  body.addEventListener("input",changed);
  confirm.disabled=true;box.onchange=()=>{confirm.disabled=!box.checked;};
  u.dialog(heading,body,note("This records a simulation decision. It cannot move equipment, release work or clear an alarm."),
    label,confirm);
}
function record(u,job) {
  const inspect=job.task==="inspect", held=job.state==="held";
  const target=el("figure","shot",p("Checking image evidence…"));
  const reviewLabel=inspect?"Review finding":"Review exercise";
  const review=cta(reviewLabel,()=>{
    const pick=select(inspect?[["refer","Refer for assessment"],["inconclusive","Inconclusive"]]:
      [["acknowledge","Acknowledge simulated result"]],null,"Review decision");
    const act={kind:"review",job:job.id,evidence:job.evidence,decision:pick.value};
    pick.onchange=()=>{act.decision=pick.value;};
    authorize(u,reviewLabel,group(p(u.asset(job.target).name+" · "+job.target),
      inspect?note(title(job.photo.example)+" · invented example. No diagnosis is inferred."):null,
      field("Review decision",pick),hash(job.evidence)),act,"Record review",
      inspect?{source:target.querySelector("canvas"),digest:job.photo.pixels_sha256}:null);
  });
  review.disabled=!!job.photo;
  const subject=u.asset(job.vehicle);
  const body=group(line(tag("Simulation"),held?alert("Held"):inspect?alert("Thermal alarm"):text(title(job.state))),
    el("h2","",taskNames[job.task]+" record"),
    el("div","subject",icon(assetIcon(subject.kind)),subject.name+" · "+job.vehicle),
    el("div","subject",icon(assetIcon(u.asset(job.target).kind)),u.asset(job.target).name+" · "+job.target),
    job.photo?target:null,timeline(job.steps,job.state==="reviewed",job.fault));
  if (held) {
    body.append(note("Outcome uncertain. Do not retry. The map shows inventory positions only.",true),
      disclosure("Held resources · "+job.held_resources.length,
        ...job.held_resources.map(k=>linkRow(u,k,title(u.asset(k).kind)))));
    if(job.handover) body.append(heading("Handover recorded"),p(job.handover.reference),
      p("Local record only. All holds remain in effect.","small muted"));
    else body.append(sub("Record a handover",()=>{
      const ref=input("text",{required:true,placeholder:"Review-01",maxLength:32,
        pattern:"[A-Za-z][A-Za-z0-9_\\-]{0,31}"});
      const [consent,box]=checkbox("I confirm this local handover record.");
      const apply=cta("Record handover",()=>{
        if(!box.checked || !ref.reportValidity()) return;
        u.act({kind:"handover",job:job.id,evidence:job.evidence,reference:ref.value,confirmed:true});
      });
      apply.disabled=true;
      box.onchange=()=>{apply.disabled=!box.checked;};
      u.dialog("Hold for independent review",note("No work will be sent. This preserves all holds.",true),
        p(subject.name+" · "+title(job.fault)),p("Use a reference ID only. Omit names and contact information."),
        hash(job.evidence),field("Local review reference",ref),consent,apply);
    },"save"));
  }
  if (job.state==="review") body.append(review);
  if (job.photo) picture(u,job,target,review);
  const order=u.report.orders.find(w=>w.id===job.id || w.service===job.id);
  if (order) {
    body.append(heading("Work order · "+order.asset),p(title(order.state)));
    if(order.marker) body.append(p(cueLabel(order.marker),"small muted"));
    if (order.state==="referred") {
      const next=u.report.proposals.find(p=>p.work===order.id);
      if (next) body.append(cta("Plan service visit",()=>{u.job=null;u.profile=next.profile;u.show("Missions");}));
    }
    if (order.state==="independent-check-required" && job.task==="maintain") {
      body.append(cta("Flag for maintenance",()=>authorize(u,"Maintenance flag",
        p("Set "+job.target+" to maintenance in the simulated hardware record. No return to service."),
        {kind:"maintenance",job:job.id,evidence:job.evidence},"Flag accessory")));
    }
    if (order.state==="maintenance-flagged") body.append(linkRow(u,order.component,"View lifecycle"));
  }
  body.append(p("Simulation only. No equipment control.","footnote"),
    returnTo("All missions",()=>{u.job=null;u.profile=null;u.show("Missions");}),
    disclosure("Evidence",p("Exercise ends "+date(job.finish)),
      p("Symbols show inventory positions. Dashed links indicate related assets, never routes."),hash(job.evidence),
      job.photo?group(p("Relative intensity · uncalibrated"),hash(job.photo.pixels_sha256)):null),
    sub("Export record",u.exportRecord,"save"));
  return body;
}
function planMission(u,proposal) {
  const ops=u.facility.operations;
  const spec=ops.profiles.find(p=>p.id===proposal.profile);
  const name=taskNames[proposal.task];
  // Alternatives must preserve the assignment. A different part, alarm or
  // destination is a separate decision in All missions.
  const choices=u.report.proposals.filter(p=>
    ["task","target","point","spare","part","work"].every(k=>p[k]===proposal[k]) &&
    (p.task==="inspect" || p.base===proposal.base));
  const vehicles=select(choices.map(p=>[p.profile,u.asset(p.vehicle).name+" · "+p.vehicle+
    (choices.filter(c=>c.vehicle===p.vehicle).length>1?" · "+p.profile:"")]),proposal.profile);
  vehicles.disabled=choices.length===1;
  vehicles.onchange=()=>{u.profile=vehicles.value;u.show("Missions");};
  const mode=select(proposal.faults.map(f=>[f,f==="none"?"No fault":title(f)]));
  const budget=n=>proposal.unit==="s"?n+" s":value(n,"%");
  const identify=k=>u.asset(k).name+" · "+k;
  const binding=[["From",identify(spec.base)],["Target",identify(spec.target)]];
  if(spec.point) binding.push(["Reading",u.point(spec.point).name+" · "+spec.point]);
  if(spec.payload) binding.push(["Equipment",identify(spec.payload)]);
  if(spec.spare || spec.part) binding.push(["Part",identify(spec.spare || spec.part)]);
  const body=group(line(tag("Simulation"),proposal.holds.length?alert("Held"):text("Review required","muted")),
    el("h2","",name+" plan"),field("Vehicle",vehicles),
    p(title(u.asset(spec.vehicle).kind),"muted small"),
    facts([...binding,
           ["Duration",spec.duration_s+" s"],["Before",budget(proposal.before)],
           ["After",budget(proposal.after)],["Reserve",budget(proposal.reserve)]]));
  if (proposal.holds.length) {
    body.append(note(proposal.holds.map(title).join(" · "),true));
    if(proposal.holds.some(h=>["power-window","supply-interrupted","platform-interrupted"].includes(h))) {
      body.append(sub("Inspect supply",()=>u.show("Power"),"power"));
    }
    if (proposal.holds.includes("reviewed-handoff-required")) {
      const delivery=ops.profiles.find(p=>p.part===spec.spare && p.target===spec.base);
      if (delivery) body.append(sub("Plan spare delivery",()=>{u.profile=delivery.id;u.show("Missions");},"truck"));
    }
  }
  body.append(button("Review prerequisites",()=>checks(u,proposal),"link","shield"),
    field("Test condition",mode),disclosure("Exercise steps",...proposal.steps.map(k=>p(labelStep(k)))),
    disclosure("Required assets",...proposal.resources.map(k=>linkRow(u,k,title(u.asset(k).kind)))));
  if (!proposal.holds.length) {
    body.append(cta("Review simulation",()=>authorize(u,"Authorize rehearsal",group(
      p(name+" · "+identify(spec.vehicle)),facts([...binding,["Ends",date(proposal.finish)]]),
      p(mode.selectedOptions[0].textContent),...proposal.steps.map(s=>el("span","small",labelStep(s))),
      p("Proposal"),hash(proposal.sha256)),{kind:"simulate",proposal:proposal.sha256,profile:spec.id,fault:mode.value},
      "Run simulation")));
  }
  body.append(note("Simulated conditions. No live authority, navigation or legal clearance."),
    returnTo("All missions",()=>{u.profile=null;u.show("Missions");}));
  return body;
}
function missions(u) {
  const selected=u.report.jobs.find(job=>job.id===u.job);
  if (selected) return record(u,selected);
  const plan=u.report.proposals.find(p=>p.profile===u.profile);
  if (plan) return planMission(u,plan);
  const wrap=group(line(el("h2","","Missions"),tag("Simulation")));
  if (!u.report.proposals.length) {
    wrap.append(p("This inventory has no facility mission profile."),sub("Choose a site",u.openSites,"site"));
  } else {
    wrap.append(p("Rehearse an assignment. All actions require review."));
    if(u.report.jobs.length) wrap.append(heading("Records"),orderList(u));
    const list=el("div");
    for (const prop of u.report.proposals) {
      const v=u.asset(prop.vehicle);
      list.append(item(v.name,taskNames[prop.task]+" · "+prop.target+" · "+(prop.holds.length?"Held":"Review required"),()=>{
        u.job=null;u.profile=prop.profile;u.show("Missions");
      },assetIcon(v.kind)));
    }
    wrap.append(heading("Assignments"),list);
  }
  wrap.append(sub("Export record",u.exportRecord,"save"));
  return wrap;
}

const cases={normal:"Normal supply","grid-loss":"Grid outage","start-failed":"Outage + failed start",
  "battery-loss":"Outage + UPS loss","cooling-loss":"Cooling loss","panel-loss":"Panel loss"};

function editPower(u) {
  const power=structuredClone(u.facility.power);
  const form=el("form","group",p("Edit one-minute AC planning assumptions for this site."));
  const fields=[];
  function number(k,object,label,min=0,max=100000000) {
    const ctl=input("number",{step:1,min,max,required:true,value:object[k]});
    fields.push(()=>{object[k]=ctl.valueAsNumber;});
    form.append(field(label,ctl));
  }
  number("minutes",power,"Study length (min)",1,120);
  number("grid_w",power,"Grid limit (W)",1);
  if (power.standby) {
    const g=power.standby;
    form.append(heading("Standby generator"));
    number("rated_w",g,"Rated output (W)",1);
    number("delay_min",g,"Startup delay (min)",0,120);
    number("ramp_w_per_min",g,"Ramp (W/min)",1);
    number("eta_out",g,"Conversion efficiency (‰)",1,1000);
    number("fuel_wh",g,"Fuel energy (Wh)",0,1e9);
    number("start_wh",g,"Starting fuel (Wh)",0,1e9);
  }
  if (power.ups) {
    const b=power.ups;
    form.append(heading("UPS"));
    number("capacity_wh",b,"Capacity (Wh)",1);
    number("initial_wh",b,"Initial energy (Wh)");
    number("reserve_wh",b,"Reserve (Wh)");
    number("discharge_w",b,"Discharge limit (W)",1);
    number("eta_out",b,"Discharge efficiency (‰)",1,1000);
  }
  form.append(heading("Panel loads"));
  form.append(p("Priority 1 is served first. Equal ranks use asset ID order."));
  for (const load of power.loads) {
    const name=u.asset(load.asset).name;
    number("watts",load,name+" (W)",1);
    number("priority",load,name+" priority",1,12);
  }
  const reference=input("text",{required:true,maxLength:120,placeholder:"Assumptions or source"});
  const apply=cta("Recalculate",null);apply.type="submit";
  form.append(field("Reference",reference),apply);
  form.onsubmit=e=>{
    e.preventDefault();
    u.run(async()=>{
      fields.forEach(f=>f());power.reference=reference.value.trim();
      const next=await u.api("replay",{...u.facility,power});
      u.close();u.load(next,true);u.show("Power");
    });
  };
  u.dialog("Facility power",form);
}
function intervalExplorer(u,r) {
  const scale=322/r.minutes;
  const bars=svg("svg",{viewBox:"0 0 324 94",class:"supply-plot",role:"img",
    "aria-label":"Supply mix and unserved watts by minute. Use the slider for exact amounts."});
  const series=[["grid_w","Grid","#1ce0ce"],["generator_w","Generator","#a48aff"],
                ["ups_w","UPS","#399eff"],["unserved_w","Unserved","#ffbc21"]];
  for (const row of r.rows) {
    let y=88;
    for(const [k,,fill] of series) {
      const height=82*row[k]/r.demand_w;
      y-=height;
      if(height) bars.append(svg("rect",{x:1+scale*row.minute,y,width:Math.max(scale*.8,scale-2.1),
          height,fill,opacity:.84}));
    }
  }
  const cursor=svg("rect",{x:0,y:2,rx:2,width:scale+1,height:90,stroke:"white",fill:"none","stroke-width":2});
  bars.append(cursor);
  const index=input("range",{min:0,max:r.minutes-1,value:u.minute??r.rows.find(row=>row.unserved_w)?.minute??0});
  index.setAttribute("aria-label","Study minute");
  index.disabled=r.minutes===1;
  const readout=text("","code"), current=el("div","supply-series"), condition=p("","small muted");
  const summary=el("div","supply-impact");
  summary.setAttribute("aria-live","polite");
  function update() {
    u.minute=index.valueAsNumber;
    const row=r.rows[u.minute], count=row.impacted.length;
    cursor.setAttribute("x",1+scale*u.minute);
    readout.textContent="Minute "+row.minute;
    index.setAttribute("aria-valuetext","Minute "+row.minute+" · "+row.unserved_w+" W unserved");
    current.replaceChildren(...series.map(([k,name,shade])=>{
      const dot=svg("svg",{width:10,height:10,"aria-hidden":"true"});
      dot.append(svg("rect",{width:10,height:10,rx:2,fill:shade}));
      return el("span","flow-reading",dot,text(name),el("strong","",format(row[k])+" W"));
    }));
    condition.textContent="Generator "+row.generator.replaceAll("-"," ")+
      (row.ups_wh!=null?" · UPS "+format(row.ups_wh)+" Wh":"");
    summary.replaceChildren();
    if(count) summary.append(disclosure(count+" affected · amber rings",...row.impacted.map(k=>{
      const lost=row.deficits_w[k];
      return line(jump(u,k),text(lost?format(lost)+" W lost":"Dependent"));
    })));
    else summary.append(p("All declared loads served in this minute.","small muted"));
    u.map.interval(row);
  }
  index.oninput=update;
  bars.onclick=e=>{
    const box=bars.getBoundingClientRect();
    index.value=Math.floor(r.minutes*(e.clientX-box.left)/box.width);
    update();
    index.focus({preventScroll:true});
  };
  update();
  return el("section","interval",line(heading("Supply mix"),readout),bars,index,current,condition,summary);
}

function power(u) {
  const r=u.report.power, plan=u.facility.power;
  if (!r) return group(el("h2","","Power"),p("No facility panel declared for this site."),
    link("Open energy planning","/energy"),sub("Choose a site",u.openSites,"site"));
  const choice=select(u.report.cases.map(key=>[key,cases[key]]),r.case);
  choice.disabled=!!u.record.steps.length;
  choice.onchange=()=>u.run(async()=>{
    try {
      const next=await u.api("replay",{...u.facility,case:choice.value});
      u.load(next,true);u.show("Power");
    } catch(error) {choice.value=r.case;throw error;}
  });
  const body=group(line(el("h2","","Power"),tag("Simulation")),field("Supply case",choice),
    heading("Unserved energy"),text(format(r.unserved_wh)+" Wh","big "+(r.unserved_w_min?"hot":"good")),
    r.unserved_w_min && !r.unserved_wh?p(format(r.unserved_w_min)+" W·min · below displayed resolution"):null,
    facts([["Demand",format(r.demand_w)+" W"],["Window",r.minutes+" min"],
           ["Fuel used",r.fuel_used_wh==null?"No generator":format(r.fuel_used_wh)+" Wh"],
           ["UPS at end",plan.ups?format(r.rows.at(-1).ups_wh)+" Wh":"Absent"]]));
  body.append(intervalExplorer(u,r));
  if (r.manual_recovery) {
    body.append(note("Interruption modeled. Manual recovery review required.",true),
      disclosure("First affected minute",...Object.entries(r.first_interruption).map(([k,n])=>line(jump(u,k),text("Minute "+n)))));
  }
  if (u.record.steps.length) body.append(p("This record preserves its power case. Reopen the initial site to change it."));
  else body.append(sub("Edit assumptions",()=>editPower(u),"power"));
  if (u.comparison) {
    const list=group(heading("Unserved energy"),...u.comparison.comparisons.map(v=>line(
      text(cases[v.case]),text(format(v.unserved_wh)+" Wh",v.unserved_w_min?"hot":"good"))),
      sub("Save comparison",()=>save("mog-power.json",{facility:u.facility,...u.comparison}),"save"));
    body.append(list);
  } else body.append(cta("Compare cases",()=>u.run(async()=>{
    u.comparison=await u.api("power",u.record);u.show("Power");
  })));
  const timeline=el("table","power-table");
  timeline.append(el("caption","","Minute averages · W"),el("thead","",el("tr","",...["Min","Grid","Gen","UPS","Lost"].map(s=>el("th","",s)))));
  const tbody=el("tbody");
  for (const row of r.rows) tbody.append(el("tr","",...[row.minute,row.grid_w,row.generator_w,row.ups_w,row.unserved_w].map(n=>el("td","",n))));
  timeline.append(tbody);
  body.append(disclosure("Interval ledger",timeline),p(plan.reference),
    sub("Save power trace",()=>u.run(async()=>{
      const trace=await u.api("trace",u.record);
      if(trace.basis!==u.record.head || trace.power_model_sha256!==r.power_model_sha256)
        throw Error("record-mismatch");
      save("mog-panel.txt",new Blob([trace.text],{type:"text/plain"}));
    }),"save"),
    p("An optional offline checker can verify these calculations. The trace includes load identifiers.","muted small"),
    note("Single panel. No switching transients, recharge, protection study or automatic restart."),
    link("Energy planning","/energy"));
  return body;
}
function platform(u) {
  const check=u.platform;
  const pin=input("text",{placeholder:"Optional expected SHA-256",maxLength:64,
    value:check?.expected_sha256 || "",spellcheck:false});
  const [chooser,source]=fileEntry("Offline file index");
  const body=group(line(el("h2","","Platform"),icon("platform")),heading("Running application"),
    p("Compare packaged files and run an isolated signal, image and refusal check."),
    field("Reviewed release digest",pin),
    disclosure("Compare file groups",p("Optional · Use an offline self-check index and a release digest verified separately. Only group counts are returned."),chooser),
    cta(check?"Check again":"Check workspace",()=>u.run(async()=>{
      const baseline=pin.value.trim() || null;
      if(source.files.length && !baseline) throw Error("baseline-required");
      const reference=source.files.length?await read(source,65536):undefined;
      u.platform=await u.api("platform",{baseline,reference});
      u.show("Platform");
    })));
  if (check) {
    const result=check.holds.length?check.holds.map(title).join(" · "):check.baseline_match?
      "Matches supplied baseline":"Checks passed · baseline absent";
    const status=check.process;
    body.append(note(result,!!check.holds.length),facts([
      ["Listener",status?(status.draining?"Draining":status.ready?"Ready":"Held"):"Not sampled"],
      ["Storage sample",status?.check_age_s!=null?status.check_age_s+" s old":"Not sampled"],
      ["Since startup",check.startup_match==null?"Unknown":check.startup_match?"Unchanged":"Drift"],
      ["Synthetic replay",check.exercise_sha256?"Passed":"Held"]]),
      disclosure("Application files",...Object.entries(check.groups).map(([k,g])=>
        line(text(title(k)),text(g.files+" files · "+g.missing+" missing"))),
        p("Source digest"),hash(check.code_sha256 || "Unavailable")),
      sub("Save receipt",()=>save("mog-platform.json",check),"save"));
    if(check.comparison) {
      body.append(heading("Release differences"));
      for(const [k,c] of Object.entries(check.comparison.groups)) {
        const issues=[["added",c.added],["changed",c.changed],["missing",c.missing]]
          .filter(([,n])=>n).map(([label,n])=>n+" "+label);
        body.append(line(text(title(k)),issues.length?text(issues.join(" · "),"hot"):
          text(c.matched+" matched","good")));
      }
      body.append(p("Compared against the supplied file index. No signature or host identity check.","small muted"));
    }
    if (check.holds.length) body.append(note("Withhold rollout. Compare a trusted copy, preserve the workspace and rehearse recovery offline.",true));
    body.append(p("Point-in-time result. Run a new check after changes.","small muted"));
  }
  body.append(heading("Modeled host"));
  const host=u.report.host;
  if (host) body.append(p("From the facility file. The actual server location is unknown."),
    linkRow(u,host.asset,"Software service"),...host.requires.map(k=>linkRow(u,k,"Prerequisite")),
    note(!host.covered?"No supply model links this host to a panel.":host.interrupted_at!=null?
      "Interrupted at minute "+host.interrupted_at:"No interruption recorded in this case.",!host.covered || host.interrupted_at!=null),
    sub("Inspect supply",()=>u.show("Power"),"power"));
  else body.append(p("This site does not declare a MOG host."));
  body.append(p("No equipment access or automatic repair. A matching digest does not authenticate a release."),link("Three.js license","/three.LICENSE"));
  return body;
}

export function panel(u) {
  const panels={Site:asset,Assets:assets,Missions:missions,Power:power,Platform:platform};
  const body=panels[u.section](u);
  if (u.report.audit.length && u.section!=="Platform") {
    body.append(disclosure("Exercise audit",...u.report.audit.slice().reverse().map(e=>group(
      line(text(title(e.kind)),text(title(e.outcome),e.outcome==="recorded"?"good":"hot")),
      p("Actor digest · "+e.actor.slice(0,12),"muted small"),hash(e.head))),
      p("Imported review identities are unverified.")));
  }
  $("inspector").replaceChildren(body);
}
