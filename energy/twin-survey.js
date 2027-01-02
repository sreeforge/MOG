// Local point editing and measurement. No geocoding, navigation, tile or map service.
import {$,el,text,p,button,input,field,line,group,fileEntry,save,read,cta,fillSelect,note,facts,format,select} from "./twin-ui.js";

const mapFileLimit=96000;
const distance=mm=>format(mm/1000)+" m";
function coordinateFields(spec,values,step) {
  return spec.map(([name,min,max],i)=>field(name,input("number",{min,max,step,required:true,value:values[i]??""})));
}
function values(nodes) {
  return nodes.map(c=>c.querySelector("input").valueAsNumber);
}

export function surveyDialog(u) {
  const {survey}=u.facility;
  const positions=new Map(Object.entries(survey.positions));
  const key=u.selected, position=positions.get(key);
  const editable=u.record.steps.length===0;
  const summary=facts([["Asset",key],["East, north, up",position?position.map(x=>format(x/1000)).join(", ")+" m":"Unplaced"],
    ["Survey",survey.reference],["Uncertainty",distance(survey.uncertainty_mm)],
    ["Origin",survey.origin?survey.origin.join(", "):"Local only"]]);
  const tabs=el("div","tabs survey-tabs"),body=group();
  function apply(next) {
    const receipt=u.receipt;
    u.close();
    u.load(next,true);
    if(receipt && receipt.site_sha256===next.report.site_sha256) u.receipt=receipt;
    u.select(key);
  }
  function editor(axes,saveLabel,transform) {
    const reference=input("text",{required:true,maxLength:120,placeholder:"Survey identifier or assumptions"});
    const uncertainty=input("number",{required:true,min:0,max:10000000,step:1,
      value:positions.size?survey.uncertainty_mm:""});
    const submit=cta(saveLabel,null);
    const form=el("form","group",el("div","axes",...axes),field("Survey reference",reference),
      field("Uncertainty (mm)",uncertainty),submit);
    submit.type="submit";
    form.onsubmit=e=>{
      e.preventDefault();
      u.run(async()=>{
        const proposed={...survey,...transform(values(axes)),reference:reference.value.trim(),
                        uncertainty_mm:uncertainty.valueAsNumber};
        apply(await u.api("replay",{...u.facility,survey:proposed}));
      });
    };
    return form;
  }
  function edit() {
    const controls=coordinateFields([["East (m)",-2000,2000],["North (m)",-2000,2000],["Up (m)",-300,300]],
      position?.map(x=>x/1000) || [],.001);
    if(!editable) return [p("This exercise retains its survey. Open the original facility to edit positions.")];
    return [p("Enter local coordinates for "+u.asset(key).name+". Reference and uncertainty apply to the entire survey."),
      editor(controls,"Save position",xyz=>({positions:{...survey.positions,[key]:xyz.map(n=>Math.round(n*1000))}}))];
  }
  function exchange() {
    const parts=[];
    if(survey.origin && positions.size) parts.push(button("Export GeoJSON",()=>u.run(async()=>{
      save("mog-facility.geojson",await u.api("map",u.record),"application/geo+json");
    }),"secondary","save"),
    button("Export positions only",()=>u.run(async()=>{
      save("mog-positions.geojson",await u.api("points",u.record),"application/geo+json");
    }),"secondary","save"),
    button("Save 3D GIS package",()=>u.run(async()=>{
      const packet=await u.api("tiles",u.record);
      const raw=Uint8Array.from(atob(packet.archive),v=>v.charCodeAt(0));
      const sha=await crypto.subtle.digest("SHA-256",raw);
      const digest=Array.from(new Uint8Array(sha),n=>n.toString(16).padStart(2,"0")).join("");
      if(digest!==packet.sha256 || packet.basis!==u.record.head || packet.operational_authority!==false)
        throw Error("record-mismatch");
      save("mog-site.zip",new Blob([raw],{type:"application/zip"}));
    }),"secondary","save"),
    p("Contains asset IDs, location data and logical links. Keep the ZIP private. Extract it locally to review the 3D Tiles scene.","muted small"));
    if (!editable) return [...parts,p("Reopen the original facility to edit positions. This exercise retains its survey.")];
    const controls=coordinateFields([["Longitude (°)",-180,180],["Latitude (°)",-85,85],
      ["Ellipsoid height (m)",-1000,12000]],survey.origin || [],"any");
    if (positions.size) {
      parts.push(p("Setting a WGS 84 origin assigns geographic coordinates to every placed asset."),
        editor(controls,"Set survey origin",origin=>({origin})));
      if(survey.origin) parts.push(button("Remove geographic origin",()=>u.run(async()=>{
        apply(await u.api("replay",{...u.facility,survey:{...survey,origin:null}}));
      }),"secondary"));
    } else parts.push(p("Place an asset before setting the geographic origin."));
    const [pick,source]=fileEntry("Import point features",".geojson,.json");
    parts.push(p("A site-bound GeoJSON import replaces all placements. Export your current record first."),
      p("For large surveys use Export positions only. Links are regenerated from the inventory.","muted small"),pick,
      button("Import positions",()=>u.run(async()=>{
        if (source.files[0]?.size>mapFileLimit) throw Error("survey-size");
        const raw=await read(source,mapFileLimit);
        // Count escaped UTF-8 with the record, keeping the original text for strict server parsing.
        const body=JSON.stringify({record:u.record,map:raw});
        if (new TextEncoder().encode(body).length>u.directory.max_bytes) throw Error("survey-size");
        apply(await u.api("place",body));
      }),"secondary","upload"));
    return parts;
  }
  function compare() {
    if(!position || positions.size<2) return [p("Place this asset and at least one other to measure a separation.")];
    const rows=[...positions.keys()].filter(id=>id!==key).sort().map(id=>[id,id+" · "+u.asset(id).name]);
    const target=select(rows);
    const result=group();
    result.setAttribute("aria-live","polite");
    target.onchange=()=>result.replaceChildren();
    return [field("Measure to",target),cta("Measure separation",()=>u.run(async()=>{
      const m=await u.api("distance",{record:u.record,start:key,end:target.value});
      if(target.value!==m.end || m.survey_sha256!==u.report.spatial.survey_sha256) return;
      result.replaceChildren(facts([["Straight line",distance(m.straight_mm)],["Horizontal",distance(m.horizontal_mm)],
        ["Height change",distance(m.delta_mm[2])]]),p("Point uncertainty is the stated value for each endpoint. The drawing is symbolic."),
        button("Save measurement",()=>save("mog-distance.json",m),"secondary","save"));
    })),result];
  }
  const choices=[["Position",edit],["Measure",compare],["GeoJSON",exchange]];
  function show(index) {
    u.notify();
    for (const [n,tab] of [...tabs.children].entries()) fillSelect(tab,n===index);
    body.replaceChildren(...choices[index][1]());
  }
  choices.forEach(([name],i)=>tabs.append(button(name,()=>show(i))));
  show(position?2:0);
  u.dialog("Site coordinates",summary,tabs,body,
    note("Symbols and links show relationships only. Never use for navigation or clearance."));
  $("dialog").scrollTop=0;
}
