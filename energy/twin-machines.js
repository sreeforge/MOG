// Illustrative shapes only. Dimensions are for recognition, never a clearance model.
import {seed,tau} from "./twin-geometry.js";

const steel=0x91a4b9, bright=0xd3dfec, shadow=0x293c52, charcoal=0x152535;
const gold=0xffb11c, white=0xf6f7eb;

export function transformer(p) {
  p.box(0,.20,0,16,.38,19,0x626f7c,0,"grit");
  p.box(0,.41,0,13,.32,15,0x85909d);
  p.shade(0,.58,.3,22,22);
  for(const x of [-2.5,2.5]) {
    p.box(x,.92,0,.82,.7,12,shadow);
    p.box(x,.62,0,1,.15,12,steel);
  }
  p.box(0,4.56,0,7.3,6.52,10.5,0x9babb8);
  for(const y of [1.32,2.08,4.88,7.76,8]) p.box(0,y,0,7.7,.16,10.9,0xced8de,0,"metal");
  for(const x of [-3.7,3.7]) {
    for(let z=-5;z<=5;z+=1.25) p.box(x,4.64,z,.35,6.6,.18,steel,0,"metal");
  }
  for(const z of [-5.3,5.3]) {
    for(let x=-3.25;x<=3.26;x+=1.3) p.box(x,4.64,z,.14,6.6,.22,0xb2c3d4);
    p.box(-1,4.6,z,1.9,2.5,.58,0x718393);
  }
  // Bilateral radiator banks, header pipes, brackets and cooling gaps.
  for(const side of [-1,1]) {
    const dx=5.41*side;
    for(const y of [2.32,7.24]) {
      p.round(dx,y,0,.23,10.8,steel,"z");
      for(const z of [-4.8,4.8]) p.round(4.5*side,y,z,.19,2,steel,"x");
    }
    p.box(dx,4.8,0,1.61,4.7,10.27,charcoal);
    for(let i=0;i<26;i++) {
      const z=-5.12+i*.408;
      p.box(dx,4.79,z,2.32,5.46,.146,0xa7b7c7,0,"metal");
      p.box(dx,7.55,z,2.32,.075,.146,bright);
      p.box(dx+side*1.15,4.79,z,.07,5.45,.15,bright,0,"metal");
    }
    for(const z of [-5.05,5.05]) p.box(dx,4.86,z,2.4,5.45,.17,steel);
  }
  // Conservator and pressure relief.
  for(const x of [-3,3]) {
    p.round(x,7.3,-6.2,.17,6.4,steel);
    p.round(x,8,-5.6,.14,2.5,steel,"z");
  }
  p.round(0,9.66,-6.15,1.39,8.83,0xd2dde5,"x");
  for(const x of [-4.4,-3,3,4.4]) p.round(x,9.66,-6.15,1.46,.16,steel,"x");
  p.round(4.57,9.69,-6.15,.64,.22,shadow,"x");
  p.round(4.72,9.69,-6.15,.5,.19,0xe8e8cf,"x");
  p.pipes([[3,9.5,-5],[3,9.5,-3],[3,8,-2.8]],.19,steel);
  for(let i=0;i<3;i++) {
    const z=i*3.24-2.8;
    p.round(-.86,8.22,z,.98,.35,steel);
    p.round(-.86,8.5,z,.75,.24,bright);
    insulator(p,-.86,8.6,z,4.9,.64);
    insulator(p,1.42,8.13,z,2.25,.39);
    p.round(-.86,13.91,z,.22,.84,bright);
    p.wire([[-.86,14.28,z],[-2,14.4,z],[-8,13.72,z],[-14,14.52,z]],0x97a4b0);
  }
  for (let x=-3.4;x<3.7;x+=.72) p.round(x,8.13,5.28,.09,.18,shadow,"y","metal","bolt");
}
function insulator(p,x,y,z,h,r) {
  p.round(x,y+h/2,z,r*.6,h,0x39241d);
  for(let i=0;i<11;i++)
    p.round(x,y+h*(i+.5)/11,z,r*(1-.36*i/11),h/21,i%2?0x80441b:0x5b311e,"y","metal","cone");
  for(const a of [0,h]) p.round(x,y+a,z,r*.68,h*.09,steel);
}

