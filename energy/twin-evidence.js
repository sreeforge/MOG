// Offline review of an operator-selected still. No filename, image bytes, EXIF,
// network location or filesystem path is included in the review request.
import {el,text,p,line,group,field,input,button,cta,checkbox,fileEntry,note,select,save,facts,title,date} from "./twin-ui.js";

function requireImage(ok) {
  if(!ok) throw Error("image-header");
}

function imageHeader(view) {
  const n=view.byteLength;
  requireImage(n>=33);
  if(view.getUint32(0)===0x89504e47 && view.getUint32(4)===0x0d0a1a0a) {
    requireImage(view.getUint32(8)===13 && view.getUint32(12)===0x49484452);
    let data=false;
    for(let pos=8,count=0;pos+12<=n && count<8192;count++) {
      const length=view.getUint32(pos), type=view.getUint32(pos+4);
      requireImage(pos+12+length<=n && type!==0x6163544c && (pos===8 || type!==0x49484452));
      pos+=12+length;
      if(type===0x49444154) data=true;
      if(type===0x49454e44) {
        requireImage(pos===n && data && length===0);
        return ["image/png",view.getUint32(16),view.getUint32(20)];
      }
    }
    throw Error("image-header");
  }
  // Bound the header walk before asking the browser to decode a JPEG.
  requireImage(view.getUint16(0)===0xffd8 && view.getUint16(n-2)===0xffd9);
  for(let pos=2,count=0;pos+4<=n && count<1024;count++) {
    requireImage(view.getUint8(pos++)===0xff);
    while(pos<n && view.getUint8(pos)===0xff) pos++;
    requireImage(pos+3<=n);
    const code=view.getUint8(pos++), len=view.getUint16(pos);
    requireImage(len>=2 && pos+len<=n);
    if([0xc0,0xc1,0xc2].includes(code)) {
      requireImage(len>=11 && view.getUint8(pos+2)===8);
      return ["image/jpeg",view.getUint16(pos+5),view.getUint16(pos+3)];
    }
    requireImage(code>=0xe0 && code<=0xef || [0xdb,0xc4,0xdd,0xfe].includes(code));
    pos+=len;
  }
  throw Error("image-header");
}

async function fingerprint(bytes) {
  const hash=await crypto.subtle.digest("SHA-256",bytes);
  return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,"0")).join("");
}

export function markedFrame(canvas,point) {
  const cross=el("span","crosshair");
  cross.setAttribute("aria-hidden","true");
  const wrap=el("div","image-frame",canvas,cross);
  wrap.style.setProperty("--ratio",canvas.width/canvas.height);
  const position=marker=>{
    cross.hidden=!marker;
    if(marker) {
      cross.style.left=100*(marker.x+.5)/canvas.width+"%";
      cross.style.top=100*(marker.y+.5)/canvas.height+"%";
    }
  };
  position(point);
  return {wrap,position};
}
export const cueLabel=m=>title(m.cue)+" · pixel "+m.x+", "+m.y+" · "+m.width+" × "+m.height;

export function cueEditor(limits,canvas,frame,changed) {
  const {wrap,position}=markedFrame(canvas);
  const cue=select([["","No marker"],...limits.image_cues.map(k=>[k,title(k)])]);
  const {width,height}=canvas;
  const pixel=length=>input("number",{min:0,max:length-1,required:true,step:1});
  const x=pixel(width),y=pixel(height);
  const controls=group(p("Tap the image or enter pixels from the top left. X 0–"+(width-1)+" · Y 0–"+(height-1)),
    line(field("Pixel X",x),field("Pixel Y",y)));
  let value;
  function update(event) {
    controls.hidden=x.disabled=y.disabled=!cue.value;
    wrap.classList.toggle("marking",!!cue.value);
    value=!cue.value?null:(x.validity.valid && y.validity.valid)?
      {cue:cue.value,width,height,x:x.valueAsNumber,y:y.valueAsNumber,frame_sha256:frame}:undefined;
    position(value);
    if(event) changed();
  }
  cue.onchange=x.oninput=y.oninput=update;
  canvas.onclick=event=>{
    if(!cue.value) return;
    const box=canvas.getBoundingClientRect();
    x.value=Math.min(width-1,Math.max(0,Math.floor((event.clientX-box.left)*width/box.width)));
    y.value=Math.min(height-1,Math.max(0,Math.floor((event.clientY-box.top)*height/box.height)));
    update(event);
  };
  update();
  return {body:group(wrap,field("Visual cue",cue),controls),value:()=>value};
}

