import {Parts,seed,tau} from "./twin-geometry.js";
import * as asset from "./twin-machines.js";

const fog=0x77889c, rim=0xa9bbc8, teal=0x10eee3, curb=0xffc14d, white=0xe6edef;

function fence(p,x,z,a,b) {
  const n=Math.ceil(Math.hypot(a-x,b-z)/5.8);
  const point=(i,y)=>[x+(a-x)*i/n,y,z+(b-z)*i/n];
  for(let i=0;i<=n;i++) {
    const [cx,,cz]=point(i,0);
    p.round(cx,1.85,cz,.119,3.7,0x576c7f,"y","metal","post");
    p.round(cx,3.72,cz,.16,.14,rim,"y","metal","post");
    if (!i) continue;
    for(let k=1;k<9;k++) {
      p.wire([point(i-k/9,.36),point(i-k/9,3.52)],0x435263);
      if(k!==8) p.wire([point(i-1,.35+k*.36),point(i,.35+k*.36)],0x435263);
    }
  }
  p.beam(point(0,3.46),point(n,3.46),.071,rim);
  p.beam(point(0,.34),point(n,.34),.17,0x526275);
  p.wire([point(0,3.93),point(n,3.93)],0x8799ae);
}
function lamp(p,x,z) {
  p.round(x,4.75,z,.103,9.5,0x778ca1);
  p.round(x,.76,z,.26,1.48,0x617388);
  p.box(x,9.47,z,2.45,.24,.84,0x576579);
  p.box(x,9.34,z,2.23,.24,.7,0xffedc4,0,"light");
  p.flare(x,9.33,z+.48,6.3,3.65,0xffcc88);
  p.pool(x,.34,z,19,19,0xffb55a);
}
function grove(p) {
  const rnd=seed(5198);
  const needles=[0x0a3026,0x104232,0x244625,0x284d32,0x355c2b,0x355f32,0x425e27,0x506733];
  function tree(x,z,h) {
    const y=-.67;
    p.round(x,y+h*.29,z,.21+h*.004,h*.65,0x493629,"y","paint","post");
    p.shade(x,-.61,z,h*.83,h*.85);
    for(let i=0;i<8;i++) {
      const r=h*(.21-.017*i)*(.78+.48*rnd());
      p.add("leaf","leaves",x,y+(.25+i*.089)*h,z,r,h*.29,r,
        needles[Math.max(0,i-Math.floor(3*rnd()))],[.06*rnd(),rnd()*tau,.04*rnd()]);
    }
  }
  for (const [x,z,w,d,count] of [
    [-67,-11,10,59,20],[-49,-44,30,10,12],[-26,-56,13,12,6],[5,-47,32,10,14],
    [39,-54,53,11,17],[67,-23,8,30,13],[92,17,9,49,11],[74,49,18,31,15],
    [66,76,10,30,6],[12,86,60,13,16],[-20,54,10,45,21],[-42,41,24,13,12],[-52,58,20,15,11],
    [-83,-34,19,27,11],[79,-68,20,17,10],
  ]) {
    for (let i=0;i<count;i++) {
      const a=x+(rnd()-.5)*w, b=z+(rnd()-.5)*d;
      tree(a,b,3.3+7.6*rnd());
    }
    for(let i=0;i<8;i++) {
      const v=rnd()*2+.58;
      p.add("rock","grit",x+(rnd()-.5)*w,-.81,z+(rnd()-.5)*d,v*1.8,v,v*1.2,
        i%2?0x263b4e:0x183348,[rnd()*.5,rnd()*tau,rnd()*.4]);
    }
  }
}
function access(p) {
  p.box(-14,-.42,-6,102,.7,70,0x172933,0,"grit");
  p.box(47,-.42,-11,72,.7,68,0x253744,0,"grit");
  p.box(17,-.42,54,68,.7,56,0x203440,0,"grit");
  p.box(9,-.27,20,189,.7,14,0x253247,0,"grit");
  p.box(53,-.26,59,14,.7,120,0x28364b,0,"grit");
  p.box(53,-.27,9,14,.7,35,0x253346,0,"grit");
  for(const k of [-6.4,6.4]) {
    for(const [x,w] of [[-19,129],[86,52]]) {
      p.box(x,.149,20+k,w,.038,.15,curb,0,"light");
      p.box(x,.139,20+k*1.067,w,.15,.31,fog);
    }
    for(const [z,d] of [[77,101],[1.7,23]]) {
      p.box(53+k,.15,z,.16,.048,d,curb,0,"light");
      p.box(53+k*1.067,.15,z,.32,.16,d,fog);
    }
  }
  for(let x=-87;x<104;x+=7.7) if(x<42 || x>60) p.box(x,.14,20,3.62,.045,.16,0xdfe6ee,0,"light");
  for(let z=-4;z<122;z+=7.3) if(z<12 || z>30) p.box(53,.15,z,.16,.046,3.44,0xdfe6ee,0,"light");
  for(let j=0;j<8;j++) {
    p.box(47.6+j*1.52,.16,30,.73,.039,4.22,0xe0e4e9,0,"light");
    p.box(43,.16,14.9+j*1.5,2.84,.039,.26,0xe0e4e9,0,"light");
  }
  for (const [x,z] of [[46,26],[60,26],[46,13],[60,13]]) {
    const sx=x===46?-1:1,sz=z===26?1:-1;
    const line=Array.from({length:10},(_,i)=>[x+sx*(4.45-4*Math.cos(i*tau/36)),.18,z+sz*(4.5-4*Math.sin(i*tau/36))]);
    p.pipes(line,.065,curb,"light");
  }
  // Fenced parcels, raised service island and lights.
  for(const f of [[-59,-35,13,-35],[13,-35,13,12],[-61,-35,-61,12],
    [-61,12,-33,12],[-27,12,13,12],[-12,30,-12,81],[-12,81,43,81],
    [-12,30,31,30],[43,53,43,81],[62,-5,82,-5],[82,-5,82,16],[62,16,82,16]]) fence(p,...f);
  p.box(35,.065,-2.6,22,.54,11,0x526274,0,"grit");
  for (const x of [25.1,33,43,45]) p.round(x,1.33,2,.17,2.35,curb);
  for(const pair of [[-58,11],[-56,-31],[-36,-29],[-32,9],[11,-32],[41,79],[63,16],[-10,78]])
    lamp(p,...pair);
  grove(p);
}
function simpleGround(p,kind,runway) {
  if (kind==="station") p.box(-24,-.26,-11,90,.44,59,0x2d4051,0,"grit");
  else p.box(5,-.26,-8,139,.44,80,0x2d4051,0,"grit");
  if(kind!=="station") {
    p.box(7,-.11,20,154,.34,13,0x24304a,0,"grit");
    for(const z of [14,26]) p.box(7,.098,z,154,.05,.21,curb,0,"light");
    for(let i=0;i<28;i++) p.box(i*5.5-66,.09,20,2.77,.051,.23,rim);
    for(const pair of [[-58,11],[-30,-32],[11,11],[61,-32],[-46,-30]]) lamp(p,...pair);
  }
  if(kind==="aviation") {
    p.box(30,-.24,52,166,.45,78,0x213746,0,"grit");
    p.box(31,.015,34,160,.13,13,0x3a4956,0,"grit");
    for(const x of [-12,75]) {
      p.box(x,-.02,52,12,.24,55,0x374859,0,"grit");
      for(const side of [-1,1]) {
        p.box(x+5.44*side,.13,58,.17,.05,22,curb,0,"light");
        p.box(x,.15,76+7.2*side,64,.11,.34,white,0,"light");
        for(let i=-5;i<=5;i++) {
          const bx=x+i*6.1,bz=76+7.82*side;
          runway.ball(bx,.53,bz,.155,white,"light");
          runway.flare(bx,.55,bz,2.7,3.75,0xa0dbff);
        }
      }
    }
    for(let i=0;i<6;i++) lamp(p,-38+i*21,12);
  } else if(kind==="warehouse") {
    p.box(0,-.21,49,129,.36,69,0x405567,0,"grit");
    p.box(-30,-.08,63,63,.31,11,0x24304a,0,"grit");
    fence(p,-55,76,-13,76);
    fence(p,-55,76,-55,33);
    for(const z of [32,57.7,68.3]) p.box(-34,.1,z,43,.05,.2,curb,0,"light");
    for(let i=0;i<8;i++) {
      p.box(-50+i*5,.12,63,2.9,.06,.23,rim);
      p.box(-52+i*5,.09,72,.16,.067,5.61,white);
    }
    for(const pair of [[-54,75],[-14,34],[44,33],[44,72]]) lamp(p,...pair);
  } else if(kind==="compute") {
    p.box(17,-.18,42,78,.35,83,0x324251,0,"grit");
    fence(p,-11,81,43,81);
    for(const x of [-12,43]) {
      fence(p,x,30,x,81);
      lamp(p,x,79);
    }
  }
  for(const z of [12,-33]) fence(p,-61,z,13,z);
  for(const x of [-61,13]) fence(p,x,-33,x,12);
}