export function tower(p) {
  const levels=[[0,3.52],[4,2.73],[8,2.07],[12,1.47],[16,1.08],[20,.92],[24,.66],[26,.3]];
  const corner=([y,d],k)=>[d*(k&1?1:-1),y,d*(k&2?1:-1)];
  for(let k=0;k<4;k++) {
    const [x,,z]=corner(levels[0],k);
    p.box(x,.38,z,1.65,.81,1.68,0xa2b3c3);
    for(let i=0;i<levels.length-1;i++) {
      const a=corner(levels[i],k),b=corner(levels[i+1],k);
      const next=k^[1,2,2,1][k],c=corner(levels[i],next),d=corner(levels[i+1],next);
      p.beam(a,b,.14,bright);
      p.beam(a,d,.079,steel);p.beam(c,b,.079,steel);p.beam(b,d,.083,bright);
      p.wire([a,d,b,a],0x94b3d4);
    }
  }
  for(let q=0;q<3;q++) {
    const y=16.2+q*4.24, w=6.25-q*.78;
    for(const sign of [-1,1]) {
      const end=[-.45*w*sign,y,.89*w*sign];
      for(const side of [-1,1]) {
        p.beam([side,y,0],end,.083,bright);
        p.beam([side*.76,y+1.8,0],end,.071,bright);
        p.wire([[side*.76,y+1.8,0],end,[side,y,0]],0xaabed3);
      }
      for(let k=1;k<=4;k++) p.beam([-.45*sign*k,y,.89*sign*k],
        [-.45*sign*(k-.47),y+Math.max(.3,1.9-k*.27),.89*sign*(k-.47)],.085,steel);
      p.round(end[0],y-.88,end[2],.12,1.72,0x52647b);
      for(let h=0;h<5;h++) p.round(end[0],y-.31-h*.27,end[2],.24,.14,0x8cacc8,"y","metal","post");
    }
  }
}
export function overhead(p,towers) {
  for(let i=1;i<towers.length;i++) {
    const [x0,y0,z0]=towers[i-1],[x1,y1,z1]=towers[i];
    for(let j=0;j<3;j++) for(const side of [-1,1]) {
      const points=[];
      for(let n=0;n<=28;n++) {
        const t=n/28;
        points.push([x0*(1-t)+x1*t-.45*side*(6.25-j*.78),y0*(1-t)+y1*t+14.45+j*4.24-12*t*(1-t),
          z0*(1-t)+z1*t+.89*side*(6.25-j*.78)]);
      }
      p.wire(points,j===2?0x7991a9:0x4f6685);
    }
  }
}
export function yard(p) {
  // Bus coordinate is the center of the illustrated yard.
  p.box(6,-.015,3,74,.31,48,0x4c5c6b,0,"grit");
  for(let i=0;i<5;i++) {
    const x=-24+i*10;
    p.box(x,.16,2,6.7,.24,37,0x657282,0,"grit");
    for(const z of [-11,0,11]) {
      if (i===4 && z>2) continue;
      for(const dx of [-1.7,0,1.7]) {
        p.round(x+dx,1.67,z,.16,3.2,0x637990);
        p.round(x+dx,3.08,z,.49,2.6,0x94a9bc);
        insulator(p,x+dx,4.38,z,1.82,.4);
        p.round(x+dx,6.4,z,.12,2.9,steel,"z");
        p.beam([x+dx,6.43,z],[x+dx,7.7,z-1.25],.1,bright);
      }
      p.box(x,2.17,z,5.9,.36,.5,steel);
      p.box(x-.45,1.28,z+1.1,1.46,1.92,.75,0x87979e);
    }
    for(const dx of [-1.7,0,1.7]) {
      p.round(x+dx,8.66,-.86,.106,29,0xbdccd4,"z");
      for (const z of [-11,0,11]) p.wire([[x+dx,6.5,z],[x+dx,8.65,z]],0xd4dde2);
    }
  }
  for(const x of [-28,-9,12]) {
    for(const z of [-15,14]) {
      p.box(x,.55,z,1.66,.95,1.75,0xb5c4ca);
      p.round(x,7.74,z,.25,14.7,0x9ab0c6);
      p.round(x,8.86,z,.55,.24,bright);
      p.round(x,14.81,z,.31,1,bright);
    }
    for(const y of [13.2,14.35]) p.round(x,y,-.5,.135,29,bright,"z");
    for(let z=-15;z<13;z++) p.beam([x,13.2+(z&1)*1.15,z],[x,14.35-(z&1)*1.15,z+1],.072,steel);
  }
  for(const z of [-15,14]) {
    for(const y of [9.05,10.2,11.35]) {
      p.round(-6,y,z,.12,45,0xbccdd6,"x");
      for(const x of [-23,-14,-4,6,13]) p.round(x,y-.67,z,.075,1.33,steel);
    }
  }
  // Service cabinet.
  cabinet(p,-23,21,6.3,5.05,4.7);
  for(let i=0;i<4;i++) cabinet(p,29+i*2.35,-14,2.1,3.67,3.25);
}
export function cabinet(p,x,z,w,h,d) {
  p.box(x,.36,z,w+.35,.35,d+.4,shadow);
  p.box(x,.34+h/2,z,w,h,d,0x99acbd);
  p.box(x,.34+h,z,w+.12,.2,d+.12,0xcddbe4);
  p.box(x,.34+h/2,z+d/2,w*.88,h*.87,.12,0x8093a3);
  for(let i=0;i<5;i++) p.box(x,.62+h*.61+i*.18,z+d/2+.09,w*.68,.068,.07,shadow);
  p.box(x+w*.28,h*.43,z+d/2+.1,.095,h*.18,.1,charcoal);
  p.box(x+.05,h*.52,z+d/2+.12,w*.12,h*.09,.06,0xe9b449);
}

