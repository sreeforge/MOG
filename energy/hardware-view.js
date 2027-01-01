// Read-only projections. Everything supplied by an import reaches the DOM as text.
import { $, actions, button, details, el, fmt, hint, icon, json, pretty, saveFile, select, svg, table } from "./energy-ui.js";

import { disturbance } from "./hardware-trace.js";

export const title = value => pretty(value).replace(/^./, c => c.toUpperCase());
export const row = (...nodes) => el("div", nodes, "spread");
export const stack = (...nodes) => el("div", nodes, "stack");
export const time = ms => new Date(ms).toISOString().replace("T"," ").replace(".000Z","Z");
export const format = (n, unit) => n == null ? "Unknown" : fmt(n/1000) + " " + (unit === "C" ? "°C" : unit);
const kindName = new Map([
  ["protection-relay", "Protection IED"], ["revenue-meter","Power meter"],
  ["solar-array","PV array"], ["industrial-battery","Battery system"],
  ["cooling-loop","Cooling unit"], ["drone","Inspection UAV"], ["quadruped","Quadruped"],
  ["pcb","PCB"], ["adc","ADC"], ["dac","DAC"], ["plc","PLC"], ["rtu","RTU"], ["scada","SCADA"], ["pmu","PMU"], ["ups","UPS"], ["pdu","PDU"]
]);
const name = kind => kindName.get(kind) || title(kind);
const symbols = new Map([
  ["transformer","transformer"], ["distribution-transformer","transformer"],
  ["protection-relay","ied"], ["revenue-meter","meter"], ["power-meter","meter"],
  ["solar-array","pv"], ["solar-inverter","pv"], ["industrial-battery","battery"],
  ["battery","battery"], ["home-battery","battery"], ["cooling-loop","fan"],
  ["drone","drone"], ["quadruped","dog"], ["bus","bus"], ["grid-supply","tower"],
  ["temperature-sensor","sensor"]
]);
const symbol = kind => symbols.get(kind) || "case";
const warning = text => el("span", [icon("warning"), text], "warning");
const pill = (key, value) => el("span", [key+" · ", value]);
const vessel = (heading, subtitle) => el("div", [el("h2",heading), el("p",subtitle)],"headline");
const empty = label => el("p", label, "empty");
const digest = text => el("code", text, "digest");
const next = (label, fn) => button([label, icon("arrow")], fn, "outline");

export function panel(side, body, extra=[]) {
  side.classList.add("side");
  body.classList.add("detail");
  $("board").replaceChildren(side, body);
  for (const table of body.querySelectorAll("table")) mobileRows(table);
  $("extra").replaceChildren(...extra);
}

function mobileRows(table) {
  table.classList.add("mobile-rows");
  const labels=Array.from(table.querySelectorAll("th"),h=>h.textContent);
  for (const tr of table.tBodies[0].rows) {
    for (const td of tr.cells) td.dataset.field=labels[td.cellIndex];
  }
}

export function resizePlot(u) {
  const plot=$("board").querySelector(".plot[data-point]");
  if (!plot || !u.doc) return;
  const key=plot.dataset.point;
  plot.replaceWith(chart(u.point(key),u.signal(key)));
}

