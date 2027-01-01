// All dynamic labels and supplied values are text. Keep units explicit in tables.
export const $ = id => document.getElementById(id);
export const pretty = text => String(text).replaceAll("_", " ").replaceAll("-", " ");
export const fmt = (x, digits=3) => x == null ? "Unknown" :
  x.toLocaleString("en-US", {maximumFractionDigits:digits});
export const kw = w => fmt(w / 1000) + " kW";
export const kwh = wm => fmt(wm / 60000) + " kWh";
export const money = n => fmt(n / 1e6, 6);
export const stamp = t => new Date(t * 1000).toISOString().replace("T", " ").slice(0, 19) + " UTC";
export const clone = value => structuredClone(value);
export const names = {load:"Load", solar:"Solar", "home-storage":"Home storage",
  "industrial-storage":"Industrial storage", "gas-turbine":"Gas turbine"};

export function el(tag, children=[], css="") {
  const node = document.createElement(tag);
  if (css) node.className = css;
  node.append(...(Array.isArray(children) ? children : [children]));
  return node;
}
export const hint = value => el("p", value, "hint");
export const row = (...items) => el("div", items, "title-row");
export const actions = (...items) => el("div", items, "actions");
export const fields = (...items) => el("div", items, "fields");
export const details = (name, ...items) => el("details", [el("summary", name), ...items]);
export const list = values => el("ul", values.map(v => el("li", v)));
export const json = v => el("pre", JSON.stringify(v, null, 2));

export function svg(tag, attrs, parent) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (parent) parent.append(node);
  return node;
}

export function icon(name) {
  const root = svg("svg", {class:"icon", "aria-hidden":true});
  svg("use", {href:"#" + name}, root);
  return root;
}

export function button(text, fn, css="text", description) {
  const node = el("button", text, css);
  node.type = "button";
  if (description) node.setAttribute("aria-label", description);
  node.onclick = fn;
  return node;
}

export function table(name, headings, items) {
  const node = el("table");
  node.setAttribute("aria-label", name);
  node.append(el("thead", el("tr", headings.map(h => {
    const col = el("th", h);
    col.scope = "col";
    return col;
  }))), el("tbody", items.map(cells =>
    el("tr", cells.map(v => el("td", v ?? "Unknown"))))));
  const wrap = el("div", node, "scroll");
  wrap.tabIndex = 0;
  wrap.setAttribute("role", "region");
  wrap.setAttribute("aria-label", name);
  return wrap;
}

export function select(options, value, update, label) {
  const node = el("select");
  for (const [key, name] of Object.entries(options)) node.add(new Option(name, key));
  node.value = value;
  node.onchange = () => update(node.value);
  if (label) node.setAttribute("aria-label", label);
  return node;
}

export function input(label, value, update, type="number", optional=false) {
  const node = el("input");
  node.type = type;
  node.setAttribute("aria-label", label);
  if (type === "checkbox") {
    node.checked = value;
    node.onchange = () => update(node.checked);
  } else {
    node.value = value ?? "";
    node.required = !optional;
    if (optional) node.placeholder = "Unknown";
    if (type === "text") node.maxLength = 80;
    node.oninput = () => update(type === "number"
      ? node.value === "" ? null : node.valueAsNumber : node.value);
  }
  return node;
}

export function field(label, node) {
  return node.type === "checkbox" ? el("label", [node, label], "check") : el("label", [label, node]);
}

export function saveFile(file, data, type="application/json") {
  const link = el("a");
  const url = URL.createObjectURL(new Blob([data], {type}));
  link.download = file;
  link.href = url;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