function rooftop(p,x,y,z,w,d,h,fans) {
  p.box(x,y+.5,z,w-.6,1,d-.6,0x14263b);
  p.box(x,y+1+h*.5,z,w,h,d,0xaebdcb);
  p.box(x,y+h+1,z,w+.23,.15,d+.23,0xd3e0ec,0,"metal");
  for(let i=0;i<3;i++) p.box(x+w*(i-1)*.29,y+1+h*.5,z+d/2+.03,.08,h,.1,0x637688);
  for(let i=0;i<9;i++) p.box(x+w/2,y+1+h*(.12+i*.091),z,.12,h*.066,d*.86,0x364860);
  if (!fans) return;
  for (const dx of [-.244,.244]) for (const dz of [-.25,.25]) {
    const r=Math.min(w,d)*.194,cx=x+dx*w,cz=z+dz*d,cy=y+h+1.12;
    p.round(cx,cy,cz,r,.16,0x32465b);
    p.round(cx,cy+.1,cz,r*.88,.1,0x102033);
    p.round(cx,cy+.24,cz,r*.25,.19,0xadbccc);
    for(let i=0;i<4;i++) p.box(cx,cy+.18,cz,r*1.67,.05,r*.1,0x8295aa,i*tau/8);
  }
}
export function hall(p,warehouse=false) {
  const w=warehouse?32:38, d=warehouse?19:28, h=warehouse?8.25:11.6;
  p.box(0,.17,0,w+2.1,.48,d+2.2,0x8795a2,0,"grit");
  p.box(0,.6+h/2,0,w,h,d,0x899bab);
  for (const side of [-1,1]) {
    const z=d/2*side,x=w/2*side;
    for(let i=0;i<10;i++) {
      p.box(w*(i/10-.5),.75+h/2,z,.075,h,.13,0x415368);
      if(i<7) p.box(x,.75+h/2,d*(i/7-.5),.15,h,.091,0x40546b);
    }
    for(const y of [1,4,h-2.26]) {
      p.box(0,y,z,w,.094,.14,0x465871);
      p.box(x,y,0,.14,.094,d,0x40546b);
    }
    p.box(0,h+.83,z,w+.5,.94,.32,0xb7c6d6);
    p.box(x,h+.83,0,.3,.94,d+.5,0x9aabb9);
  }
  p.box(0,h+.68,0,w-.35,.33,d-.4,0x43536a,0,"grit");
  for(let i=1;i<6;i++) p.box(w*(i/6-.5),h+.86,0,.08,.02,d-.8,0x283e52);
  for(let i=1;i<5;i++) p.box(0,h+.86,d*(i/5-.5),w-.8,.02,.06,0x2e4256);
  rooftop(p,2,h+.79,-6,9,7.6,3.42,true);
  if (!warehouse) rooftop(p,13,h+.79,-6,9,7.6,3.42,true);
  for (const x of [-12,-7,-2,11]) rooftop(p,x,h+.78,5,3.9,4.4,1.77,false);
  for (const dx of [-10,-5]) p.box(dx+1,h+2,5,2.43,1.7,3,0x96a8b9);
  for(const side of [-1,1]) {
    for(let i=0;i<(warehouse?6:10);i++) {
      const z=1.85*(i-4);
      p.box(side*(w/2+.12),4.52,z,.4,3.38,1.99,charcoal);
      p.box(side*(w/2+.35),4.53,z,.08,2.78,1.57,i%7===0?0xf6dda5:i%3?0xffca71:0xcca76d,0,"light");
      p.box(side*(w/2+.44),4.76,z,.04,.095,1.59,0x97743a);
    }
  }
  for(let i=0;i<6;i++) {
    const x=1.95*i-13.4;
    p.box(x,4.87,d/2+.14,2,4.34,.25,0x122031);
    p.box(x,4.86,d/2+.31,1.62,3.8,.12,0x1b3549);
    p.box(x,4.14,d/2+.44,1.58,1.67,.06,i%3?0xce9f61:0x926f44,0,"light");
  }
  p.box(7,3.1,d/2+.2,7.22,5.8,.35,0x233144);
  if (warehouse) {
    for(let y=0;y<12;y++) p.box(7,1+y*.36,d/2+.41,6.75,.29,.32,0x95a8b9);
  } else {
    for(let i=0;i<4;i++) p.box(4.5+i*1.63,2.72,d/2+.42,1.39,4.58,.15,i===0?0xab854d:0xf5c474,0,"light");
  }
  p.box(7,5.96,d/2+1.93,9.1,.39,4.49,0x9fafc1,0,"metal");
  p.box(7,.4,d/2+1.93,9.1,.4,4.6,0x8b98a6);
  for (const x of [3.1,10.9]) p.round(x,3.07,d/2+3.73,.12,5.84,shadow);
  for (const x of [1,13]) {
    p.box(x,7.16,d/2+.28,.58,.64,.61,0xfff1cc,0,"light");
    p.flare(x,7.03,d/2+.83,6.54,8.5,0xffdd98);
    p.round(x,1.18,d/2+1.64,.206,2.22,gold);
  }
  p.pool(7,.65,d/2+3,17,11,0xffc571);
}