function chart(p, signal) {
  const latest = signal.latest;
  const history = signal.history.slice(-8);
  const n = history.length;
  const area = el("figure", [], "plot");
  area.dataset.point=p.id;
  const caption = el("figcaption", [
    el("div",[el("h3",p.name), el("strong",format(latest?.milli,p.unit))]),
    el("span",signal.usable ? (n > 1 ? "Last "+n+" samples" : "Latest sample") : title(signal.state),
      signal.usable ? "muted" : "warning")
  ]);
  area.append(caption);
  if (!signal.usable) area.append(hint("Last received value only. Excluded from inspection eligibility."));
  if (n < 2) {
    area.append(el("div", n ? "One sample. A trend requires more readings." : "No samples received.",
      "single-reading"));
    return area;
  }
  const valid = history.filter(v => v.milli != null && v.quality === "good");
  if (!valid.length) {
    area.append(empty("No readings with good source quality."));
    return area;
  }
  const small = matchMedia("(max-width: 740px)").matches;
  const [width,height,left,bottom,right] = small ? [340,228,49,191,325] : [980,293,79,249,965];
  const top = 13;
  const data = valid.map(v => v.milli/1000);
  const threshold = p.alarm?.high_milli / 1000;
  if (p.alarm) data.push(threshold);
  const min = Math.min(...data), max = Math.max(...data);
  const span = Math.max(max-min, 0.001);
  const tickSize = min===max && min===0 ? 1 : span / (small ? 4 : 8);
  const base = 10**Math.floor(Math.log10(tickSize));
  const step = Math.max(0.001, [1,2,5,10].map(x=>x*base).find(s=>s>=tickSize) || base*10);
  const lo = min===0 && max===0 ? 0 : Math.floor(min / step) * step - step;
  const hi = Math.max(lo + 4*step, Math.ceil(max / (step*2)) * step*2 + (small ? 0 : step*2));
  const first = history[0].at, duration = history.at(-1).at - first;
  const useOffset = Math.max(Math.abs(hi),Math.abs(lo)) / step > 100;
  const scale = step>=1000000 ? 1000000 : step>=1000 ? 1000 : 1;
  const zero = useOffset ? lo : 0;
  if (scale!==1 || useOffset) area.append(hint("Axis step "+fmt(step)+" "+p.unit+
    (useOffset?" · Offset from "+fmt(zero)+" "+p.unit:"")+(scale!==1?" · Labels × "+fmt(scale):"")));
  const x = v => left+(small ? 8 : 24) + (right-left-(small ? 22 : 84)) *
    (duration ? (v.at-first)/duration : history.indexOf(v)/(n-1));
  const y = v => bottom - (bottom-top) * (v-lo) / (hi-lo);
  const root = svg("svg", {class:"series", viewBox:"0 0 "+width+" "+height, role:"img",
    "aria-label":p.name+", "+n+" samples. "+(p.alarm?"Review threshold "+format(p.alarm.high_milli,p.unit)+". ":"")+
      "Use Signals for exact values."});
  const line = (x1,y1,x2,y2,cls) => svg("line",{x1,y1,x2,y2,class:cls},root);
  const label = (text,x,y,anchor="middle",css="") => {
    const tag = svg("text",{x,y,"text-anchor":anchor,class:css},root);
    tag.textContent = text;
    return tag;
  };
  for (let i=0; i<=Math.round((hi-lo)/step); i++) {
    const v = lo+i*step;
    line(left,y(v),right,y(v),"gridline");
    const mark=(v-zero)/scale;
    label(fmt(Math.abs(mark)<0.0005 ? 0 : mark),left-9,y(v)+5,"end");
  }
  if (!small) label((p.unit === "C" ? "Temperature (°C)" : p.unit),0,0)
    .setAttribute("transform","translate(18 133) rotate(-90)");
  line(left,top,left,bottom,"axis");
  line(left,bottom,right,bottom,"axis");
  let previous = -100;
  history.forEach((v,i) => {
    line(x(v),top,x(v),bottom,"gridline");
    const gap = small ? 63 : 80;
    if (x(v)-previous >= gap && (i===n-1 || x(history.at(-1))-x(v) >= gap)) {
      const clock = time(v.at);
      label(clock.slice(11,duration && duration < 60000 ? 19 : 16), x(v),bottom+26,
        small && i===n-1 ? "end" : small && !i ? "start" : "middle");
      previous = x(v);
    }
  });
  const pair = v => x(v)+","+y(v.milli/1000);
  // Never join non-consecutive, missing or bad samples across a gap.
  let segment = [];
  function draw() {
    if (segment.length > 1) {
      const points = segment.map(pair).join(" ");
      svg("polygon",{points:x(segment[0])+","+bottom+" "+points+" "+x(segment.at(-1))+","+bottom,
        class:"shade"},root);
      svg("polyline",{points,class:"trace"},root);
    }
    segment = [];
  }
  for (const v of history) {
    if (!valid.includes(v) || (segment.length && (v.seq!==segment.at(-1).seq+1 ||
        v.at-segment.at(-1).at>=p.ttl_ms))) draw();
    if (valid.includes(v)) segment.push(v);
  }
  draw();
  if (p.alarm) {
    line(left,y(threshold),right,y(threshold),"threshold");
    if (!small) label(format(p.alarm.high_milli,p.unit),right-2,y(threshold)-5,"end","limit-label");
    else area.append(el("p","Review at "+format(p.alarm.high_milli,p.unit),"mobile-limit"));
  }
  for (const v of valid) {
    const circle = svg("circle",{cx:x(v),cy:y(v.milli/1000),r:small?4:5,
      class:v.seq===latest?.seq && signal.alarm_seq ? "exceeded":"sample"},root);
    svg("title",{},circle).textContent = time(v.at)+" · "+format(v.milli,p.unit);
  }
  area.append(root);
  return area;
}

