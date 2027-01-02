import {artwork} from "./twin-brands.js";
import {catalog} from "./twin-catalog.js";
import {companies,companyPage,productHeader,capturePage} from "./twin-companies.js";
import {icon} from "./twin-icons.js";
import {$,el,text,p,button,item,input,field,line,save,read,cta,fillSelect,note,facts,
  checkbox,title,value,select,fileEntry,date} from "./twin-ui.js";

const order=["register/v1","dnp-analog/v1","serial-asdu/v1","solar/v1","ua/v1","concept"];
const symbols={Station:"platform",Facility:"server",Robotics:"drone",Energy:"sun"};
const pretty = r=>({
  "loop/v1":"4–20 mA", "contact/v1":"Dry contact","register-block/v1":"Modbus block",
  "serial-group/v1":"IEC 60870-5-101 group","charging-16/v1":"OCPP 1.6J","charging-201/v1":"OCPP 2.0.1",
  "robot-battery/v1":"ROS 2 battery","robot-temperature/v1":"ROS 2 temperature",
  "flight-pack/v1":"MAVLink battery",
})[r.id] || r.protocol;

const stark="stark-industries";

function separate(u) {
  return ["Fictional profile","Separate inventory"].includes(u.facility.facility) ||
    u.doc.assets.some(a=>a.manufacturer==="Stark Industries");
}

function hasHistory(u) {
  return u.record.steps.length>0 || u.facility.site.revision!=="mog.hardware/v1";
}

function identity(r) {
  return r.listing?[["Manufacturer",r.manufacturer],["Product",r.product]]:[];
}

function addition(u,body,view,result) {
  const r=view.receipt, asset=u.asset(r.asset), base=u.record;
  if (r.fictional || separate(u)) return;
  let reason;
  if(hasHistory(u))
    reason="Exported history is preserved. Use a new site to combine readings.";
  else if(u.doc.lane!==r.lane)
    reason="Keep this source separate. The current inventory uses another data lane.";
  else if(view.record.facility.site.now>u.doc.now)
    reason="The source is later than the site clock. Open it separately.";
  else if(asset && (asset.name!==body.name || asset.kind!==body.family))
    reason="This ID already has another name or family. Review the identity before adding a point.";
  else if (asset && r.listing && (r.manufacturer!==asset.manufacturer || r.product!==asset.product))
    reason="The manufacturer or product differs from this asset’s inventory record. Review it separately.";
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
      ["Lane",title(r.lane)],["Asset",r.asset+" · "+body.name],["Equipment",title(body.family)],...identity(r),
      ["Change",asset?"Additional reading":"New unverified asset"],["File",body.reference],
      ["File SHA-256",el("code","",r.file_sha256)]]),
      note("A separate file monitor will be added. Freshness is recalculated at site time. No points or controls will be replaced."),
      p("Locations and dependencies are preserved. Custom placements use a general site view."),
      button("Save original record",u.exportRecord,"link","save"),consent,apply);
  },"secondary","assets");
  result.append(review);
}