export function solar(p) {
  p.box(0,.05,0,41,.36,48,0x435764,0,"grit");
  // Rows face the same direction. Truth comes from the bound signal, never panel count.
  const angle=.062,c=Math.cos(angle),s=Math.sin(angle),r=[0,0,-angle];
  for(let i=0;i<4;i++) {
    const x=-15+i*10.05;
    for(let j=0;j<8;j++) {
      const z=(j-3.5)*5.15;
      p.box(x,3,z,7.35,.35,5.11,bright,r);
      p.box(x+.014,3.26,z,7.05,.17,4.94,j%3===1?0x063c9b:0x052569,r,"glass");
      for(let k=1;k<6;k++) {
        const u=k*1.18-3.53;
        p.box(x+u*c+.026,3.4-u*s,z,.071,.04,4.98,0x8fb9ed,r,"light");
      }
      for(let k=1;k<4;k++) p.box(x+.026,3.41,z-2.5+k*1.25,7.16,.055,.056,0xbad2f1,r,"light");
      p.round(x,1.63,z,.14,3.1,steel,"y","metal","post");
      p.beam([x,1.45,z],[x-2.45,3.5,z],.095,steel);
      for(const dx of [-3.46,3.46]) p.box(x+dx,3.43-dx*s,z,.088,.07,5.14,0xc9dfed,r,"light");
    }
    p.box(x,2.43,0,.36,.34,41.3,steel);
  }
}