function connections(u, asset) {
  const node = (id, active=false) => {
    const a = u.asset(id);
    return button([el("span",icon(active && symbol(a.kind)==="transformer" ? "coil" : symbol(a.kind))),
      a.name], () => u.select(id), active?"node active":"node");
  };
  const rel = u.doc.links.filter(l=>l.from===asset.id || l.to===asset.id);
  const before = rel.filter(l=>l.to===asset.id && l.relation==="feeds");
  const after = rel.filter(l=>l.from===asset.id && l.relation==="feeds");
  const root = el("section", el("h3","Connections"), "connections");
  if (before.length===1 && after.length===1 && before[0].from!==after[0].to) {
    root.append(el("div",[node(before[0].from),el("hr"),node(asset.id,true),el("hr"),
      node(after[0].to)],"network"));
  } else if (rel.length) {
    const items = rel.slice(0,4).map(l => row(el("span",u.asset(l.from).name),
      el("small",title(l.relation)),el("span",u.asset(l.to).name)));
    root.append(stack(...items));
    if (rel.length>4) root.append(hint("All "+rel.length+" links are in asset details."));
  } else root.append(hint(asset.parent ? "Part of "+u.asset(asset.parent).name :
    "No physical or logical links declared."));
  return root;
}

function attributes(u, a, status) {
  const links = u.doc.links.filter(l=>l.from===a.id || l.to===a.id);
  const base = [["Asset ID",a.id],["Family",a.kind],["Source",a.source],["Owner",a.owner],
    ["Zone",title(a.zone)],["Parent",a.parent || "None"],["Manufacturer",a.manufacturer],["Product",a.product],
    ["Config version",a.config_version],["Profile",a.profile],
    ["Requires",status.requires.join(", ") || "No declared prerequisites"],
    ["Required by",status.required_by.join(", ") || "No declared dependents"],
    ["Firmware",a.firmware],["Patch",a.patch],["Support end",a.support_end && time(a.support_end)],
    ["Commissioned",String(a.commissioned ?? "Unknown")],["Interlock confirmed",String(a.interlock ?? "Unknown")],
    ["Holds",status.holds.map(title).join(", ") || "None declared"]];
  base.push(["Binding digest",digest(status.binding)]);
  if ("enabled" in a) base.push(["Enabled in export",String(a.enabled)]);
  const ports = (a.ports||[]).map((p,i)=>[p.id,p.link,p.protocol,p.version,p.security,p.clock,
    status.ports[i].fragments.join(", ") || (status.ports[i].candidates.length?
      "Inventory only · Check map for "+status.ports[i].candidates.join(", "):
      "Inventory only · No matching reader")]);
  const attrs = details("Asset details and interface coverage",table("Asset provenance",["Field","Value"],base));
  if (a.component) {
    const c=a.component;
    attrs.append(el("h3",u.doc.bill.format+" · Bill "+u.doc.bill.version),
      hint("Declared "+c.type+" · Version "+(c.version||"unknown")+
        " · Assembly "+(c.container||"top level")),
      hint("Component digest"),digest(c.sha256||"Not supplied"),
      hint("Series digest"),digest(u.doc.bill.series),
      hint(c.dependencies_declared?"Dependencies declared for this component.":"No dependency list supplied."),
      c.advisories.length ? table("Supplier claims",["Advisory","Supplier status"],
        c.advisories.map(v=>[v.id,title(v.state)])) : hint("No advisory supplied. Exposure is unknown."),
      hint("Verify all supplier statements independently. No software or hardware has been inspected."));
  }
  if (a.assurance) attrs.append(details("Declared identity and review window",json(a.assurance)));
  attrs.append(ports.length ? table("Interface profiles",["Port","Link","Profile","Edition","Security",
    "Clock","Offline fragment"],ports) : hint("No device interface declared."));
  if (ports.length) attrs.append(details("Transport, profile and clock declarations",json(a.ports)));
  if (status.requires.length || status.required_by.length) {
    attrs.append(hint("Prerequisites include component parents and explicit dependencies. "+
      "A feed link alone cannot predict an outage."));
  }
  if (links.length) attrs.append(table("All asset links",["From","Relationship","To"],
    links.map(l=>[l.from,title(l.relation),l.to])));
  attrs.append(hint("Declared interfaces only. No transport, conformance or physical compatibility test."));
  return attrs;
}

