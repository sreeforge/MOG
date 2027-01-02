// Only the bundled artwork below can be fetched. Names and files from the site are text.
import {el,text} from "./twin-ui.js";

// [sheet, x, y, width, height] in source pixels. These are directory illustrations,
// never equipment identity, measured dimensions or inspection evidence.
const marks=new Map([
  ["stark-industries",["stark",38,36,771,215]],
  ["tesla",["wordmarks",78,74,532,79]],
  ["boom-supersonic",["wordmarks",770,66,512,97]],
  ["ge-vernova",["wordmarks",50,281,584,87]],
  ["siemens-energy",["wordmarks",784,249,472,147]],
  ["schneider-electric",["wordmarks",126,457,455,144]],
  ["vertiv",["wordmarks",771,485,499,91]],
  ["skydio",["wordmarks",148,674,408,141]],
  ["dronedeploy",["wordmarks",724,685,592,106]],
]);
const equipment=new Map([
  ["arc-reactor",["reactor",35,0,774,624]],
  ["powerwall",["plant",198,0,262,432]],
  ["superpower",["plant",660,17,649,381]],
  ["f35",["plant",62,441,536,439]],
  ["sensformer",["plant",703,407,568,473]],
  ["masterpact-mtz",["work",143,0,385,439]],
  ["liebert-exl-s1",["work",787,0,433,439]],
  ["x10",["work",1,497,652,344]],
  ["aerial",["work",660,440,660,440]],
  ["megapack",["supply",23,36,613,365]],
  ["solar-panels",["supply",680,24,628,400]],
  ["3av1",["supply",108,431,434,440]],
  ["ion9000",["supply",766,450,457,398]],
  ["liebert-xdu",["field",177,0,317,440]],
  ["dock-for-x10",["field",720,0,504,432]],
  ["ground",["field",36,446,591,430]],
  ["geafol",["field",755,440,464,440]],
]);

async function bitmap(sheet) {
  const res=await fetch("/twin-"+sheet+".webp",{mode:"same-origin",credentials:"same-origin",
    redirect:"error",cache:"no-store"});
  // The shared WSGI host can append a charset. Match the media type and keep the bytes binary.
  const type=res.headers.get("Content-Type")?.split(";",1)[0].trim().toLowerCase();
  if (!res.ok || type!=="image/webp") throw Error("art-unavailable");
  const blob=await res.blob();
  if (blob.size>256*1024) throw Error("art-size");
  return createImageBitmap(blob);
}

export function artwork() {
  // One decoded sheet per group within this Settings session. Release them on
  // record change or logout. The catalogue remains usable without a decoder.
  const sheets=new Map();
  function paint(container,frame,compact=false) {
    if (!frame || !window.createImageBitmap) return;
    const [sheet,x,y,w,h]=frame;
    if (!sheets.has(sheet)) sheets.set(sheet,bitmap(sheet));
    sheets.get(sheet).then(source=>{
      if (!container.isConnected || !sheets.has(sheet)) return;
      const canvas=el("canvas","print");
      const scale=compact?Math.min(1,285/w):1;
      canvas.width=Math.round(w*scale);
      canvas.height=Math.round(h*scale);
      const ctx=canvas.getContext("2d");
      ctx.imageSmoothingQuality="high";
      ctx.drawImage(source,x,y,w,h,0,0,canvas.width,canvas.height);
      container.replaceChildren(canvas);
    }).catch(()=>{}); // Preserve the monogram and all native text controls.
  }
  function mark(company,compact=false) {
    const initials=company.name.match(/[\p{L}\p{N}]+/gu)?.slice(0,2).map(s=>Array.from(s)[0]).join("") || "·";
    const node=el("span","company-mark",text(initials.toUpperCase(),"monogram"));
    node.setAttribute("aria-hidden","true");
    paint(node,marks.get(company.id),compact);
    return node;
  }
  function portrait(product) {
    const node=el("div","company-portrait");
    node.setAttribute("aria-hidden","true");
    paint(node,equipment.get(product.id));
    return node;
  }
  function destroy() {
    for (const source of sheets.values()) source.then(bitmap=>bitmap.close(),()=>{});
    sheets.clear();
  }
  return {mark,portrait,destroy};
}