export function truck(p) {
  p.shade(0,.21,0,10,16);
  p.box(0,1.17,0,4,1.32,9.9,shadow);
  p.box(0,2.03,0,4.36,1.32,10.19,0xf4f5f9);
  p.box(0,3.07,-1.1,3.92,1.38,4.13,0x193246);
  p.box(0,3.89,-1.05,4.27,.38,4.05,white);
  for(const x of [-1.93,1.93]) {
    for(const z of [-3.01,-1.12,.79]) p.box(x,3.2,z,.22,1.47,.22,bright);
    p.box(x*1.24,3,-2.8,.53,.46,.64,shadow);
    for(let i=0;i<3;i++) {
      const z=1.84+i*1.21;
      p.box(x*1.036,2.64,z,.54,2.17,1.18,0xd0dbe3);
      p.box(x*1.18,2.93,z,.07,.16,.31,shadow);
    }
    for(const z of [-3.23,3.26]) {
      p.round(x,1.05,z,1.05,.89,0x101621,"x","paint");
      p.round(x*1.24,1.05,z,.59,.13,steel,"x");
      p.round(x*1.28,1.05,z,.31,.08,shadow,"x");
    }
    p.box(x,2,5.18,.39,.93,.24,0xf13b19,0,"light");
    p.box(x,2.06,-5.17,.62,.46,.24,white,0,"light");
  }
  p.box(0,2.87,2.1,2.4,1.03,2.09,0xd9e1e6);
  p.box(0,3.14,4.93,3.4,1,.22,steel);
  p.box(0,1.25,5.27,4.43,.47,.63,0xb3bdc5);
  p.box(0,2.3,5.23,1,.32,.12,charcoal);
  p.box(0,4.23,-.6,3.45,.21,.65,0x233647);
  p.box(0,4.5,-.6,3.15,.37,.53,0xff931a,0,"light");
  p.flare(0,4.79,-.6,6,2.8,0xff8007);
}

export function landing(p,heli=false,lights=p) {
  const r=heli?13:10;
  p.box(0,.16,0,r*2,.39,r*2,0x444f61,0,"grit");
  for(const side of [-1,1]) {
    const x=side*(r-.5);
    p.box(0,.39,x,r*2-1,.05,.18,gold,0,"light");
    p.box(x,.39,0,.18,.05,r*2-1,gold,0,"light");
    for(const z of [x,-x]) {
      p.round(x,.72,z,.16,.76,steel);
      p.ball(x,1.14,z,.22,shadow);
      lights.ball(x,1.17,z,.24,0xfff5c2,"light");
      lights.flare(x,1.19,z,4,4,0xffac55);
    }
  }
  const circle=Array.from({length:49},(_,i)=>[Math.cos(i*tau/48)*r*.55,.45,Math.sin(i*tau/48)*r*.55]);
  p.pipes(circle,.12,white,"light");
  for(const x of [-1,1]) p.box(x*r*.19,.46,0,.88,.06,r*.54,white,0,"light");
  p.box(0,.46,0,r*.4,.06,.81,white,0,"light");
}
export function drone(p) {
  p.box(0,1.86,0,1.86,.76,2.23,white);
  p.ball(0,1.19,1.13,.53,shadow);
  for(const x of [-1,1]) {
    p.round(x*.93,1.11,-.21,.09,1.35,charcoal);
    p.round(x*.93,.59,0,.095,2.4,shadow,"z");
    for(const z of [-1,1]) {
      p.beam([0,1.66,0],[2.6*x,1.97,2.3*z],.13,steel);
      p.round(2.6*x,2,z*2.3,.27,.48,charcoal);
      p.box(2.6*x,2.34,z*2.3,3.53,.12,.29,bright,x*z*.85);
      p.ball(2.6*x,2.44,z*2.3,.155,x===1?0x00f7ff:gold,"light");
    }
  }
}