// Every product uses an explicitly selected, existing reader. No brand selects a transport.
function mapping(u,readers,reader,product) {
  const {connectors}=u.directory;
  const concept=product?.listing.company===stark;
  const id=input("text",{required:true,placeholder:concept?"e.g., AR-01":"e.g., TX-01",
    maxLength:32,pattern:"[A-Za-z][A-Za-z0-9_\\-]{0,31}"});
  const name=input("text",{required:true,placeholder:"e.g., Main transformer",value:product?.name || "",maxLength:64});
  const evidence=input("text",{required:true,placeholder:"e.g., Record-01",maxLength:32,pattern:id.pattern});
  const family=product?null:select(connectors.families.map(k=>[k,title(k)]),"external-monitor");
  const options=[...readers.values()].map(r=>[r.id,r.protocol+" · "+r.version+" · "+r.fragment]);
  if(product) options.unshift(["","Select a file reader"]);
  const which=select(options,reader?.id || "");
  which.required=true;
  which.disabled=!product;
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
  const form=el("form","mapping",field("Asset ID",id),field("Display name",name),
    family && field("Equipment family",family),field("File reader",which),field("Evidence reference",evidence),
    el("div","entry",text("Local record"),files),line(use,template),info,el("div","validate",label,validate));
  let example=null;
  function invalidate() {
    result.replaceChildren();permitted.checked=false;validate.disabled=true;
  }
  function describe() {
    const selected=readers.get(which.value);
    template.disabled=use.disabled=source.disabled=!selected;
    permitted.disabled=!selected || !(example || source.files.length);
    const hint="UTF-8 JSON up to 32 KiB · No credentials or endpoints.";
    info.textContent=selected?selected.fragment+" · "+hint:hint;
  }
  function useSample() {
    source.value="";
    example=readers.get(which.value).sample;
    files.querySelector("span").textContent="Synthetic record";
    if(!id.value) id.value=concept?"AR-01":product?"Asset-01":"Lab-01";
    if(!name.value) name.value=product?.name || "Training monitor";
    if(!evidence.value) evidence.value="Sample-01";
    invalidate();describe();
  }
  for(const field of [name,id,evidence,family]) if(field) field.oninput=invalidate;
  permitted.onchange=()=>{validate.disabled=!permitted.checked;};
  which.onchange=()=>{
    invalidate();example=null;source.value="";
    files.querySelector("span").textContent="Choose a local file";
    describe();
  };
  source.addEventListener("change",()=>{example=null;invalidate();describe();});
  describe();
  form.onsubmit=e=>{
    e.preventDefault();
    u.run(async()=>{
      result.replaceChildren();
      if (permitted.disabled || !permitted.checked) throw Error("file-authorization-required");
      const body={option:concept?connectors.concept.id:which.value,reader:which.value,
        id:id.value,name:name.value.trim(),family:product?.family || family.value,
        reference:evidence.value,authorized:true};
      if(product) body.listing=product.listing;
      form.inert=true;
      try {
        body.file=example?JSON.stringify(example):await read(source,connectors.max_file_bytes);
        if(!form.isConnected) return;
        const view=await u.api("mapping",body);
        const receipt=view.receipt;
        const signal=view.report.signals[0], point=view.record.facility.site.points[0];
        const when=view.record.facility.site.now;
        result.append(note(receipt.usable_at_file_time?"File mapped. No device connected.":
          "Reading withheld · "+title(receipt.state),!receipt.usable_at_file_time),
          facts([["Asset",receipt.asset],...identity(receipt),["Lane",title(receipt.lane)],["As of",date(when)],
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
  return [form,result,p(concept || separate(u) || hasHistory(u)?"Separate inventory · File access only":
    "File access only · Review the asset before adding it to this site.","small muted")];
}

export function settings(u) {
  const root=$("settings");
  const {connectors}=u.directory;
  const readers=new Map(connectors.readers.map(x=>[x.id,x]));
  const entries=[...order,...[...readers.keys()].filter(k=>!order.includes(k))];
  const {rows,manufacturers}=companies(u);
  const registry=new Map(rows.filter(x=>x.id).map(x=>[x.id,x]));
  const arc=registry.get(stark).products[0];
  const art=artwork();
  const tabs=el("div","settings-tabs");
  tabs.setAttribute("role","group");
  tabs.setAttribute("aria-label","Settings sections");
  const orgTab=button("Companies",()=>go({org:chosen}),"");
  const readerTab=button("Connectors",()=>go({reader:current}),"");
  tabs.append(orgTab,readerTab);
  const search=input("search",{spellcheck:false,autocapitalize:"off"});
  const filter=select(["All protocols","Station","Energy","Facility","Robotics"].map(k=>[k,k]),
    "All protocols","Filter connectors");
  const list=el("div","connector-list");
  const protocols=el("div","search",icon("filter"),filter);
  const finder=el("div","search",icon("find"),search);
  const back=button("All companies",()=>go({org:chosen}),"link catalog-back","back");
  const nav=el("div","library");
  const directory=catalog(rows,art,(org,product)=>go({org,product,selected:true}),library,()=>{
    terms.companies=search.value="";
    library();search.focus();
  });
  const detail=el("section","binding");
  detail.setAttribute("aria-label","Company details");
  const mainHeading=el("h1","","Settings");
  mainHeading.tabIndex=-1;
  const titleRow=el("div","settings-title",mainHeading,tabs);
  root.replaceChildren(titleRow,directory.body,nav,detail);
  let chosen=registry.get(stark), current=order[0], mode, page, visualization, mount, generation=0;
  const terms={companies:"",connectors:""};
  function pause() {
    generation++;
    visualization?.destroy();visualization=null;
    const permission=detail.querySelector(".mapping .check input:checked");
    if(permission) {
      permission.checked=false;
      permission.onchange();
    }
  }
  function draw() {
    pause();
    const token=generation;
    if (!mount || root.hidden || !mount.clientWidth) return;
    import("./twin-coil.js").then(({coil})=>{
      if(token===generation) visualization=coil(mount,page.product===arc);
    }).catch(()=>{if (token===generation) mount.classList.add("illustration");});
  }
  function library() {
    if(mode==="companies") {
      return directory.render(list,search.value,chosen,!page.selected);
    }
    const query=search.value.trim().toLowerCase();
    list.replaceChildren();
    for(const key of entries) {
      const r=readers.get(key);
      const name=r?pretty(r):arc.name, copy=r?r.fragment:registry.get(stark).name;
      const cat=r?.category;
      if (filter.value!=="All protocols" && cat!==filter.value) continue;
      if (![name,copy,cat,r?.protocol,r?.version,key].join(" ").toLowerCase().includes(query)) continue;
      const glyph=!r?"reactor":key==="register/v1"?"assets":key==="ua/v1"?"server":symbols[cat];
      const option=item(name,copy,()=>go({reader:key,selected:true}),glyph);
      list.append(fillSelect(option,current===key));
    }
    if(!list.children.length) list.append(p("No matching readers. Check the protocol or filter."));
  }

  function writePath(route,replace) {
    const fragment=route.reader?"#connectors"+(route.reader==="concept" && route.selected?"/arc-reactor":""):
      route.selected && route.org.id?"#companies/"+route.org.id+(route.product?"/"+route.product.id:""):"#companies";
    if(location.hash!==fragment) history[replace?"replaceState":"pushState"](null,"",fragment);
    page.fragment=fragment;
  }

  function go(route,replace=false) {
    const reader=route.reader && readers.get(route.reader);
    const org=route.reader==="concept"?registry.get(stark):route.org;
    const product=route.reader==="concept"?arc:route.product;
    const next=route.reader?"connectors":"companies";
    if(next!==mode) {
      mode=next;
      const company=mode==="companies";
      fillSelect(orgTab,company);fillSelect(readerTab,!company);
      search.value=terms[mode];
      search.placeholder=company?"Search companies or products":"Search connectors";
      search.setAttribute("aria-label",search.placeholder);
      protocols.hidden=company;
      list.classList.toggle("companies",company);
      list.scrollTop=0;
    }
    if(route.reader) current=route.reader;
    else chosen=org;
    page={...route,product};
    writePath(route,replace);
    const heading=product?.name || org?.name || pretty(reader);
    // Never include a site-provided company name in browser history or the window title.
    const label=!route.selected?(route.reader?"Connectors":"Companies"):org && !org.id?"Companies":heading;
    page.title=label+" · MOG";
    document.title=page.title;
    const backToCompany=()=>go({org,selected:true});
    const mobile=button(route.reader?"All connectors":product?org.name:"All companies",()=>{
      if (product && !route.reader) backToCompany();
      else go(route.reader?{reader:current}:{org:chosen});
    },"mobile link","previous");
    const browse=mode==="companies" && !route.selected;
    root.classList.toggle("selected",!!route.selected);
    root.classList.toggle("browsing",browse);
    directory.body.hidden=!browse;
    detail.hidden=nav.hidden=browse;
    back.hidden=mode!=="companies";
    // Move the real search field and list. A hidden duplicate would leak stale results to keyboard users.
    if (browse) {
      titleRow.append(finder);
      directory.body.append(list);
    } else nav.replaceChildren(back,finder,protocols,list);
    detail.classList.toggle("branded",!!org);
    detail.setAttribute("aria-label",reader || product?.family?"Connector form":"Company details");
    const returning=library();
    mount=null;
    if (browse) {
      pause();
      detail.replaceChildren();
      root.scrollTop=directory.body.scrollTop=0;
      if (returning) returning.focus();
      else mainHeading.focus({preventScroll:true});
      return;
    }
    const pageBack=el("div","mobile-return",mobile,text("Local files only","muted"));
    if (product) {
      let illustration;
      if(product===arc) {
        mount=el("div","connector-art");
        illustration=el("div","arc-art",art.portrait(arc),mount);
      }
      const hero=productHeader(org,product,art,backToCompany,illustration);
      const parts=org.role==="provider"?[capturePage(u,product)]:mapping(u,readers,null,product);
      detail.replaceChildren(pageBack,hero,...parts);
    } else if(org) {
      const isolated=org.id===stark || separate(u) || hasHistory(u);
      detail.replaceChildren(pageBack,companyPage(u,org,art,p=>go({org,product:p,selected:true}),isolated));
    } else {
      mount=el("div","connector-art");
      const intro=el("div","hero-copy",el("h2","",pretty(reader)),
        p(reader.protocol+" · "+reader.version+" · File only"));
      detail.replaceChildren(pageBack,el("div","connector-hero",intro,mount),...mapping(u,readers,reader,null));
    }
    root.scrollTop=0;detail.scrollTop=0;
    const head=detail.querySelector("h2");
    head.tabIndex=-1;
    if (route.selected) head.focus({preventScroll:true});
    else mainHeading.focus({preventScroll:true});
    draw();
  }
  search.oninput=()=>{terms[mode]=search.value;library();list.scrollTop=0;};
  search.onkeydown=e=>{
    if(mode!=="companies" || e.isComposing || e.key!=="Enter") return;
    const matches=list.querySelectorAll(".company-row");
    if(matches.length===1) {e.preventDefault();matches[0].click();}
  };
  filter.onchange=library;
  function resume(request) {
    if (request?.manufacturer) {
      const org=manufacturers.get(request.manufacturer);
      go({org:org || chosen,selected:true});
    } else if(request?.listing) {
      const org=registry.get(request.listing.company);
      const product=org?.products.find(p=>p.id===request.listing.product);
      go({org:org || chosen,product:request.overview?null:product,selected:!!org});
    } else if (request?.fragment) {
      const [tab,key,slug,extra]=request.fragment.slice(1).split("/");
      if (tab==="connectors") {
        const active=key==="arc-reactor" && slug===undefined;
        go({reader:active?"concept":order[0],selected:active},true);
      } else {
        const org=extra===undefined && registry.get(key);
        const product=org?org.products.find(p=>p.id===slug):null;
        go({org:org || registry.get(stark),product,selected:!!org},true);
      }
    } else if(!page) go({org:chosen});
    else {
      document.title=page.title;
      writePath(page,false);
      draw();
    }
  }
  return {resume,pause,path:()=>page?.fragment,destroy(){pause();root.classList.remove("selected","browsing");art.destroy();}};
}