export function inventory(u) {
  const doc = u.doc, a = u.asset(u.selected);
  const current = u.status(a.id);
  const finder = el("input");
  finder.type="search";
  finder.placeholder="Find an asset";
  finder.setAttribute("aria-label",finder.placeholder);
  finder.value=u.filter;
  const roster = el("div",[],"roster");
  const side = el("aside", [row(el("h2",doc.name), ...(doc.lane==="simulated" ?
    [button(icon("plus"),u.add,"square","Add asset")] : [])),
    el("div",[icon("find"),finder],"finder"), roster]);
  function list() {
    const needle = finder.value.trim().toLowerCase();
    u.filter = finder.value;
    const assets = doc.assets.filter(x=>[x.id,x.name,x.kind,name(x.kind)].join(" ").toLowerCase().includes(needle));
    roster.replaceChildren(...assets.map(item=>{
      const status = u.status(item.id);
      const active = status.health==="attention";
      const text = el("span",[el("b",item.name),el("small",name(item.kind))],"labels");
      const alerts = el("span",[el("span",[],"dot "+status.health)],"status");
      if (active) alerts.append(icon("warning"));
      const row = button([icon(symbol(item.kind)),text,alerts],()=>u.select(item.id),"asset",
        item.name+", "+(active?"Needs review":title(status.health)));
      row.setAttribute("aria-pressed",String(item.id===a.id));
      return row;
    }));
    if (!assets.length) roster.append(empty("No assets match this search."));
  }
  finder.oninput=list;
  list();
  const pointKey = current.alarm_points[0] || current.points[0];
  const p = u.point(pointKey), signal = u.signal(pointKey);
  const lead = vessel(a.name,[a.id,name(a.kind),title(current.stage)].join("  ·  "));
  if (current.health==="attention") lead.firstChild.append(warning("Needs review"));
  const information = attributes(u,a,current);
  function viewDetails() {
    information.open=true;
    information.querySelector("summary").focus();
    information.scrollIntoView({block:"start"});
  }
  const go = doc.lane!=="simulated" ?
    (p?next("View signal",()=>u.openSignal(p.id)):next("View details",viewDetails)) :
    pointKey && signal.alarm_seq ? next("Inspect options",()=>u.openOrder(pointKey)) :
      next("Manage asset",()=>u.openOrder(null));
  const body = el("article",row(lead,go));
  if (u.report.disturbance) {
    body.append(disturbance(u.report.disturbance,side));
  } else if (p) {
    body.append(chart(p,signal), connections(u,a));
    const reading = signal.latest;
    body.append(el("footer",[pill("Source",u.asset(p.via).name),
      pill("Quality",title(signal.usable?reading.quality:signal.state)),
      pill("Age",reading && reading.at<=doc.now ? fmt((doc.now-reading.at)/1000)+" s":"Unknown")]));
  } else {
    if (a.component) {
      const c=a.component;
      const findings=current.advisory_sources.filter(key=>key!==a.id);
      const affected=current.required_by;
      body.append(stack(
        el("h3",u.doc.bill.format+" · Revision "+u.doc.bill.version),
        hint("Declared "+c.type+" · "+(c.version||"Unknown version")+
          " · "+(c.sha256?"Digest supplied":"No component digest")),
        hint(c.dependencies_declared?"Declared prerequisites · "+(current.requires.join(", ")||"None"):
          "Dependency list unknown"),
        hint("Required by · "+(affected.join(", ")||"None declared")),
        ...(findings.length ? [el("b","Review advisory sources"),
          actions(...findings.map(key=>button(u.asset(key).name,()=>u.select(key),"outline")))] :
          !current.advisory_sources.length ? [hint("No open claim recorded. Exposure remains unverified.")] : []),
        ...(c.advisories.length?[table("Advisories for this component",["Advisory","Supplier status"],
          c.advisories.map(v=>[v.id,title(v.state)]))]:[]),
        hint("Dependency links guide review. They do not establish exposure or predict an outage.")
      ));
    } else body.append(el("p","Inventory only. No measured state is available for this asset.","empty"),
      connections(u,a));
  }
  panel(side,body,[information,review(u)]);
}