export function rover(p,kind) {
  const legs=kind==="quadruped",bot=kind.includes("mobile") ||kind.includes("guided");
  const wide=bot?1.8:1.15;
  p.box(0,1.37,0,wide*2.2,1.16,4.4,bot?0xdedfdc:0xe5a522);
  p.box(0,1.02,0,wide*2.3,.45,4.48,shadow);
  p.box(0,1.73,2.32,1.74,.54,.21,charcoal);
  p.box(0,1.77,2.45,1.33,.14,.1,0x44ffee,0,"light");
  if(bot) p.box(0,2.43,0,2.98,.88,3,0xa9b9c4);
  for(const x of [-wide,wide]) for(const z of [-1.39,1.39]) {
    if(legs) {
      p.beam([x,1.57,z],[x,.85,z-.5],.22,steel);
      p.beam([x,.85,z-.5],[x,.15,z],.12,shadow);
    } else p.round(x,.74,z,.74,.86,0x1c2939,"x");
  }
}
export function aircraft(p,plane) {
  const n=plane?1.44:1.75;
  p.round(0,2.61,0,n,8.5,0xd8e3e8,"z");
  p.ball(0,2.61,4.24,n,0x2f5165);
  p.box(0,2.37,-7,.73,.85,6,0xe6edef);
  p.box(0,3.84,-9,.43,2.72,2.54,0xcc762c);
  p.box(0,2.44,-8,5,.35,1.74,bright);
  for(const x of [-1.48,1.48]) {
    for(const z of [-1.83,1.83]) p.beam([x*.5,2,z],[x,.61,z],.13,shadow);
    if (!plane) p.round(x,.62,0,.15,6,shadow,"z");
    else p.round(x,.8,0,.47,.68,shadow,"x");
  }
  if (plane) p.box(0,2.98,1,22,.48,3.31,bright);
  else {
    p.round(0,4.68,0,.22,1.6,shadow);
    for (let i=0;i<2;i++) p.box(0,5.51,0,19,.15,.58,0x162531,.5+i*tau/4);
  }
}
export function generator(p) {
  p.shade(0,.15,0,13,9);
  p.box(0,.51,0,8.6,.42,5.1,0x475d71);
  p.box(0,2.5,0,8,3.78,4.2,0xb6c3cb);
  p.box(0,4.44,0,8.12,.13,4.28,bright);
  for(let x=-3.72;x<=3.5;x+=1.95) p.box(x,2.56,2.16,.07,3.5,.08,shadow);
  for(let i=0;i<12;i++) p.box(4.08,1.18+i*.22,0,.21,.13,3.66,shadow);
  for(let i=0;i<6;i++) p.box(-2.77,2.16+i*.18,2.14,1.35,.09,.18,0x243747);
  p.round(-2.9,5.28,-1,.25,2.2,shadow);
  p.round(-2.9,6.39,-1,.46,.18,steel);
  p.box(1,2.83,2.21,.77,.65,.16,0x284256);
  p.box(1,2.93,2.32,.47,.12,.06,0x43ded8,0,"light");
}

