import {icon} from "./twin-icons.js";

export const $ = id => document.getElementById(id);
export const title = key => String(key ?? "Unknown").replaceAll(/[-_]/g," ").replace(/^./,x=>x.toUpperCase());
// Keep the exact UTC observation time. Only omit trailing fields that are zero.
export const date = ms => new Date(ms).toISOString().slice(0,ms%1000?23:ms%60000?19:16).replace("T"," ")+" UTC";
export const time = ms => new Date(ms).toISOString().slice(11,16);
export const unit = u => u === "C" ? "°C" : u;
export const format = x => x.toLocaleString("en-US",{maximumFractionDigits:3});
export const value = (v,u) => v == null ? "Unavailable" : format(v/1000)+" "+unit(u);
export function el(tag, cls="", ...nodes) {
  const target = document.createElement(tag);
  if (cls) target.className = cls;
  target.append(...nodes.filter(x=>x!=null));
  return target;
}
export const text = (s,cls="") => el("span",cls,s);
export const p = (s,cls="muted") => el("p",cls,s);
export const line = (...nodes) => el("div","line",...nodes);
export const group = (...nodes) => el("div","group",...nodes);
export const note = (s,warning=false) => el("p","note"+(warning?" warn":""),icon(warning?"alarm":"shield"),s);
export const heading = s => el("h3","heading",s);
export function button(copy, action, cls="", glyph=null, right=null) {
  const b = el("button",cls,glyph && icon(glyph),copy,right && icon(right));
  b.type="button";
  b.onclick=action;
  return b;
}
export const cta = (name,fn) => button(name,fn,"primary",null,"arrow");
export function link(name, href) {
  const a = el("a","link",name);
  a.href=href;
  return a;
}
export function facts(values) {
  const d = el("dl","facts");
  for (const [name,content] of values) d.append(el("dt","",name),el("dd","",content));
  return d;
}
export function disclosure(name,...children) {
  return el("details","fold",el("summary","",name),...children);
}
export function field(label, input, cls="entry") {
  if (input.matches("input,select") && !input.hasAttribute("aria-label")) input.setAttribute("aria-label",label);
  return el("label",cls,el("span","",label),input);
}
export function input(type,attributes={}) {
  return Object.assign(el("input"),{type,autocomplete:"off"},attributes);
}
export function checkbox(copy,checked=false) {
  const box = input("checkbox",{checked});
  return [el("label","check",box,text(copy)),box];
}
export function select(options,current,accessibleName) {
  const control = el("select");
  for (const [value,label] of options) control.append(new Option(label,value));
  if (current != null) control.value = current;
  if (accessibleName) control.setAttribute("aria-label",accessibleName);
  return control;
}
export function save(name,value,type="application/json") {
  const blob = value instanceof Blob ? value : new Blob([JSON.stringify(value)],{type});
  const url = URL.createObjectURL(blob);
  const a = el("a");
  a.href=url;
  a.download=name;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1500);
}
export function fileEntry(label,accept=".json") {
  const source = input("file",{accept});
  const summary = text("Choose a local file");
  const control = el("div","upload",summary,icon("folder"),source);
  source.setAttribute("aria-label",label);
  source.onchange=()=>{summary.textContent = source.files[0]?.name || "Choose a local file";};
  return [control,source];
}
export async function read(source,limit) {
  const f = source.files[0];
  if (!f || f.size<1 || f.size>limit) throw Error("file-limit");
  try { return new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(await f.arrayBuffer()); }
  catch { throw Error("reader-encoding"); }
}
export function sparkLine(points,max=100) {
  const bars=el("div","bars");
  for (const n of points) {
    const meter=el("meter");
    meter.max=max; meter.value=n;
    bars.append(meter);
  }
  return bars;
}
export function fillSelect(node, on) {
  node.setAttribute("aria-pressed",String(on));
  return node;
}
export function assetIcon(kind) {
  if (["drone","dock","switchgear","breaker"].includes(kind)) return kind;
  if (kind === "gas-turbine") return "turbine";
  if (kind === "coolant-distribution-unit") return "cooling";
  if (kind.includes("transformer")) return "transformer";
  if (kind.endsWith("-battery")) return "battery";
  if (kind === "tower") return "tower";
  if (kind.includes("solar")) return "sun";
  if (kind.includes("service") || kind==="server") return kind.includes("truck")?"truck":"server";
  if (/(robot|vehicle|quadruped)/.test(kind)) return "truck";
  if (/(sensor|relay|meter|imager)/.test(kind)) return "waves";
  if (/(battery|generator|supply|ups)/.test(kind)) return "power";
  return "cube";
}
export function item(name, copy, action, glyph="assets", cls="") {
  return button(el("span","row-label",el("strong","",name),copy && el("small","",copy)),action,
                "item "+cls,glyph,"next");
}
