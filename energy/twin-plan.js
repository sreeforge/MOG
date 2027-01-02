// North-up map and hit coordinates shared with the 3D inspector. No GPU required.
export function planSite(canvas,data) {
  const ctx=canvas.getContext("2d");
  function draw(v) {
    const {width:w,height:h,center,span,focus,warning,layers}=v;
    const dpr=Math.min(devicePixelRatio||1,2,Math.sqrt(2400000/(w*h)));
    canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    const m=w/span;
    const project=([x,,z])=>[w/2+(x-center[0])*m,h/2+(z-center[2])*m,0];
    const [ox,oy]=project([0,0,0]);
    ctx.fillStyle="#07192a";ctx.fillRect(0,0,w,h);
    const grid=10**Math.round(Math.log10(span/15))*m;
    function line(x,y,x2,y2,color,width=1) {
      ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x2,y2);ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();
    }
    if (layers.terrain) {
      for(let x=ox%grid;x<w;x+=grid) line(x,0,x,h,"#153148");
      for(let y=oy%grid;y<h;y+=grid) line(0,y,w,y,"#153148");
      ctx.strokeStyle="#112e40";
      for(let i=0;i<24;i++) {
        ctx.beginPath();
        for (let n=-1;n<=w+5;n+=4) ctx.lineTo(n,
          (h/18*i)+Math.sin((n+ox+i*5)/52)*20+Math.sin((n+oy)/21)*6-40);
        ctx.stroke();
      }
    }
    function rect(x,z,a,b,bg,edge) {
      ctx.fillStyle=bg;ctx.fillRect(x-a/2,z-b/2,a,b);
      ctx.strokeStyle=edge;ctx.strokeRect(x-a/2,z-b/2,a,b);
    }
    if(data.theme==="ridge") {
      for(const [x,z,a,b] of [[5,20,179,13],[53,48,13,114]]) {
        const [cx,cy]=project([x,0,z]);
        rect(cx,cy,a*m,b*m,"#243245","#a99456");
        ctx.setLineDash([2*m,2*m]);
        if(a>b) line(cx-a*m/2,cy,cx+a*m/2,cy,"#8193a3");
        else line(cx,cy-b*m/2,cx,cy+b*m/2,"#8193a3");
        ctx.setLineDash([]);
      }
    }
    // Footprints precede interior equipment even after JSON key reordering.
    const visible=[...data.locations].filter(([id])=>layers.inside || !data.room.has(id) || id===data.room.get(id));
    visible.sort(([a],[b])=>Number(b===data.room.get(b))-Number(a===data.room.get(a)));
    for(const [id,pos] of visible) {
      const [x,y]=project(pos),[a,b]=data.size(id);
      const k=data.kind.get(id), wide=Math.max(a*m,6), tall=Math.max(b*m,6);
      ctx.lineWidth=1.35;
      rect(x,y,wide,tall,"#1f4054","#80a2b5");
      if (k==="bus" || k==="solar-array") {
        const count=k==="bus"?6:4;
        for(let i=0;i<count;i++) {
          const mid=x-wide/2+(i+.5)*wide/count;
          rect(mid,y,wide/count*.76,tall*.92,k==="bus"?"#385972":"#133e86","#567a98");
          for(let j=0;j<8;j++) {
            const sy=y-tall*.41+j*tall*.117;
            line(mid-wide/count*.35,sy,mid+wide/count*.35,sy,"#80a3c5");
          }
        }
      } else if(k==="data-hall" || k==="warehouse") {
        rect(x,y,wide*.93,tall*.9,"#446579","#a4c1d2");
        for(let i=0;i<3;i++) rect(x+(i-1)*wide*.295,y-tall*.21,wide*.23,tall*.28,"#203a4e","#7292a6");
      } else if(k==="heliport" || k==="drone-pad") {
        ctx.beginPath();ctx.arc(x,y,wide*.39,0,2*Math.PI);ctx.strokeStyle="#edf7ff";ctx.stroke();
        ctx.font="bold "+wide*.54+"px sans-serif";ctx.textBaseline="middle";
        ctx.textAlign="center";ctx.fillStyle="#eff6fc";ctx.fillText("H",x,y);
      } else if(k==="transformer" || k==="tower") {
        for(const t of [-1,1]) {
          ctx.beginPath();ctx.arc(x+t*wide*.14,y,wide*.24,0,Math.PI*2);
          ctx.strokeStyle="#bdd9e5";ctx.stroke();
        }
      } else if (wide>24) {
        line(x-wide*.36,y-tall*.35,x+wide*.36,y+tall*.35,"#b5ccd8");
        line(x-wide*.36,y+tall*.35,x+wide*.36,y-tall*.35,"#b5ccd8");
      }
    }
    if(layers.power) for(const e of data.links) {
      if(e.relation!=="feeds" || !data.locations.has(e.from) || !data.locations.has(e.to)) continue;
      if(!layers.inside && data.room.has(e.from)) continue;
      const [x,y]=project(data.locations.get(e.from)),[a,b]=project(data.locations.get(e.to));
      ctx.shadowColor="#00dacc";ctx.shadowBlur=4;
      line(x,y,a,b,"#1ae3dc",1.8);ctx.shadowBlur=0;
    }
    if (data.locations.has(focus)) {
      const [x,y]=project(data.locations.get(focus)),[a,b]=data.size(focus);
      ctx.lineWidth=2.6;ctx.strokeStyle=warning?"#ffb51a":"#17f2df";
      ctx.shadowColor=ctx.strokeStyle;ctx.shadowBlur=8;
      ctx.strokeRect(x-a*m/2-2,y-b*m/2-2,a*m+4,b*m+4);ctx.shadowBlur=0;
    }
    return project;
  }
  return {draw,destroy() {canvas.width=1;canvas.height=1;}};
}