// Cutaway fixtures. Rack bays and robots are symbols, never surveyed dimensions or occupancy.
export function interior(p,warehouse) {
  const w=warehouse?32:38,d=warehouse?19:28,h=warehouse?7.4:8.9;
  p.box(0,.02,0,w+.92,.41,d+.92,steel,0,"grit");
  p.box(0,.23,0,w,.06,d,warehouse?0x586679:0x34465c);
  for(let i=1;i<w;i+=2) p.box(i-w/2,.27,0,.025,.02,d,0x223547);
  for(let i=1;i<d;i+=2) p.box(0,.27,i-d/2,w,.02,.025,0x223547);
  for(const side of [-1,1]) {
    const front=side===1?1.1:h;
    p.box(w/2*side,1.06,0,.47,1.67,d,steel);
    p.box(w/2*side,1.91,0,.53,.095,d,white);
    p.box(0,front/2+.22,d/2*side,w,front,.41,0x62748b);
    p.box(0,front+.24,d/2*side,w+.51,.26,.56,bright);
    for(let x=2-w/2;x<w/2;x+=4) {
      p.box(x,front/2+.24,(d/2-.31)*side,.19,front,.25,0x344c63);
      if(side===-1) {
        p.box(x,h-1.08,-d/2+.44,3.15,.11,.44,0xc4fbff,0,"light");
        p.flare(x,h-1.19,-d/2+.72,7,3,0x8df5ff);
        p.pool(x,.3,-d/2+1.6,9,8,0x9de8ff);
      }
    }
  }
  if(!warehouse) {
    // Air return and power trays. Feed relationships are a separate switchable layer.
    for (let j=0;j<2;j++) {
      const z=-10+j*2,c=j?0x51acdc:0xb77948;
      p.round(.3,6.41,z,.37,34,c,"x");
      for (let i=-15;i<=15;i+=6) p.round(i,6.41,z,.44,.17,bright,"x");
      for (const x of [-16.66,17.26]) p.round(x,3.46,z,.37,6.01,c);
    }
    for (const x of [-5.6,5.6]) {
      p.box(x,.3,-.67,1,.04,17,0x06888e,0,"light");
      for(let i=0;i<12;i++) p.box(x,.35,-8+i*1.36,.61,.055,.11,0x85e9ef,0,"light");
    }
    return;
  }
  for (const z of [-5.75,.37]) p.box(0,.31,z,30,.04,.15,gold,0,"light");
  for (let i=0;i<10;i++) p.box(-9+2*i,.31,-3,1.24,.04,.14,white);
  p.box(6.98,.36,-2.86,.11,.06,11,gold,0,"light");
  for (const x of [-13,13]) p.box(x,.35,6,4,.04,.19,gold,0,"light");
}

function rack(p,x,z,active) {
  const q=seed(Math.round(1293+x*231+z*78));
  p.box(x,2.98,z,2.62,5.51,3.7,charcoal);
  p.box(x,5.79,z,2.58,.14,3.6,0x586c85);
  for (const s of [-1,1]) p.box(x+s*1.23,2.98,z+1.83,.147,5.41,.17,steel);
  for (let i=0;i<12;i++) {
    const y=.72+.414*i;
    p.box(x,y,z+1.91,2.21,.34,.09,i===7 && active?0x006861:0x394b60);
    p.box(x-.33,y,z+1.98,1.21,.18,.06,0x0a1828);
    p.box(x+.87,y,z+1.98,.13,.134,.075,q()<.18?gold:0x47eccc,0,"light");
    if(i===7 && active) {
      p.box(x-.13,y,z+2.06,1.72,.095,.11,0x48fff5,0,"light");
      p.flare(x-.21,y,z+2.22,4,2,0x06ffff);
    }
  }
}