async function preview(file,limits,prior) {
  if(!file || !file.size || file.size>limits.image_bytes) throw Error("image-size");
  const raw=await file.arrayBuffer();
  const [media,width,height]=imageHeader(new DataView(raw));
  if(!width || !height || width>8192 || height>8192 || width*height>limits.image_pixels)
    throw Error("image-size");
  const sha256=await fingerprint(raw);
  const metadata={sha256,width,height,media,bytes:raw.byteLength};
  if(prior && Object.entries(metadata).some(([k,v])=>prior[k]!==v)) throw Error("image-mismatch");
  const bitmap=await createImageBitmap(new Blob([raw],{type:media})).catch(()=>{throw Error("image-header");});
  try {
    const w=bitmap.width,h=bitmap.height;
    requireImage((w===width && h===height) || (w===height && h===width));
    const edge=limits.preview_edge,limit=Math.max(edge,w,h);
    const length=v=>Math.max(1,Math.floor((v*edge+Math.floor(limit/2))/limit));
    const canvas=el("canvas","still");
    canvas.width=length(w);
    canvas.height=length(h);
    canvas.setAttribute("role","img");
    canvas.setAttribute("aria-label","Operator-selected inspection image, unverified");
    const ctx=canvas.getContext("2d");
    ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
    const frame=await fingerprint(ctx.getImageData(0,0,canvas.width,canvas.height).data);
    if(prior?.marker && (prior.marker.frame_sha256!==frame || prior.marker.width!==canvas.width ||
       prior.marker.height!==canvas.height)) throw Error("preview-mismatch");
    return {metadata,canvas,frame};
  } finally {bitmap.close();}
}