export function campus(data) {
  const {locations,theme,kind}=data;
  const p=new Parts(), roof=new Parts(), inside=new Parts();
  const runway=new Parts(), pad=new Parts();
  if (theme==="ridge") access(p);
  else if(theme) simpleGround(p,theme,runway);
  const towers=[];
  let detailed=0;
  for(const [id,xyz] of locations) {
    p.at(...xyz);
    const k=kind.get(id);
    // Imported surveys get limited, generic glyphs. Never expand an arbitrary
    // inventory into hundreds of decorative switchyards or guessed interiors.
    if(!theme && ++detailed>8) {
      p.box(0,1.55,0,3,3.1,3,0x6d889f);
      p.box(0,3.16,0,2.68,.16,2.68,0x8de6e5);
      continue;
    }
    if(data.room.has(id)) {
      const bed=data.room.get(id);
      if(id===bed) {
        asset.hall(roof.at(...xyz),k==="warehouse");
        asset.interior(inside.at(...xyz),k==="warehouse");
      } else if (/guided-|mobile-robot/.test(k)) asset.rover(inside.at(...xyz),k);
      else asset.inside(inside.at(...xyz),id);
      continue;
    }
    if (k==="tower") {asset.tower(p);towers.push(xyz);}
    else if(k==="bus") asset.yard(p);
    else if(k==="transformer" || k==="distribution-transformer") asset.transformer(p);
    else if(k==="data-hall" || k==="warehouse") asset.hall(p,k==="warehouse");
    else if(k==="solar-array") asset.solar(p);
    else if(k==="robotic-service-truck") asset.truck(p);
    else if(k==="drone") asset.drone(p);
    else if(k==="drone-pad" || k==="heliport") {
      asset.landing(p,k==="heliport",theme==="aviation"?pad.at(...xyz):p);
    }
    else if(k==="helicopter" || k==="fixed-wing-aircraft") asset.aircraft(p,k!=="helicopter");
    else if(k==="generator-set") asset.generator(p);
    else if(k==="pdu" || k==="ups") asset.cabinet(p,0,0,4.1,4.4,4.1);
    else if(k==="landing-light") {
      const group=theme==="aviation"?(id==="L-HELI"?pad:runway).at(...xyz):p;
      p.box(0,.19,0,4,.36,3,0x39465a);
      for(let i=-1;i<=1;i++) {
        p.round(i*1.24,.89,0,.23,1.4,curb);
        group.ball(i*1.24,1.69,0,.36,0xfff3cf,"light");
        group.flare(i*1.24,1.93,0,4,5,0xffb455);
      }
    }
    else if(k==="fuel-tank") {
      p.round(1.3,1.97,-.5,1.8,4.72,0x8d9da6,"z");
      for(const z of [1.65,-2.7]) p.round(1.3,1.97,z,1.81,.23,0xb4c4d1,"z");
    } else if (k==="runway") {
      p.box(0,.124,0,64,.28,14,0x41505d,0,"grit");
      for(let i=0;i<14;i++) p.box(i*4-26,.31,0,2.34,.1,.23,0xeaf1ed);
      for(const x of [-27,27]) for(let j=0;j<10;j++) p.box(x,.31,j-4.5,3,.1,.52,white);
    } else if(k==="hangar") asset.hangar(p);
    else if(/(quadruped|ground-|guided-|mobile-robot)/.test(k)) asset.rover(p,k);
    else if (k==="service-bay") asset.cabinet(p,0,0,11,5.2,8);
    else if (k==="industrial-battery") {
      for(let j=0;j<3;j++) asset.cabinet(p,5,j*3.8,3,4.39,3.5);
    } else if (k==="transfer-switch") asset.cabinet(p,-4,0,4.92,5.33,4.15);
    else if (k==="loading-bay" || k==="automated-storage") {
      for(let i=0;i<4;i++) asset.cabinet(p,i*2,0,1.9,5,5);
    } else if (!theme) asset.cabinet(p,0,0,3,3.2,3);
  }
  p.at();
  if(theme && towers.length) {
    towers.sort((a,b)=>a[0]-b[0]);
    const a=towers[0], b=towers.at(-1);
    asset.overhead(p,[[a[0]-96,a[1],a[2]+83],...towers,[b[0]+83,b[1],b[2]-18]]);
  }
  return {buildings:p.build(),shell:roof.build(),cutaway:inside.build(),runway:runway.build(),pad:pad.build()};
}

