// All lookups are local to this workspace. Only published keys can open a product.
import {icon} from "./twin-icons.js";
import {el,text,p,button,item,select,fillSelect} from "./twin-ui.js";

function highlights(rows,art,open) {
  const track=el("div","features");
  const dots=el("div","feature-steps");
  const rail=el("section","highlights",track,dots);
  rail.setAttribute("aria-label","Featured products");
  const slides=[];
  function reflect() {
    const index=Math.round(track.scrollLeft/(track.scrollWidth-track.clientWidth) || 0);
    slides.forEach(({dot},i)=>fillSelect(dot,i===index));
  }
  function show(i,focus=false) {
    const slide=slides[i];
    if (!slide) return;
    track.scrollLeft=slide.card.offsetLeft-slides[0].card.offsetLeft;
    if (focus) slide.card.focus({preventScroll:true});
    reflect();
  }
  for (const [orgId,productId] of [["tesla","megapack"],["skydio","x10"]]) {
    const org=rows.find(x=>x.id===orgId);
    const product=org?.products.find(x=>x.id===productId);
    if (!product) continue;
    const name=org.name+" "+product.name;
    const card=button(el("span","feature-copy",
      el("span","feature-brand",art.mark(org,true),org.name),
      el("strong","",product.name),text(product.description,"feature-description"),
      el("span","feature-action","View product",icon("arrow"))),
    ()=>open(org,product),"feature");
    card.prepend(art.scene(product));
    card.setAttribute("aria-label","View product, "+name);
    const i=slides.length;
    const dot=button("",()=>show(i));
    dot.setAttribute("aria-label","Show "+name);
    fillSelect(dot,!i);
    card.onkeydown=e=>{
      if (e.key==="ArrowRight" || e.key==="ArrowLeft") {
        e.preventDefault();
        show(i+(e.key==="ArrowRight"?1:-1),true);
      }
    };
    slides.push({card,dot});
    track.append(card);
    dots.append(dot);
  }
  track.addEventListener("scroll",reflect,{passive:true});
  dots.hidden=slides.length<2;
  return rail;
}

function matches(org,term) {
  if (!term) return true;
  const fields=[org.name,org.focus,org.category,org.description,
    ...org.products.flatMap(p=>[p.name,p.description]),
    ...org.assets.flatMap(a=>[a.name,a.id,a.product]),
    ...org.photos.flatMap(r=>[r.reference,r.product,r.asset])];
  return fields.some(s=>s?.toLowerCase().includes(term));
}

function evidence(org) {
  const count=(n,label)=>n?n+" "+label+(n===1?"":"s"):"";
  return [count(org.assets.length,"asset"),count(org.photos.length,"photo")].filter(Boolean).join(" · ");
}

export function catalog(rows,art,open,refresh,resetSearch) {
  const categories=[...new Set(rows.map(org=>org.category))].sort();
  const category=select([["","All categories"],...categories.map(c=>[c,c])],"","Company category");
  const current=text("All categories");
  current.setAttribute("aria-hidden","true");
  const picker=el("label","category",current,icon("down"),category);
  const site=fillSelect(button("At this site",()=>{
    fillSelect(site,site.getAttribute("aria-pressed")!=="true");
    refresh();
  },"site-filter","site"),false);
  const controls=el("div","catalog-controls",picker,site);
  const heading=el("h2","","Company directory");
  const status=el("span","sr");
  status.setAttribute("role","status");
  const header=el("div","catalog-header",heading,controls,status);
  const body=el("section","catalog",header);
  body.setAttribute("aria-label","Company directory");
  category.onchange=()=>{current.textContent=category.selectedOptions[0].textContent;refresh();};
  // A company can appear far down a site list. Restore keyboard position by
  // object identity, without putting a private manufacturer label in history.
  let featured,previous;
  function clear() {
    category.value="";
    current.textContent=category.options[0].textContent;
    fillSelect(site,false);
    resetSearch();
  }
  function render(list,query,selected,browsing) {
    const term=query.trim().toLowerCase();
    const local=browsing && site.getAttribute("aria-pressed")==="true";
    const filter=browsing && category.value;
    const results=rows.filter(org=>(!filter || org.category===filter) &&
      (!local || org.assets.length || org.photos.length) && matches(org,term));
    if (browsing) {
      if (!featured) {
        featured=highlights(rows,art,open);
        body.prepend(featured);
      }
      featured.hidden=!!(term || filter || local || !featured.querySelector(".feature"));
      status.textContent=results.length+(results.length===1?" company":" companies");
    }
    let returning;
    list.replaceChildren();
    for (const org of results) {
      const choose=()=>{
        if (browsing) previous=org;
        open(org);
      };
      const copy=local?evidence(org):org.focus;
      const row=browsing?button(el("span","row-label",el("strong","",org.name),el("small","",copy)),
        choose,"company-row listing"):fillSelect(item(org.name,copy,choose,null,"company-row"),selected===org);
      row.prepend(art.mark(org,true));
      row.querySelector("strong").dir="auto";
      if (browsing) row.append(text("View","view-action"));
      list.append(row);
      if (browsing && org===previous) returning=row;
    }
    if (!results.length) {
      const empty=p(local && !term && !filter?"No companies have assets or inspection photos at this site.":
        "No matches. Try a different company or product.");
      list.append(el("div","catalog-empty",empty,button("Clear filters",browsing?clear:resetSearch,"link")));
    }
    if (browsing) previous=null;
    return returning;
  }
  return {body,render};
}