export function inspection(u,prior,product=null,subject=null) {
  const limits=u.directory;
  const asset=prior?.asset || subject || u.selected;
  const saved=prior && prior.state!=="review-required";
  const [pick,chooser]=fileEntry("Inspection still","image/png,image/jpeg");
  const photo=group(),summary=p("PNG or JPEG · Up to 6 MiB and 12 megapixels. Review only trusted files.");
  const next=cta(prior?"Record assessment":"Index fingerprint",null);
  next.type="submit";
  const ref=input("text",{maxLength:32,pattern:"[A-Za-z][A-Za-z0-9_\\-]{0,31}",required:true,placeholder:"Inspection-012"});
  const capture=input("datetime-local",{required:true,min:"2000-01-01T00:00",step:".001",
    max:new Date(u.doc.now).toISOString().slice(0,-1)});
  const uncertainty=input("number",{required:true,min:0,max:86400000,step:1});
  const decision=select([["","Select an assessment"],["refer","Refer for assessment"],["inconclusive","Inconclusive"]]);
  decision.required=true;
  const [approval,ok]=checkbox(prior?"I reviewed this local image and authorize this note.":"I am authorized to index this image for this asset.");
  ok.required=true;
  const form=el("form","group",p(u.asset(asset).name+" · "+asset+" · Observed export"),
    (product || prior?.product) ? p("Capture source · "+(product?.name || prior.product)) : null,
    note("The image stays in this browser. This workspace receives a fingerprint and review details. Keep the original separately."),
    prior?facts([["Reference",prior.reference],["Capture",date(prior.captured_at)]]):p("File reference time · "+date(u.doc.now)),
    pick,summary,photo);
  if(saved) form.append(p(cueLabel(prior.marker)));
  else if(prior) form.append(field("Assessment",decision));
  else form.append(field("Capture time (UTC)",capture),field("Clock uncertainty (ms)",uncertainty),
    field("Inspection reference",ref));
  if(!saved) form.append(note("An assessment cannot dispatch work, verify damage or change equipment state."),approval,next);
  let ready=null, seq=0, editor;
  next.disabled=true;
  const changed=()=>{ok.checked=false;next.disabled=true;};
  for(const ctl of [decision,capture,ref,uncertainty]) ctl.oninput=changed;
  ok.onchange=()=>{next.disabled=!ok.checked || !ready;};
  chooser.addEventListener("change",async()=>{
    const token=++seq;
    ready=null;editor=null;
    ok.checked=false;ok.disabled=true;next.disabled=true;photo.replaceChildren();
    summary.textContent="Checking this file locally…";
    try {
      const {metadata,canvas,frame}=await preview(chooser.files[0],limits,prior);
      if(token!==seq || !form.isConnected) return;
      ready=metadata;
      summary.textContent=prior?"Matches the indexed fingerprint.":"Keep this file for the assessment.";
      if(saved) photo.append(markedFrame(canvas,prior.marker).wrap);
      else if(prior) {
        editor=cueEditor(limits,canvas,frame,changed);
        photo.append(editor.body);
      } else photo.append(canvas);
      photo.append(el("code","",metadata.sha256));
    } catch(error) {
      if(token!==seq || !form.isConnected) return;
      summary.textContent=error.message==="image-size"?"Use up to 6 MiB, 12 megapixels and 8192 pixels per side.":
        error.message==="image-mismatch"?"The file does not match. Review is held.":
        error.message==="preview-mismatch"?"The file matches but its rendering differs. Marker withheld.":
        "Cannot read this still. Use a supported, nonanimated PNG or JPEG.";
    } finally {
      if(token===seq) ok.disabled=!ready;
    }
  });
  ok.disabled=true;
  form.onsubmit=e=>{
    e.preventDefault();
    if(saved || !ready || !ok.checked || !form.isConnected) return;
    const marker=editor?.value();
    if(prior && marker===undefined) return;
    if(prior) u.act({kind:"assess-image",job:prior.id,confirmed:true,evidence:prior.evidence,
      sha256:ready.sha256,decision:decision.value,...(marker?{marker}:{})});
    else u.act({kind:"index-image",asset,confirmed:true,...ready,reference:ref.value,
      ...(product?{capture:product.listing}:{}),
      captured_at:capture.valueAsNumber,uncertainty_ms:uncertainty.valueAsNumber});
  };
  u.dialog(saved?"Review visual cue":prior?"Assess inspection":"Local inspection photo",form);
}

export function evidence(u,a) {
  const records=u.report.inspections.filter(record=>record.asset===a.id);
  const box=group(el("h3","heading","Inspection evidence"));
  if(u.report.inspections.length<u.directory.image_count)
    box.append(button("Index local photo",()=>inspection(u),"secondary","folder"));
  else box.append(note("This record has reached its inspection index limit.",true));
  for(const entry of records) {
    const item=group(line(text(entry.reference),text(title(entry.state))),
      entry.capture?button(entry.product,()=>u.provider(entry.capture),"link maker-link","camera","next"):null,
      p(date(entry.captured_at)+" · ±"+entry.uncertainty_ms+" ms"),
      el("code","",entry.sha256));
    if(entry.state==="review-required")
      item.append(cta("Assess local image",()=>inspection(u,entry)));
    if(entry.marker) item.append(p(cueLabel(entry.marker)),
      button("View marked image",()=>inspection(u,entry),"secondary","folder"));
    item.append(button("Save inspection note",()=>save("mog-inspection.json",{head:u.record.head,
      note:entry,authenticated_history:false,operational_authority:false}),"link","save"));
    box.append(item);
  }
  return box;
}