function playback(u) {
  const trace = u.report.timeline;
  const step = el("select");
  step.setAttribute("aria-label","Event in receipt order");
  trace.forEach((item,i)=>{
    const change = item.changes[0];
    const label = item.kind==="expiry" ? item.changes.length+" expired" :
      change.point+" · "+title(change.transition||item.status);
    step.add(new Option((i+1)+" · "+time(item.when)+" · "+label, String(i)));
  });
  const previous=button("Previous event",()=>move(-1),"outline");
  const next=button("Next event",()=>move(1),"outline");
  const summary=hint("");
  summary.setAttribute("role","status");
  const rows=el("div");
  function move(offset) {
    step.selectedIndex+=offset;
    refresh();
  }
  function refresh() {
    const cursor=step.selectedIndex;
    previous.disabled=cursor===0;
    next.disabled=cursor===trace.length-1;
    const item=trace[cursor];
    const known=new Map();
    for (const frame of trace.slice(0,cursor+1)) {
      for (const change of frame.changes) known.set(change.point,change);
    }
    const source=item.index===null?null:u.doc.samples[item.index];
    const change=item.changes[0];
    summary.textContent=(cursor+1)+" of "+trace.length+" · "+time(item.when)+" · "+
      (source?source.point+" · "+title(item.kind)+" · "+title(item.status)+
        (change.transition?" · Alarm "+change.transition:"")+" · Source "+time(source.at):
        "Freshness expired for "+item.changes.map(c=>c.point).join(", ")+".");
    rows.replaceChildren(table("State at event",["Point","State","Usable value","Alarm"],
      u.doc.points.map(point=>{
        const r=known.get(point.id);
        return [point.id,r?title(r.state):"Unseen",r?.milli==null?"—":format(r.milli,point.unit),
          r?.alarm_seq?"Active · "+r.alarm_seq:"—"];
      })));
    mobileRows(rows.querySelector("table"));
  }
  step.onchange=refresh;
  refresh();
  return details("Replay events",hint("Read only · The table follows receipt order, before any reviews. "+
    "A missing or unusable value cannot clear an alarm."), el("label",["Event in receipt order",step]),
    row(previous,next),summary,rows);
}

