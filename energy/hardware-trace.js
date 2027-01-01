// Recorded microseconds stay separate from ordinary point clocks and from the simulation.
import { actions, button, details, el, fmt, hint, svg, table } from "./energy-ui.js";

function utc(us) {
  const date=new Date(Math.floor(us/1000)).toISOString().slice(0,-1);
  return date+String(us%1000).padStart(3,"0")+"Z";
}

function reading(c,i) {
  const v=c.values_milli[i];
  if (v==null) return "Missing";
  return c.unit==="state" ? String(v/1000) : fmt(v/1000)+" "+c.unit;
}

function summary(c) {
  if (c.unit==="state") return "Normal "+c.normal+" · Changes "+c.transitions.length;
  return (c.side==="P"?"Primary":"Secondary")+" · "+
    (c.missing?"Gaps "+c.missing+" · RMS withheld":"RMS "+fmt(c.rms_milli/1000)+" "+c.unit);
}

function strip(c,clock,trigger,move) {
  const end=clock.at(-1), values=c.values_milli, binary=c.unit==="state";
  const lo=binary?0:c.min_milli, hi=binary?1000:c.max_milli;
  const x=t=>t/end*800;
  const y=v=>lo===hi ? 50 : 91-(v-lo)/(hi-lo)*82;
  const box=el("div",[],"waveform");
  const graph=svg("svg",{viewBox:"0 0 800 100",preserveAspectRatio:"none","aria-hidden":true},box);
  for (const h of [9,50,91]) svg("line",{x1:0,y1:h,x2:800,y2:h,class:"gridline"},graph);
  for (const v of [200,400,600]) svg("line",{x1:v,y1:0,x2:v,y2:100,class:"gridline"},graph);
  let path="",previous;
  for (const [i,v] of values.entries()) {
    const at=x(clock[i]);
    if (v==null) {
      svg("line",{x1:at,x2:at,y1:0,y2:100,class:"gap"},graph);
    } else {
      if (previous==null) path+="M"+at+" "+y(v)+" ";
      else if (binary) path+="H"+at+" V"+y(v)+" ";
      else path+="L"+at+" "+y(v)+" ";
      if (previous==null && values[i+1]==null) {
        svg("line",{x1:at,x2:at,y1:y(v)-2,y2:y(v)+2,class:"trace"},graph);
      }
    }
    previous=v;
  }
  if (path) svg("path",{d:path,class:"trace"},graph);
  svg("line",{x1:x(trigger),x2:x(trigger),y1:0,y2:100,class:"threshold"},graph);
  const cursor=svg("line",{y1:0,y2:100,class:"needle"},graph);
  graph.onclick=e=>{
    const bounds=graph.getBoundingClientRect();
    move((e.clientX-bounds.left)*end/bounds.width);
  };
  const value=el("strong");
  const heading=el("div",[el("b",c.id),value,hint(summary(c))],"wave-label");
  const range=lo==null?"No data":lo===hi?"Constant "+fmt(lo/1000):
    fmt(hi/1000)+" / "+fmt(lo/1000);
  return {box:el("section",[heading,el("div",[box,hint("High / low · "+range+" "+c.unit)])],"channel"),
    update(i) {
      value.textContent=reading(c,i);
      cursor.setAttribute("x1",x(clock[i]));
      cursor.setAttribute("x2",x(clock[i]));
    }};
}