export function inside(p,id) {
  switch(id) {
  case "RACK":
    for(let i=-1;i<=1;i++) {
      for(let j=-1;j<=1;j++) rack(p,i*2.85,j*5.78,i===0&&j===0);
    }
    break;
  case "LAN": rack(p,0,0,false);break;
  case "CHILL":
    rooftop(p,0,-.39,0,8,7.5,3.51,true);
    for(const x of [-2.98,2.98]) p.round(x,1.32,4.17,.49,2.12,0x6fa6c8,"z");
    break;
  case "PDU": cabinet(p,0,0,3.55,4.98,2.34);break;
  case "UPS":
    for(let j=0;j<3;j++) cabinet(p,0,-j*3.44,3.48,4.61,3.09);
    break;
  case "STORE":
    for(const x of [-2.6,2.6]) {
      for(const side of [-1,1]) {
        for(let j=0;j<6;j++) p.box(x+1.55*side,3.55,-6.15+2.46*j,.17,6.84,.15,0x144479);
      }
      for(let i=0;i<4;i++) {
        const h=.63+i*1.62;
        p.box(x,h,0,3.38,.17,12.48,0xd17e27);
        for(let j=0;j<5;j++) {
          if ((j+i)%4===0) continue;
          const z=-4.92+j*2.46;
          p.box(x,h+.74,z,2.75,1.22,2.11,i===2?0x7194b7:0xbc946a);
          p.box(x,h+.83,z+1.06,.72,.37,.04,white);
        }
      }
    }
    p.box(0,.62,0,.72,.53,14,steel);
    p.box(0,3.61,.6,.55,6.32,.57,gold);
    p.box(.52,3.22,.6,1.47,.39,1.73,gold);
    break;
  case "BELT":
    p.box(0,1.61,0,12,.57,3.02,shadow);
    for(let i=0;i<22;i++) p.round(-5.62+i*.536,2,0,.215,2.92,steel,"z");
    for(const side of [-1,1]) {
      p.box(0,2.25,side*1.55,12,.46,.28,gold);
      for(let j=0;j<3;j++) p.box((j-1)*5.7,.93,1.38*side,.23,1.47,.23,charcoal);
    }
    for (const x of [2.6,4.8]) p.box(x,2.96,0,1.9,1.46,2.06,0xd3b082);
    break;
  case "LOAD":
    for(const j of [-1,1]) {
      p.box(0,2.25,j*2.77,.64,4.34,.51,gold);
      p.box(.6,.89,3.73*j,.39,1.52,.39,steel);
      p.box(.6,1.7,3.73*j,.41,.26,.41,0xffb035,0,"light");
    }
    p.box(0,4.54,0,.62,.36,6,bright);
    p.box(0,4.26,0,.63,.21,4.73,0xffcc77,0,"light");
    break;
  }
}

export function hangar(p) {
  p.box(0,.12,0,38,.44,29,0x728397,0,"grit");
  p.box(0,5.4,-13.5,37,10.52,.55,steel);
  for (const sign of [-1,1]) {
    p.box(sign*18.31,5.4,0,.44,10.54,27.8,0x8096ad);
    p.box(sign*14.63,4.85,13.41,7.42,9.1,.6,0x42638a);
    for(let j=0;j<11;j++) p.box(sign*14.62,.89+j*.78,13.74,7.33,.092,.07,0x224063);
    for(let i=0;i<13;i++) p.box(sign*18.63,4.91,-12+i*2,.18,9.41,.12,0x4b6b86);
    p.box(sign*18.75,8.43,0,.15,1.17,24,0x092742);
    p.box(sign*9.29,12.34,0,19.45,.47,28.7,bright,[0,0,-sign*.19]);
    for (let i=0;i<=14;i++) p.box(sign*9.29,12.6,-14+2*i,19.45,.15,.17,steel,[0,0,-sign*.19]);
    for(let i=0;i<5;i++) p.box(sign*(i*3.8+1.9),10.7,13.5,3.78,6.35-i*1.43,.49,steel);
    p.box(14*sign,9.61,13.94,6.1,.29,.33,0xffe4ac,0,"light");
    p.flare(14*sign,9.47,14,10,4,0xffc47c);
  }
  p.box(0,9.91,13.7,36.8,1.33,.43,0x32516d);
  for (const x of [-8,0,8]) {
    p.box(x,9.44,7,6.53,.17,.55,white,0,"light");
    p.pool(x,.4,9,22,24,0xffd68c);
  }
}
