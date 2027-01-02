import {icon} from "./twin-icons.js";
import {$,el,text,p,button,item,input,field,line,group,save,read,cta,fillSelect,note,facts,
  checkbox,title,value,select,fileEntry,date} from "./twin-ui.js";

const order=["register/v1","dnp-analog/v1","serial-asdu/v1","solar/v1","ua/v1","concept"];
const symbols={Station:"platform",Facility:"server",Robotics:"drone",Energy:"sun"};
const pretty = r=>({
  "loop/v1":"4–20 mA", "contact/v1":"Dry contact","register-block/v1":"Modbus block",
  "serial-group/v1":"IEC 60870-5-101 group","charging-16/v1":"OCPP 1.6J","charging-201/v1":"OCPP 2.0.1",
  "robot-battery/v1":"ROS 2 battery","robot-temperature/v1":"ROS 2 temperature",
  "flight-pack/v1":"MAVLink battery",
})[r.id] || r.protocol;

function addition(u,body,view,result) {
  const r=view.receipt, asset=u.asset(r.asset), base=u.record;
  if (r.fictional || u.facility.facility==="Fictional profile") return;
  let reason;
  if(u.record.steps.length || u.facility.site.revision!=="mog.hardware/v1")
    reason="Exported history is preserved. Use a new site to combine readings.";
  else if(u.doc.lane!==r.lane)
    reason="Keep this source separate. The current inventory uses another data lane.";
  else if(view.record.facility.site.now>u.doc.now)
    reason="The source is later than the site clock. Open it separately.";
  else if(asset && (asset.name!==body.name || asset.kind!==body.family))
    reason="This ID already has another name or family. Review the identity before adding a point.";
  if(reason) {result.append(p(reason,"small muted"));return;}
  const mode=asset?"additional-point":"new-asset";
  const review=button("Review site addition",()=>{
    const [consent,accepted]=checkbox("I confirm this file and inventory association.");
    const apply=cta(asset?"Add reading":"Add asset",()=>u.run(async()=>{
      if(!accepted.checked) throw Error("unconfirmed");
      if(u.record.head!==base.head) throw Error("stale-record");
      const next=await u.api("incorporate",{record:base,before:base.head,mapping:body,
        expected:r.sha256,mode,confirmed:true});
      const receipt=next.receipt;
      if(receipt.before!==base.head || receipt.mapping!==r.sha256 || receipt.connected!==false ||
        receipt.basis!==next.record.head) throw Error("record-mismatch");
      u.close();
      u.load(next,true);
      u.select(receipt.asset,receipt.point);
      u.notify(receipt.usable_at_site_time?"Inventory updated. Export the new record to keep it.":
        "Reading withheld at site time · "+title(receipt.state),!receipt.usable_at_site_time);
    }));
    apply.disabled=true;
    accepted.onchange=()=>{apply.disabled=!accepted.checked;};
    u.dialog("Review site addition",facts([["Site",u.doc.name],["Site time",date(u.doc.now)],
      ["Lane",title(r.lane)],["Asset",r.asset+" · "+body.name],["Equipment",title(body.family)],
      ["Change",asset?"Additional reading":"New unverified asset"],["File",body.reference],
      ["File SHA-256",el("code","",r.file_sha256)]]),
      note("A separate file monitor will be added. Freshness is recalculated at site time. No points or controls will be replaced."),
      p("Locations and dependencies are preserved. Custom placements use a general site view."),
      button("Save original record",u.exportRecord,"link","save"),consent,apply);
  },"secondary","assets");
  result.append(review);
}