function landmarks(d,side,choose) {
  const entries=[];
  for (const c of d.channels) {
    if (c.transitions) {
      for (const seq of c.transitions) entries.push({i:seq-1,name:c.id+" changed to "+reading(c,seq-1)});
    } else {
      for (const [i,v] of c.values_milli.entries()) {
        if (v===null && c.values_milli[i-1]!==null) entries.push({i,name:c.id+" gap"});
      }
    }
  }
  const heading=el("h3","Review points");
  const review=el("section",[heading,hint(d.station+" · "+d.channels.length+" channels"),
    hint(utc(d.start_us)+" start"),hint("Clock offset "+d.utc_offset)],"landmarks");
  if (entries.length) {
    const nav=el("div",[],"marks");
    for (const entry of entries.sort((a,b)=>a.i-b.i)) {
      const delta=d.offsets_us[entry.i];
      nav.append(button([el("b",entry.name),el("small","Sample "+(entry.i+1)+" · "+fmt(delta)+" µs")],
        ()=>choose(entry.i),"pick"));
    }
    review.append(nav);
  } else review.append(hint("No contact changes or gaps in this excerpt."));
  review.append(hint("Review the original recorder files before drawing conclusions."));
  side.append(review);
}

export function disturbance(d,side) {
  const times=d.offsets_us;
  const trigger=d.trigger_us-d.start_us;
  const slider=el("input");
  Object.assign(slider,{type:"range",min:"1",max:String(times.length),step:"1"});
  slider.setAttribute("aria-label","Recorded sample");
  const current=el("b"), at=el("small");
  const back=button("Previous sample",()=>choose(index-1),"outline");
  const ahead=button("Next sample",()=>choose(index+1),"outline");
  const mark=button("Nearest trigger",()=>move(trigger),"outline");
  const channels=d.channels.map(c=>strip(c,times,trigger,move));
  let index;
  function choose(i) {
    index=i;
    slider.value=String(i+1);
    const delta=times[i]-trigger;
    current.textContent="Sample "+(i+1)+" of "+times.length+" · "+
      (delta===0?"At trigger":fmt(Math.abs(delta))+" µs "+(delta<0?"before":"after")+" trigger");
    at.textContent=utc(d.start_us+times[i]);
    slider.setAttribute("aria-valuetext",current.textContent+" · "+
      d.channels.map(c=>c.id+" "+reading(c,i)).join(", "));
    back.disabled=i===0;
    ahead.disabled=i===times.length-1;
    channels.forEach(c=>c.update(i));
  }
  function move(us) {
    choose(times.reduce((best,t,i)=>Math.abs(t-us)<Math.abs(times[best]-us)?i:best,0));
  }
  slider.oninput=()=>choose(Number(slider.value)-1);
  move(trigger);
  landmarks(d,side,i=>{
    choose(i);
    slider.focus({preventScroll:true});
    if (innerWidth<=960) current.scrollIntoView({block:"start"});
  });
  const samples=table("Recorder samples",["Sample","From start (µs)",...d.channels.map(c=>c.id)],
    times.map((t,i)=>[String(i+1),fmt(t),...d.channels.map(c=>reading(c,i))]));
  const scale=table("Analog conversion",["Channel","Phase","Circuit","Factor","Offset","Ratio","Side"],
    d.channels.filter(c=>c.unit!=="state").map(c=>[c.id,c.phase||"—",c.circuit||"—",c.multiplier,
      c.offset,c.primary+" / "+c.secondary,c.side==="P"?"Primary":"Secondary"]));
  return el("div",[
    el("h3","Disturbance recording"),
    hint(d.profile+" · "+fmt(d.samples_per_second)+" samples/s · "+d.frequency_hz+" Hz nominal"),
    el("div",[current,at],"spread"),slider,actions(back,mark,ahead),
    hint("Blue cursor · Dashed trigger at "+utc(d.trigger_us)+" · "+
      (d.clock_error_us==null?"Unknown clock error":"Declared ±"+fmt(d.clock_error_us)+" µs")),
    ...channels.map(c=>c.box),
    hint("Window "+fmt(times.at(-1))+" µs. Each channel has its own scale. Shaded gaps remain missing. "+
      "RMS uses the entire normalized window. The trigger alone cannot explain a cause."),
    details("Samples and conversion",hint("Start "+utc(d.start_us)+" · Recorder offset "+d.utc_offset+
      ". Each timestamp is relative to the first sample. Ratios are informational."),scale,samples,
      el("code",d.source_sha256,"digest"))
  ],"recording stack");
}