export function signals(u) {
  const points = u.doc.points;
  const side = stack(el("h2","Signals"));
  side.classList.add("point-list");
  const body = stack();
  if (!points.length) {
    body.append(empty("Inventory only. Import a point map and samples to inspect recorded state."));
  } else {
    for (const p of points) {
      const signal = u.signal(p.id);
      const pick = button([el("b",p.name),el("small",p.asset+" · "+title(signal.state))],
        ()=>u.openSignal(p.id), "pick");
      pick.setAttribute("aria-pressed",String(u.pointKey===p.id));
      side.append(pick);
    }
    const p = u.point(u.pointKey);
    const src = u.asset(p.via);
    const port = src.ports.find(v=>v.id===p.port);
    const s = u.signal(p.id);
    body.append(row(vessel(p.name,src.name+" · "+port.protocol+" "+port.version),
      button("View asset",()=>u.select(p.asset),"outline")),
      hint("File only · "+u.catalog.codecs[p.codec].fragment+" · "+p.codec),
      hint("Clock "+port.clock+" · "+(port.uncertainty_ms==null ? "No error bound" :
        "Error bound "+fmt(port.uncertainty_ms)+" ms")+" · Lifetime "+fmt(p.ttl_ms/1000)+" s · "+title(s.state)));
    if (u.doc.lane==="observed-export" && port.uncertainty_ms==null) {
      body.append(warning("Missing clock evidence. Readings cannot raise or clear alarms."));
    } else if (u.doc.lane==="observed-export" && port.uncertainty_ms===0) {
      body.append(warning("This file assumes an exact clock. Reimport with a verified error bound before relying on time comparisons."));
    }
    if (p.codec==="register-block/v1") {
      body.append(hint("Selected register "+(p.map.register+p.map.offset)+" · Zero-based start "+
        p.map.register+" · Offset "+p.map.offset+" of "+p.map.count+" words"));
    } else if (p.codec==="serial-group/v1") {
      body.append(hint("Selected object "+p.map.object+" · Ordered addresses "+p.map.layout.join(", ")+
        " · Quality applies to this object only"));
    }
    if (u.doc.series) body.append(hint(u.doc.series.windows.length+
      " consecutive exports · See Audit for cutoffs and source receipts."));
    if (p.alarm) body.append(row(el("span","Review at "+format(p.alarm.high_milli,p.unit)),
      el("span","Reset at "+format(p.alarm.reset_milli,p.unit))));
    if (u.doc.lane==="simulated") {
      if (u.view.record.steps.length) {
        body.append(hint("Decisions are recorded. Export this record and use a new simulation to change its inputs."));
      } else {
        const controls=actions(button(p.alarm?"Edit thresholds":"Set thresholds",()=>u.thresholds(p),"outline"));
        if (["conflict","out-of-order","sequence-gap","clock-ahead"].includes(s.state)) {
          body.append(hint("This sequence is held. Reconcile the source and start a new window."));
        } else if (["loop/v1","contact/v1"].includes(p.codec)) {
          controls.append(button("Simulate event",()=>u.advance(p),"outline"));
        }
        body.append(controls);
      }
    }
    if (u.report.timeline.length) body.append(playback(u));
    body.append(table("Signal readings",["Sequence","Source UTC","Receipt UTC","Reading","Quality","Detail"],
      s.history.map(r=>[r.seq,time(r.at),time(r.received),format(r.milli,p.unit),title(r.quality),title(r.detail)])));
    if (s.transitions.length) body.append(el("h3","Alarm history"),
      table("Alarm history",["Sequence","Time","State","Reading"],
        s.transitions.map(r=>[r.seq,time(r.at),title(r.state),format(r.milli,p.unit)])));
    body.append(details("Point binding and declared interface",json({point:p,port})));
  }
  panel(side,body);
}

function photo(frame) {
  const canvas = el("canvas");
  canvas.width=frame.width;
  canvas.height=frame.height;
  canvas.setAttribute("role","img");
  canvas.setAttribute("aria-label","Synthetic thermal photograph with relative intensity only.");
  const ctx=canvas.getContext("2d");
  const palette = [[18,3,92],[59,10,144],[118,6,167],[184,29,147],[239,76,79],
    [255,140,7],[255,205,4],[255,245,12]];
  for (let i=0; i<frame.width*frame.height; i++) {
    const x = Number.parseInt(frame.data.slice(i*2,i*2+2),16)*(palette.length-1)/255;
    const k = Math.min(Math.floor(x),palette.length-2);
    const channels=palette[k].map((c,j)=>Math.round(c+(palette[k+1][j]-c)*(x-k)));
    ctx.fillStyle="rgb("+channels.join(",")+")";
    ctx.fillRect(i%frame.width,Math.floor(i/frame.width),1,1);
  }
  const download = button("Download frame",()=>{
    const link = el("a");
    link.download="synthetic-"+frame.sha256.slice(0,12)+".png";
    link.href=canvas.toDataURL("image/png");
    link.click();
  },"outline");
  return stack(el("h3","Thermal photograph"),canvas,
    hint("Simulated frame · 32 × 20 · Relative intensity"),download);
}