export function settings(u) {
  const root=$("settings");
  const {connectors}=u.directory;
  const readers=new Map(connectors.readers.map(x=>[x.id,x]));
  const entries=[...order,...[...readers.keys()].filter(k=>!order.includes(k))];
  const query=input("search",{placeholder:"Search connectors"});
  query.setAttribute("aria-label","Search connectors");
  const category=select(["All protocols","Station","Energy","Facility","Robotics","Concept"].map(k=>[k,k]),
    "All protocols","Filter connectors");
  const list=el("div","connector-list");
  const detail=el("section","binding");
  detail.setAttribute("aria-label","Connector form");
  const reset=button("All connectors",()=>{root.classList.remove("selected");query.focus();},"link mobile","back");
  const nav=el("div","library",el("h2","","Connectors"),p("Choose a profile to map a local file."),
    el("div","search",icon("find"),query),el("div","search",icon("filter"),category),list);
  root.replaceChildren(el("div","settings-title",el("h1","","Settings"),text("Offline connectors")),nav,detail);
  let current="register/v1", visualization=null, generation=0, mount;
  function pause() {
    generation++;
    visualization?.destroy();visualization=null;
  }
  function draw() {
    pause();
    const token=generation;
    if (!mount || root.hidden) return;
    import("./twin-coil.js").then(({coil})=>{
      if (token===generation) visualization=coil(mount,current==="concept");
    }).catch(()=>{if (token===generation) mount.classList.add("illustration");});
  }
  function library() {
    const search=query.value.trim().toLowerCase();
    list.replaceChildren();
    for(const key of entries) {
      const r=readers.get(key), concept=!r;
      const name=concept?"Iron Man Arc Reactor":pretty(r);
      const copy=concept?"Fictional · No driver":r.fragment;
      const cat=concept?"Concept":r.category;
      if (category.value!=="All protocols" && cat!==category.value) continue;
      if (![name,copy,cat,r?.protocol,r?.version,key].join(" ").toLowerCase().includes(search)) continue;
      const glyph=concept?"cube":key==="register/v1"?"assets":key==="ua/v1"?"server":symbols[cat];
      const option=item(name,copy,()=>{
        if (current!==key) {current=key; render();}
        root.classList.add("selected");detail.scrollTop=0;
        for(const b of list.children) fillSelect(b,b===option);
        detail.querySelector("h2").focus({preventScroll:true});
      },glyph,concept?"concept":"");
      list.append(fillSelect(option,current===key));
    }
    if (!list.children.length) list.append(p("No matching readers. Check the protocol or filter."));
  }
  function render() {
    const concept=current==="concept";
    const reader=readers.get(current) || readers.get("loop/v1");
    const heading=el("h2","",concept?"Iron Man Arc Reactor":pretty(reader));
    heading.tabIndex=-1;
    const noteText=concept?"Fictional profile. No device integration.":reader.protocol+" · "+reader.version+" · File only";
    mount=el("div","connector-art");
    mount.setAttribute("aria-hidden","true");
    const hero=el("div","connector-hero",el("div","hero-copy",heading,p(noteText)),mount);
    const id=input("text",{required:true,placeholder:"e.g., TX-01",maxLength:32,pattern:"[A-Za-z][A-Za-z0-9_\\-]{0,31}"});
    const name=input("text",{required:true,placeholder:concept?"e.g., Arc Reactor (Lab)":"e.g., Main transformer",maxLength:64});
    const evidence=input("text",{required:true,placeholder:"e.g., LabNote-001",maxLength:32,pattern:id.pattern});
    const fam=select((concept?["unclassified"]:connectors.families).map(k=>[k,title(k)]),
      concept?"unclassified":"external-monitor");
    fam.disabled=concept;
    const which=select([...readers.values()].map(r=>[r.id,r.protocol+" · "+r.version+" · "+r.fragment]),reader.id);
    which.disabled=!concept;
    const [files,source]=fileEntry("Local record");
    const [label,permitted]=checkbox("I am authorized to review this file.");
    permitted.required=true;
    const result=el("section","mapping-result");
    result.setAttribute("aria-live","polite");
    const use=button("Use sample",useSample,"link");
    const template=button("Save template",()=>save("mog-reader.json",readers.get(which.value).sample),"link","save");
    const info=el("div","reader-info");
    const validate=cta("Validate mapping",null);
    validate.type="submit";
    validate.disabled=true;
    const form=el("form","mapping",field("Asset ID",id),field("Display name",name),field("Equipment family",fam),
      field("File reader",which),field("Evidence reference",evidence),
      el("div","entry",text("Local record"),files),line(use,template),info,
      el("div","validate",label,validate));
    let example=null;
    function invalidate() {
      result.replaceChildren();permitted.checked=false;validate.disabled=true;
    }
    function describe() {
      const selected=readers.get(which.value);
      info.textContent=selected.fragment+" · UTF-8 JSON up to 32 KiB · No credentials or endpoints.";
    }
    function useSample() {
      source.value="";
      example=readers.get(which.value).sample;
      files.querySelector("span").textContent="Built-in synthetic record";
      if(!id.value) id.value="Lab-01";
      if(!name.value) name.value=concept?"Arc Reactor (Lab)":"Training monitor";
      if(!evidence.value) evidence.value="Sample-01";
      invalidate();
    }
    for(const field of [name,id,evidence,fam]) field.oninput=invalidate;
    permitted.onchange=()=>{validate.disabled=!permitted.checked;};
    which.onchange=()=>{
      invalidate();example=null;source.value="";
      files.querySelector("span").textContent="Choose a local file";
      describe();
    };
    source.addEventListener("change",()=>{example=null;invalidate();});
    describe();
    form.onsubmit=e=>{
      e.preventDefault();
      u.run(async()=>{
        result.replaceChildren();
        if (!permitted.checked) throw Error("file-authorization-required");
        const body={option:current,reader:which.value,id:id.value,name:name.value.trim(),family:fam.value,
          reference:evidence.value,authorized:true};
        form.inert=true;
        try {
          body.file=example?JSON.stringify(example):await read(source,connectors.max_file_bytes);
          const view=await u.api("mapping",body);
          const receipt=view.receipt;
          const signal=view.report.signals[0], point=view.record.facility.site.points[0];
          const when=view.record.facility.site.now;
          result.append(note(receipt.usable_at_file_time?"File mapped. No device connected.":
            "Reading withheld · "+title(receipt.state),!receipt.usable_at_file_time),
            facts([["Asset",receipt.asset],["Lane",title(receipt.lane)],["As of",date(when)],
              ["Reading",signal.usable?value(signal.latest.milli,point.unit):"Unavailable"],
              ["Receipt",el("code","",receipt.sha256)]]),
            line(button("Save receipt",()=>save("mog-mapping.json",receipt),"link","save"),
              button("Open mapped asset",()=>{
                if (!u.discard()) return;
                u.load(view,true);
              },"link",null,"arrow")));
          addition(u,body,view,result);
          result.tabIndex=-1;result.focus();
        } finally {form.inert=false;permitted.checked=false;validate.disabled=true;}
      });
    };
    const separate=concept || u.facility.facility==="Fictional profile";
    detail.replaceChildren(reset,hero,form,result,p(separate?
      "Fictional profiles stay in a separate inventory. No device connection or writes.":
      "Review separately or confirm a compatible site addition. No device connection or writes.","small muted"));
    draw();
  }
  query.oninput=library;
  category.onchange=library;
  library();render();
  return {pause,resume(){if(!visualization)draw();},destroy(){pause();root.classList.remove("selected");}};
}