export function feeders(data,internal=false) {
  const p=new Parts();
  const positions=data.locations;
  // Diagram only. Straight or orthogonal paths encode a feed, never a cable survey.
  for (const e of data.links) {
    if(e.relation!=="feeds" || !positions.has(e.from) || !positions.has(e.to)) continue;
    const a=positions.get(e.from),b=positions.get(e.to);
    if (internal!==(data.room.has(e.from) && e.from!=="STORE")) continue;
    const h=Math.max(a[1],b[1])+.81;
    const path=[[a[0],a[1]+1,a[2]],[b[0],h,a[2]],[b[0],b[1]+1,b[2]]];
    if (data.theme && e.from==="PV-04") path.splice(1,1,
      [a[0],h,29],[-29,h,29],[-29,h,b[2]]);
    if (data.theme && e.to==="BT-05") path.splice(1,1,[24,h,a[2]],[24,h,b[2]]);
    p.pipes(path,.27,0x1d8591);
    p.pipes(path.map(([x,y,z])=>[x,y+.19,z]),.17,teal,"light");
  }
  return p.build();
}

export function highlight(center,w,d,warning) {
  const p=new Parts(), color=warning?0xffac0b:teal;
  const [x,y,z]=center;
  p.at(x,y,z);
  for (const k of [-1,1]) {
    p.box(k*w/2,.77,0,.32,.15,d,color,0,"light");
    p.box(0,.77,k*d/2,w,.15,.32,color,0,"light");
    for (let j=0;j<6;j++) {
      p.pool(k*w/2,.76,(-2.5+j)*d/6,4,d*.66,color);
      p.pool((-2.5+j)*w/6,.76,k*d/2,w*.66,4,color);
    }
  }
  return p.build();
}