const check = (ok,text) => el("div",[icon(ok?"check":"warning"),text],ok?"ok":"blocked");
export function fleet(u) {
  const policy = u.doc.inspection;
  const side = stack(el("h2","Inspection fleet"));
  side.classList.add("fleet-list");
  const body = stack();
  body.classList.add("fleet-detail");
  if (!policy) {
    body.append(empty("No inspection profile on this site. No vehicles can be scheduled."));
    return panel(side,body);
  }
  const roster = el("div");
  for (const vehicle of policy.fleet) {
    const a = u.asset(vehicle.robot);
    const battery = u.signal(vehicle.charge);
    const power = battery.usable ? battery.latest.milli - (u.report.spent_milli[a.id]||0) : null;
    const pick = button([icon(symbol(a.kind)),el("span",[el("b",a.name),
      el("small",name(a.kind)+" · "+format(power,"%"))],"labels")],()=>u.choose(a.id),"asset");
    pick.setAttribute("aria-pressed",String(a.id===u.robot));
    roster.append(pick);
  }
  side.append(roster);
  const robot = u.asset(u.robot);
  const jobs = u.report.jobs.filter(j=>j.robot===u.robot);
  const job = jobs.find(j=>j.id===u.job) || jobs.at(-1);
  const cond = policy.conditions;
  const gates = [
    [robot.commissioned,"Commissioned"], [cond.link,"Link available"],[cond.zone_clear,"Zone clear"],
    ...(robot.kind==="drone"?[[cond.weather,"Weather permitted"]]:[]),
    [cond.local_release,"Local release"], [cond.camera_ready,"Camera ready"], [cond.dock_ready,"Dock ready"]
  ];
  const elapsed = u.doc.now-policy.checked_at;
  if (elapsed<0 || elapsed>=policy.ttl_ms) gates.push([false,"Conditions expired"]);
  if (job) gates.push([true,"Operator confirmed in record"]);
  side.append(el("h3","Site conditions"),el("div",gates.map(([v,k])=>check(v,k)),"conditions"));
  const p = u.point(job?.point || u.report.proposals[0]?.point);
  const target = p ? u.asset(p.asset) : null;
  body.append(row(vessel(target?.name || robot.name, robot.name+"  ·  Simulation only"),
    ...(p?[button(job ? "New rehearsal" : "Review options",()=>u.openOrder(p.id),"outline")]:[])));
  if (!job) {
    body.append(empty("No mission recorded for this robot. Inspect an active alarm to review eligibility."));
  } else {
    const trace = el("div", job.steps.map((step,i)=>check(job.state!=="held" || i<2,title(step))),"sequence");
    body.append(el("div",[stack(el("h3","Inspection sequence"),trace),
      job.photo ? photo(job.photo) : empty("No frame captured.")],"mission"));
    if (job.state==="review") body.append(row(el("b","Evidence recorded. A person must review the finding."),
      button("Review finding",()=>u.review(job),"primary")));
    else if (job.state==="held") body.append(warning("Outcome uncertain. Robot and dock held. No automatic retry."));
    else body.append(el("b", job.state==="reviewed" ? "Reviewed · "+title(job.remediation.next) :
      "Referred for independent review."));
    if (job.remediation) body.append(hint("Hypothetical temperature "+format(job.remediation.projected_milli,"C")+
      ". No change to the source signal or alarm."));
    const test=job.remediation;
    if (test?.trace) body.append(el("h3","Cooling rehearsal"),
      hint(title(test.outcome)+" · "+fmt(test.used_ws/3600)+" Wh auxiliary energy · "+test.source),
      table("Cooling response",["Time","Without cooling","Projected","Auxiliary","Used"],
        test.trace.map(v=>[v.seconds+" s",format(v.without_response_milli,"C"),
          format(v.projected_milli,"C"),fmt(v.auxiliary_w)+" W",fmt(v.used_ws/3600)+" Wh"])));
    if (jobs.length>1) body.append(details("Inspection history",actions(...jobs.map((j,i)=>
      button("Run "+(i+1)+" · "+title(j.state),()=>u.choose(robot.id,j.id),"outline")))));
  }
  panel(side,body,job?.photo?[details("Image provenance",digest(job.photo.sha256),
    hint("Source sample"),digest(job.photo.sample_sha256))]:[]);
}

