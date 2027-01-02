// Directory navigation is local. Only the built-in listings can create a mapping.
import {icon} from "./twin-icons.js";
import {el,text,p,group,line,button,item,field,select,cta,title,fillSelect,assetIcon} from "./twin-ui.js";
import {inspection} from "./twin-evidence.js";

const subjectIcon=product=>product.id==="arc-reactor"?"reactor":!product.family?"camera":
  assetIcon(product.family);

export function companies(u) {
  const {revision,companies:catalogue}=u.directory.connectors.catalogue;
  const rows=catalogue.map(org=>({...org,assets:[],products:org.products.map(p=>({
    ...p,listing:{revision,company:org.id,product:p.id}
  }))}));
  const manufacturers=new Map(rows.map(c=>[c.name,c]));
  // Exact manufacturer labels only. Keep private inventory names out of URLs and the trusted registry.
  for(const a of u.assets.values()) {
    if(!a.manufacturer) continue;
    let org=manufacturers.get(a.manufacturer);
    if(!org) {
      org={name:a.manufacturer,focus:"Site inventory",description:"Equipment at "+u.doc.name,products:[],assets:[]};
      manufacturers.set(org.name,org);
      rows.push(org);
    }
    org.assets.push(a);
  }
  for (const org of rows) {
    org.photos=org.role==="provider"?u.report.inspections.filter(r=>r.provider===org.name):[];
  }
  return {rows,manufacturers};
}

export function directoryRows(list,orgs,selected,query,art,open) {
  const q=query.trim().toLowerCase();
  list.replaceChildren();
  for (const org of orgs) {
    const terms=[org.name,org.focus,org.description,...org.products.flatMap(p=>[p.name,p.description]),
      ...org.assets.flatMap(a=>[a.name,a.id,a.product])];
    if(!terms.some(s=>s?.toLowerCase().includes(q))) continue;
    const row=item(org.name,org.focus,()=>open(org),null,"company-row");
    row.prepend(art.mark(org,true));
    row.querySelector("strong").dir="auto";
    list.append(fillSelect(row,org===selected));
  }
  if (!list.children.length) list.append(p("No matches. Try a company or product name."));
}

export function companyPage(u,org,art,openProduct) {
  const titleNode=el("h2","",org.name);
  titleNode.dir="auto";
  const intro=el("div","company-intro",art.mark(org),titleNode,p(org.description));
  const hero=el("div","company-hero",intro,
    org.products.length?art.portrait(org.products[0]):null);
  const body=el("div","company-page",hero);
  if (org.products.length) {
    const list=el("section","product-list",el("h3","","Products"));
    for (const row of org.products) {
      const action=org.role==="provider"?"Review photos":"Map file";
      const product=button(el("span","row-label",el("strong","",row.name),el("small","",row.description)),
        ()=>openProduct(row),"product-row",subjectIcon(row));
      product.append(el("span","action",action,icon("arrow")));
      list.append(product);
    }
    body.append(list);
  }
  function section(name) {
    const node=el("section","company-inventory",line(el("h3","",name),
      el("span","current-site",icon("site"),u.doc.name)));
    body.append(node);
    return node;
  }
  if (org.role==="provider") {
    const photos=section("Inspection records");
    for (const r of org.photos) {
      photos.append(item(r.reference,r.product+" · "+r.asset+" · "+title(r.state),
        ()=>u.select(r.asset),"camera"));
    }
    if (!org.photos.length) photos.append(p("No images from this provider at this site."));
  }
  // Imported manufacturer labels and photo attribution are independent even when the names coincide.
  if (org.role!=="provider" || org.assets.length) {
    const inventory=section("Site inventory");
    for (const a of org.assets) {
      inventory.append(item(a.name,a.id+" · "+(a.product || title(a.kind)),()=>u.select(a.id),assetIcon(a.kind)));
    }
    if (!org.assets.length) inventory.append(p("No matching assets at this site."));
  }
  return body;
}

export function productHeader(org,product,art,back,illustration) {
  const company=button(org.name,back,"link product-back","previous");
  const attribution=el("p","attribution",text(org.role==="provider"?"Provider":"Manufacturer"),
    el("strong","",org.name));
  return el("div","product-hero",el("div","product-heading",company,art.mark(org),
    el("h2","",product.name),attribution),illustration || art.portrait(product));
}

export function capturePage(u,product) {
  const sites=()=>u.openCapture(product.listing);
  const contents=group(el("h3","","Inspection photos"),
    p("Choose the asset shown in your local JPEG or PNG. Only the fingerprint and review details are recorded."));
  contents.classList.add("capture-page");
  const assets=[...u.assets.values()].filter(a=>a.kind!=="nuclear-grid-boundary");
  if(u.doc.lane!=="observed-export" || !assets.length) {
    contents.append(p("Open an observed inventory with an eligible asset to index a photo."),
      button("Sites and files",sites,"secondary","folder"));
  } else if(u.report.inspections.length>=u.directory.image_count) {
    contents.append(p("This inventory has reached its image limit."),button("Sites and files",sites,"secondary","folder"));
  } else {
    const asset=select([["","Choose an asset"],...assets.map(a=>[a.id,a.name+" · "+a.id])]);
    const next=cta("Index local photo",()=>inspection(u,null,product,asset.value));
    next.disabled=true;
    asset.onchange=()=>{next.disabled=!asset.value;};
    contents.append(field("Inspected asset",asset),next);
  }
  return contents;
}
