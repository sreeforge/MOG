import {$,el,text,button,checkbox,fillSelect,p,value} from "./twin-ui.js";
import {svg,icon} from "./twin-icons.js";
import {planSite} from "./twin-plan.js";

const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
const parts={
  transformer:[16,19,8], "distribution-transformer":[16,19,8], "solar-array":[41,48,3.4],
  bus:[74,48,9], tower:[8,8,19], "data-hall":[39,29,12.6], warehouse:[32,20,10],
  "robotic-service-truck":[5,10,4], "drone-pad":[20,20,.5], heliport:[26,26,.5], runway:[64,14,.5],
  helicopter:[14,19,6], "fixed-wing-aircraft":[22,18,5], "service-bay":[11,8,5],
  "generator-set":[9,6,4.5], "automated-storage":[9,15,6.94], conveyor:[12,3.3,2.95],
  hangar:[37,28,14], "loading-bay":[3,6,4.8], rack:[9,16,6], chiller:[8,8,4.4], ups:[4.5,4,4.9],
  "software-service":[3.2,2,6.1], "transfer-switch":[5,5,5.6], "fuel-tank":[5,6,4.3],
};
function describe(u) {
  const positions=u.facility.survey.positions;
  const locations=new Map(Object.entries(positions).map(([id,[e,n,h]])=>[id,[e/1000,h/1000,-n/1000]]));
  const kind=new Map(u.doc.assets.map(a=>[a.id,a.kind]));
  const theme=u.report.illustration;
  const room=new Map();
  if(theme) for(const ids of [["HALL","RACK","HOST","PDU","UPS","CHILL","MOG","LAN"],
                            ["WORKS","AMR","AGV","STORE","BELT","LOAD"]]) {
    for (const id of ids) if(locations.has(id)) room.set(id,ids[0]);
  }
  const detail=theme?null:new Set([...locations.keys()].slice(0,8));
  const size=id=>(!detail || detail.has(id)) && Object.hasOwn(parts,kind.get(id))?parts[kind.get(id)]:[4,4,3];
  const pts=[...locations.values()];
  const bounds=[0,1,2].map(j=>{
    const coords=pts.length?pts.map(v=>v[j]):[0];
    return [Math.min(...coords),Math.max(...coords)];
  });
  return {locations,kind,theme,size,room,links:u.doc.links,bounds,floor:bounds[1][0]};
}
function frame(data,mode,w,h,detail) {
  const ratio=w/h;
  if (detail) {
    const width=detail==="WORKS"?46:56;
    const [x,y,z]=data.locations.get(detail);
    return [[x,y+1.6,z],Math.max(width,width*.76*ratio)];
  }
  if (data.theme && mode==="3d") {
    if(data.theme==="aviation") return [[10,0,6],Math.max(210,164*ratio)];
    if(data.theme==="station") return [[-20,0,-22],Math.max(135,101*ratio)];
    return [[0,0,-9],Math.max(146,118*ratio)];
  }
  const center=data.bounds.map(([a,b])=>(a+b)/2);
  const [x,y,z]=data.bounds.map(([a,b])=>(b-a));
  const diag=Math.hypot(x,y,z);
  const min=mode==="plan"?Math.max(x+54,(z+65)*ratio):Math.max(diag+48,(diag+48)*ratio);
  return [center,Math.max(min,65)];
}
function leader(x,y,tx,ty,color) {
  const line=svg("path",{d:"M"+x+" "+y+"L"+tx+" "+ty,fill:"none",stroke:color,
    "stroke-width":1.8});
  $("leaders").append(line,svg("circle",{"data-anchor":"",cx:x,cy:y,r:4.6,fill:color,stroke:"#142336","stroke-width":1}));
}
function labelCandidates(u,data,current,detail,mission) {
  const priorities=["transformer","warehouse","data-hall","solar-array","heliport","runway","service-bay"];
  const rest=[...data.locations.keys()].sort((a,b)=>{
    const rank=x=>priorities.indexOf(data.kind.get(x))<0?100:priorities.indexOf(data.kind.get(x));
    return rank(a)-rank(b);
  });
  const inside=detail==="HALL"?["MOG","CHILL","UPS"]:["AMR","AGV","STORE"];
  const profile=mission && u.facility.operations?.profiles.find(p=>p.id===mission.profile);
  const candidates=profile?[current,mission.vehicle,mission.target,profile.base]:[current,...(detail?inside:rest)];
  const ids=[...new Set(candidates)].filter(k=>data.locations.has(k) && k!==detail);
  return ids.slice(0,3).map(id=>{
    const a=u.asset(id),s=u.state(id);
    const alarm=s.alarm_points[0];
    const r=u.signal(alarm);
    const reading=r?.usable?value(r.latest.milli,u.point(alarm).unit):"Alarm";
    const label=id===current?(alarm?id+"   "+reading:id+"   "+a.name):
      data.kind.get(id)==="automated-storage"?"AS/RS":a.name;
    return {id,label,hot:!!alarm,active:id===current};
  });
}
function annotate(u,v,data,project,select) {
  const scale=clamp(v.width/950,.61,1.25), overlay=$("leaders"),tags=$("tags");
  const layers=v.layers, top=v.width<=550?72:92;
  // Reserve the actual tools, including the return button in a cutaway.
  // Map-relative rectangles also work when the workspace is scrolled.
  const blocked=[];
  if(layers.labels) {
    const origin=tags.getBoundingClientRect();
    for(const id of ["map-title","map-tools","map-foot","zoom","campus","unplaced","fallback"]) {
      const r=$(id).getBoundingClientRect();
      if(r.width && r.height) blocked.push([r.left-origin.left,r.top-origin.top,r.right-origin.left,r.bottom-origin.top]);
    }
  }
  overlay.replaceChildren();
  const recent=new Set();
  if (v.mission && layers.motion) {
    const job=v.mission;
    if (job.state==="held") {
      const held=new Set(job.held_resources.map(id=>layers.inside?id:data.room.get(id)||id));
      for(const hit of v.hits) if(held.has(hit.id)) {
        overlay.append(svg("circle",{cx:hit.x,cy:hit.y,r:12,stroke:"#ffc039","stroke-width":3,
          fill:"#df8b13","fill-opacity":.29,"data-held":hit.id}));
      }
    } else if (job.id && data.locations.has(job.vehicle) && data.locations.has(job.target)) {
      const pos=id=>data.locations.get(id).map((q,i)=>q+(i===1 && v.mode==="3d"?data.size(id)[2]:0));
      const [x,y]=project(pos(job.vehicle)),[a,b]=project(pos(job.target));
      const ctrl=(x+a)/2+" "+(Math.min(y,b)-60*scale);
      overlay.append(svg("path",{d:"M"+x+" "+y+"Q"+ctrl+" "+a+" "+b,fill:"none",
        stroke:"#06efdb","stroke-width":3,"stroke-dasharray":"7 7","stroke-linecap":"round"}));
    }
  }
  if(v.impact?.length) {
    // Collapse enclosed affected assets onto their building when the roof is on.
    const displayed=new Set(v.impact.map(id=>layers.inside?id:data.room.get(id)||id));
    for(const hit of v.hits) if(displayed.has(hit.id)) {
      const {x,y}=hit;
      overlay.append(svg("circle",{cx:x,cy:y,r:13,stroke:"#ffbe28","stroke-width":3,
        fill:"#d97611","fill-opacity":.31,"data-affected":hit.id}),
        svg("circle",{cx:x,cy:y,r:5.5,fill:"#ffc43a",stroke:"#151522","stroke-width":2}));
    }
  }
  if(layers.points) for(const hit of v.hits) overlay.append(svg("circle",{cx:hit.x,cy:hit.y,r:4,
    fill:"#3efce9",stroke:"#021318","stroke-width":1.4}));
  // Reserve every candidate marker before placing any of their labels.
  const anchors=[];
  if(layers.labels) for(const obj of labelCandidates(u,data,v.focus,v.detail,v.mission)) {
    const hit=v.hits.find(h=>h.id===obj.id);
    if (!hit || hit.x<0 || hit.y<top*.65 || hit.x>v.width || hit.y>v.height) continue;
    anchors.push({obj,x:hit.x,y:hit.y});
    blocked.push([hit.x-5,hit.y-5,hit.x+5,hit.y+5]);
  }
  for(const {obj,x,y} of anchors) {
    let b=[...tags.children].find(t=>t.dataset.key===obj.id);
    if (!b) {
      b=button(obj.label,()=>select(obj.id));
      b.dataset.key=obj.id;
      tags.append(b);
    }
    b.className=(obj.active?"chosen ":"")+(obj.hot?"warning":"");
    b.textContent=obj.label;b.setAttribute("aria-label","Inspect "+u.asset(obj.id).name);
    const bw=b.offsetWidth,bh=b.offsetHeight;
    const right=x>v.width*.76 || data.kind.get(obj.id)==="solar-array";
    const dx=(right?-1:1)*(obj.active?27:18)*scale,dy=(obj.active?90:54)*scale;
    const idealX=clamp(x+dx-(data.kind.get(obj.id)==="solar-array"?bw*.55:0),8,v.width-bw-9),idealY=y-dy-bh;
    const candidates=[[idealX,idealY],[x-bw-24*scale,idealY],[x+dx,y+26*scale],
      [x-bw/2,y-bh-13],[x-bw/2,y+26*scale],[x-bw-12,y+28],[x-bw-12,y-bh/2],[x+12,y-bh/2],
      [idealX,y+bh+32],[idealX,y-2*bh-32],[idealX,top]];
    let point=null;
    for(const [px,py] of candidates) {
      if(px<6 || py<top || px+bw>v.width-6 || py+bh>v.height-38) continue;
      if(blocked.some(([a,c,d,e])=>px<d+5 && px+bw>a-5 && py<e+6 && py+bh>c-6)) continue;
      point=[px,py];break;
    }
    if (!point) continue;
    const [left,up]=point;
    b.style.transform="translate("+Math.round(left)+"px,"+Math.round(up)+"px)";
    blocked.push([left,up,left+bw,up+bh]);
    recent.add(b);
    leader(x,y,clamp(x,left+7,left+bw-7),clamp(y,up,up+bh),obj.hot?"#ffbc21":obj.active?"#17f2df":"#e1edff");
  }
  for (const b of [...tags.children]) if(!recent.has(b)) b.remove();
}