function review(u,open=false) {
  const handoff=u.report.review;
  const {groups,review_assets,assets,ports,bound_ports}=handoff.summary;
  const list=el("div");
  function show(key) {
    const group=groups.find(g=>g.rule===key);
    const rows=group.findings.map(f=>[
      button(u.asset(f.asset).name,()=>{u.filter="";u.select(f.asset);},"outline","Review "+u.asset(f.asset).name),
      u.asset(f.asset).owner, f.refs.map(ref=>u.point(ref) && ["active-alarm","unavailable-signal"].includes(key)?
        u.point(ref).name+" · "+title(u.signal(ref).state):ref).join(", ")]);
    const data=table("Review items",["Asset","Owner","Evidence references"],rows);
    mobileRows(data.querySelector("table"));
    list.replaceChildren(hint(group.guidance),data);
  }
  const panel=details("Site review · "+review_assets+" of "+assets+" assets flagged",
    hint(bound_ports+" of "+ports+" ports have point maps. File coverage does not establish equipment health."),
    hint("These rules help organize evidence. The site owner determines priority. No actions are scheduled."));
  if (groups.length) {
    const names=Object.fromEntries(groups.map(g=>[g.rule,title(g.rule)+" ("+g.findings.length+")"]));
    panel.append(el("label",["Review reason",select(names,groups[0].rule,show,"Review reason")]),list);
    show(groups[0].rule);
  } else panel.append(hint("No matches to review rules. Check inventory completeness independently."));
  panel.append(button("Download review",()=>saveFile("hardware-review.json",JSON.stringify(handoff)),"outline"),
    hint("Verify against the full replay. Asset aliases and ownership can still be sensitive."));
  panel.open=open;
  return panel;
}

export function audit(u) {
  const r=u.report;
  const side = stack(el("h2","Evidence"),hint(title(r.lane)),el("h3","Site receipt"),
    digest(r.site_sha256),el("h3","Record head"),digest(r.head),el("h3","Report receipt"),
    digest(u.view.report_sha256),button("Download report",u.download,"outline"),
    button("Compare configuration",u.compare,"outline"));
  if (u.doc.source_sha256) side.append(el("h3","Source receipt"),digest(u.doc.source_sha256));
  const comparison=el("div");
  comparison.id="comparison";
  const evidence=[];
  if (u.doc.series) {
    const index=u.doc.series;
    evidence.push(el("h2","Export windows"),hint(index.format+" · Times are inclusive receipt cutoffs."),
      table("Export windows",["File","Through UTC","Events","Receipt prefix"],
        index.windows.map((w,i)=>[i+1,time(w.through),w.events,w.source_sha256.slice(0,12)])),
      details("Full export receipts",json(index)));
  }
  const body = stack(...evidence,review(u,true),comparison,el("h2","Decision history"),
    hint("Decisions in an imported file are assertions. Compare receipts with a trusted workspace audit."),
    r.audit.length ? table("Decisions",["Key","Action","Role","Outcome","Head"],
      r.audit.map(a=>[a.key,title(a.kind),a.role,title(a.outcome),a.head.slice(0,12)])) :
      hint("No decisions recorded."), el("h3","Sample receipts"),
    r.receipts.length ? table("Sample receipts",["Point","Sequence","Arrival status","Receipt"],
      r.receipts.map(s=>[s.point,s.seq,title(s.status),s.sample_sha256.slice(0,16)])) :
      hint("No signals imported."), details("Full decision record",json(u.view.record.steps),json(r.audit)));
  panel(side,body);
}