export function siteMap(select) {
  const plot=$("plot");
  const v={width:0,height:0,mode:"3d",yaw:.668,pitch:.56,center:[0,0,0],span:146,zoom:1,
           focus:null,hits:[],pan:[0,0,0],layers:{labels:true,power:true,terrain:true,points:false,motion:true}};
  let current, ui, data, generation=0, ticket=0, drag=null, cap=false;
  function render() {
    ticket=0;
    if (!data || !current || !plot.clientWidth || !plot.clientHeight) return;
    const width=v.width=plot.clientWidth,height=v.height=plot.clientHeight;
    const [mid,span]=frame(data,v.mode,width,height,v.detail);
    v.span=span/v.zoom;v.center=mid.map((n,i)=>n+v.pan[i]);
    let project;
    try {
      project=current.draw(v);
    } catch {
      if(v.mode==="3d") {
        cap=true;view("plan");
      } else {
        dispose();
        $("tags").replaceChildren();$("leaders").replaceChildren();
        $("fallback").textContent="Map unavailable · Use Assets";
        $("fallback").hidden=false;
      }
      return;
    }
    v.hits=[...data.locations.entries()].filter(([id])=>!data.room.has(id) || id===data.room.get(id)
        || v.layers.inside).map(([id,pos])=>{
      const [a,b,c]=data.size(id);
      const h=v.layers.inside && id===data.room.get(id)?1:c;
      const [x,y,d]=project([pos[0],pos[1]+(v.mode==="3d"?h:0),pos[2]]);
      return {x,y,d,id,r:clamp(Math.max(a,b)*width/v.span*.4,11,94)};
    });
    // North is a projected direction. Pitch foreshortens its vertical component.
    const north=project([v.center[0],v.center[1],v.center[2]-1]);
    const angle=Math.atan2(north[0]-width/2,height/2-north[1]);
    $("north").querySelector("svg").style.transform="rotate("+angle+"rad)";
    const ideal=(width>620?110:65)*v.span/width;
    const base=10**Math.floor(Math.log10(ideal));
    const metres=base*([1,2,3,5,10].find(n=>n*base>=ideal*.78)||1);
    $("scale").style.width=Math.round(metres*width/v.span)+"px";
    $("scale").textContent=Number(metres.toPrecision(4))+" m";
    plot.dataset.mode=v.mode;
    plot.dataset.inside=String(v.layers.inside);
    $("campus").hidden=!v.detail;
    annotate(ui,v,data,project,select);
    $("closer").disabled=v.zoom>=5;$("farther").disabled=v.zoom<=.48;
  }
  function schedule() {if (!ticket) ticket=requestAnimationFrame(render);}
  function reset(detail=null) {
    v.detail=typeof detail==="string"?detail:null;
    v.zoom=1;v.yaw=v.detail ? .41 : .668;v.pitch=v.detail ? .77 : .56;v.pan=[0,0,0];schedule();
  }
  function interior(id) {
    if (!data?.room.has(id)) return;
    v.layers.inside=true;
    reset(data.room.get(id));
  }
  function zoom(r) {v.zoom=clamp(v.zoom*r,.48,5);schedule();}
  function dispose() {
    generation++;current?.destroy();current=null;drag=null;
    plot.replaceChildren();delete plot.dataset.mode;
  }
  async function view(mode) {
    dispose();
    const n=generation;
    v.mode=mode;
    v.hits=[];
    $("tags").replaceChildren();$("leaders").replaceChildren();
    fillSelect($("model"),mode==="3d");fillSelect($("plan"),mode==="plan");
    $("fallback").hidden=!cap;
    const canvas=el("canvas");
    canvas.setAttribute("aria-hidden","true");
    plot.append(canvas);
    if(mode==="3d") {
      try {
        const {threeSite}=await import("./twin-scene.js");
        if(n!==generation) return;
        canvas.addEventListener("webglcontextlost",()=>{
          if(n!==generation) return;
          cap=true;view("plan");
        },{once:true});
        current=threeSite(canvas,data);
        render();
      } catch {
        if(n!==generation)return;
        cap=true;view("plan");
      }
    } else {
      current=planSite(canvas,data);
      if(cap) $("fallback").textContent="3D unavailable · Plan view";
      schedule();
    }
  }
  function pan(dx,dy) {
    const t=v.mode==="plan"?0:v.yaw, px=v.span/v.width;
    const c=Math.cos(t),s=Math.sin(t);
    const z=dy/(v.mode==="3d"?Math.sin(v.pitch):1);
    v.pan[0]=clamp(v.pan[0]-(c*dx+s*z)*px,-4500,4500);
    v.pan[2]=clamp(v.pan[2]-(-s*dx+c*z)*px,-4500,4500);
    schedule();
  }
  function turn(dx,dy) {v.yaw-=dx*.008;v.pitch=clamp(v.pitch+dy*.004,.22,1.32);schedule();}
  plot.onpointerdown=e=>{
    if(!e.isPrimary || e.button!==0) return;
    plot.setPointerCapture(e.pointerId);
    drag={x:e.clientX,y:e.clientY,dist:0,move:e.shiftKey || v.mode==="plan"};
  };
  plot.onpointermove=e=>{
    if(!drag || !e.isPrimary)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    Object.assign(drag,{x:e.clientX,y:e.clientY,dist:drag.dist+Math.abs(dx)+Math.abs(dy)});
    if(drag.dist>4) (drag.move?pan:turn)(dx,dy);
  };
  plot.onpointerup=e=>{
    if(!drag || !e.isPrimary) return;
    const tap=drag.dist<=4;drag=null;
    if(!tap) return;
    const box=plot.getBoundingClientRect();
    const hits=v.hits.map(m=>[m,Math.hypot(e.clientX-box.x-m.x,e.clientY-box.y-m.y)])
      .filter(([m,d])=>d<m.r).sort((a,b)=>a[1]-b[1]);
    if (hits[0]) select(hits[0][0].id);
  };
  plot.onlostpointercapture=()=>{drag=null;};
  plot.onwheel=e=>{
    if(e.ctrlKey || e.metaKey || !current) return;
    e.preventDefault();zoom(Math.exp(-clamp(e.deltaY,-120,120)*.002));
  };
  plot.onkeydown=e=>{
    const direction={ArrowLeft:[-20,0],ArrowRight:[20,0],ArrowUp:[0,20],ArrowDown:[0,-20]};
    if(Object.hasOwn(direction,e.key)) (e.shiftKey || v.mode==="plan"?pan:turn)(...direction[e.key]);
    else if(e.key==="+" || e.key==="=") zoom(1.24);
    else if(e.key==="-") zoom(1/1.24);
    else if(e.key==="Home") reset();
    else return;
    e.preventDefault();
  };
  for(const [key,glyph,action] of [["closer","plus",()=>zoom(1.25)],["farther","minus",()=>zoom(.8)],["fit","fit",reset]]) {
    $(key).append(icon(glyph));$(key).onclick=action;
  }
  $("north").onclick=()=>{v.yaw=0;schedule();};
  $("plan").onclick=()=>{if(v.mode!=="plan"){reset();view("plan");}};
  $("model").onclick=()=>{if(v.mode!=="3d"){cap=false;reset();view("3d");}};
  $("layers").append(icon("assets"),text("Layers"));
  $("layers").onclick=()=>{
    const cutaway=data.room.size?{inside:"Show interiors"}:{};
    const toggles=Object.entries({...cutaway,labels:"Asset labels",power:"Power links",terrain:"Illustrative contours",
      points:"All mapped positions",motion:"Mission links and holds"}).map(([key,copy])=>{
        const [label,box]=checkbox(copy,v.layers[key]);
        box.onchange=()=>{
          v.layers[key]=box.checked;
          if(key==="inside" && !box.checked) {
            if(v.detail) reset();
            if(data.room.has(v.focus) && data.room.get(v.focus)!==v.focus) select(data.room.get(v.focus));
          }
          schedule();
        };
        return label;
      });
    ui.dialog("Layers",...toggles,p("Drag to turn. Shift-drag to pan. Zoom with + and −. Home fits the site."),
      p("Symbols are illustrative. Routes and terrain are unsurveyed. Scale applies across the view center."),
      button("Done",ui.close,"primary",null,"check"));
  };
  $("campus").onclick=()=>reset();
  new ResizeObserver(schedule).observe(plot);
  return {
    room:id=>data?.room.get(id),interior,
    interval(row) {v.impact=row?.impacted || null;schedule();},
    load(u,preserve) {
      ui=u;
      const changed=!data || !preserve;
      if(changed) {
        data=describe(u);
        v.layers.inside=data.theme==="warehouse" || data.theme==="compute";
        $("unplaced").hidden=!!data.locations.size;
      }
      $("coordinates").replaceChildren(icon("grid"),u.facility.survey.origin?"WGS 84":"Local grid");
      if(changed) {
        $("campus").hidden=true;
        reset();
        view(!data.locations.size || cap?"plan":v.mode);
      }
      schedule();
    },
    select(id,mission) {
      if (!data) return;
      if(mission) id=mission.task==="inspect"?mission.target:mission.vehicle;
      const room=data.room.get(id);
      if (v.detail && v.detail!==room) reset();
      if (room && room!==id && id!==v.focus) interior(id);
      v.focus=id;v.mission=mission;v.warning=!!ui.state(id)?.alarm_points.length;
      schedule();
    },
    clear() {
      dispose();ui=null;data=null;v.hits=[];v.focus=null;v.mission=null;v.impact=null;
      if(ticket) cancelAnimationFrame(ticket);ticket=0;
    }
  };
}
