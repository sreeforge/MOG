// Compact original stroke set. Paths are constants, never interpolated user data.
const paths = {
  site:"M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 0 1 16 0M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  assets:"m12 2 10 5-10 5L2 7zM2 12l10 5 10-5M2 17l10 5 10-5",
  missions:"M9 4H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-3M10 2h4a1 1 0 0 1 1 1v2a1 1 0 0 1-1 1h-4a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1M8 13l3 3 5-6",
  power:"M14 2 4 14h7l-1 8 10-12h-7Z",
  platform:"M15 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0m-8 14a3 3 0 1 1-6 0 3 3 0 1 1 6 0m16 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0M7 19h10M5 16l5-8m4 0 5 8",
  settings:"m10 2-.6 2.4-2 .9-2.3-1.1-2 3.5L5 9.5l-.2 2.4L2 13l1.4 4 2.6-.2 1.5 1.8-.7 2.2 4 1.4 1.3-2.3 2.3-.4 2.1 1.5 3-2.9-1.3-2.3 1.2-2.2 2.6-.5V9l-2.6-.4L18 6.4l.9-2L15 2.6l-1.4 1.8-2-.1Zm5.5 10a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0",
  cube:"M12 1.5 22 7v10l-10 5.5L2 17V7ZM2 7l10 5.5L22 7M12 12.5v10",
  previous:"m15 5-7 7 7 7",
  reactor:"M12 1a11 11 0 1 1 0 22 11 11 0 1 1 0-22M12 5a7 7 0 1 0 0 14 7 7 0 1 0 0-14M12 1v4m0 14v4M1 12h4m14 0h4M4.2 4.2 7 7m10 10 2.8 2.8m0-15.6L17 7M7 17l-2.8 2.8M8 2l1.5 3.5M14.5 18.5 16 22M2 8l3.5 1.5m13 5L22 16M8 22l1.5-3.5m5-13L16 2M2 16l3.5-1.5m13-5L22 8",
  camera:"M2 6h5l2-3h6l2 3h5v14H2ZM12 9a4 4 0 1 0 0 8 4 4 0 1 0 0-8",
  battery:"M2 6h18v12H2ZM22 10v4M8 12h6m-3-3v6",
  turbine:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0M12 9Q16 5 11 2M9 12Q5 8 2 13M12 15q-4 4 1 7M15 12q4 4 7-1M10 10Q10 5 5 5M10 14Q5 14 5 19M14 14q0 5 5 5M14 10q5 0 5-5",
  breaker:"M12 1v4m0 14v4M6 5h12v14H6ZM9 8h6v4H9Zm2 7h2",
  switchgear:"M2 3h20v17H2Zm7 0v17M15 3v17M4 7h3m4 0h2m4 0h3M5 12v2m7-2v2m7-2v2M4 20v2m16-2v2",
  cooling:"M12 2C10 6 5 10 5 15a7 7 0 0 0 14 0c0-5-5-9-7-13ZM9 15q0 3 3 3",
  dock:"M2 12l4-6h12l4 6H2v7h20v-7M6 15h2m2 0h2M4 19v2m16-2v2M9 6l-1 6m7-6 1 6",
  transformer:"M5 6h14v14H5ZM2 9h3m14 0h3M2 17h3m14 0h3M8 6V2m8 4V2M6 3h4m4 0h4M9 9v8m3-8v8m3-8v8M7 20v2m10-2v2",
  arrow:"M2 12h19m-8-8 8 8-8 8", back:"M22 12H3m8-8-8 8 8 8",
  down:"m5 9 7 7 7-7", next:"m9 5 7 7-7 7", plus:"M12 4v16M4 12h16", minus:"M4 12h16",
  fit:"M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",close:"M5 5l14 14M19 5 5 19",
  grid:"M7 2v20M17 2v20M2 7h20M2 17h20M3 3h18v18H3Z",
  find:"M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 7 7",
  filter:"M2 4h20l-8 9v6l-4 2v-8Z",
  folder:"M2 19V5h8l2 2h8v4M2 19h17l3-8H6Z",
  alarm:"M12 2 1 21h22ZM12 9v5m0 3v.2",
  check:"m4 12 5 5 11-11",save:"M12 2v13m-5-5 5 5 5-5M3 16v5h18v-5",
  upload:"M12 16V3M7 8l5-5 5 5M3 16v5h18v-5",
  sun:"M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 1v3m0 16v3M1 12h3m16 0h3M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2",
  server:"M3 3h18v7H3ZM3 14h18v7H3ZM6 6.5h1m-1 11h1m3-11h.2m0 11h.2",
  drone:"M1 4h6m10 0h6M4 4v4m16-4v4M4 8 9 11h6l5-3M1 17h6m10 0h6M4 17v-3m16 3v-3M4 14l5-3m6 0 5 3M10 14h4v4h-4Z",
  truck:"M2 17V6h12v11H8m6-8h4l4 5v3h-2m-4 0h-2m-6 0a2 2 0 1 1-4 0 2 2 0 1 1 4 0m12 0a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  tower:"M4 22 12 2l8 20-8-5ZM3 9V7l9-4 9 4v2M2 15v-2l10-4 10 4v2M7 13h10",
  clock:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  waves:"M2 12h5l3-8 4 16 3-8h5", refresh:"M21 4v6h-6M3 20v-6h6M4 9A8.5 8.5 0 0 1 21 10M3 14a8.5 8.5 0 0 0 17 1",
  shield:"m12 2 9 4v6q-.5 6-9 10-8.5-4-9-10V6ZM8 11l3 3 5-5",
  key:"M10 7a5 5 0 1 1-1 8l-6 6H1v-4l7-7m7-1h.1",
};
export function svg(tag, props = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k,v] of Object.entries(props)) node.setAttribute(k, v);
  return node;
}
export function icon(name) {
  const node = svg("svg",{viewBox:"0 0 24 24", class:"icon", "aria-hidden":true});
  if(name==="alarm") {
    node.append(svg("path",{d:"M12 2 1 21h22Z",fill:"currentColor"}),svg("path",{d:"M12 8v5.5m0 3v.4",stroke:"#1e1601"}));
  } else node.append(svg("path",{d:paths[name]}));
  return node;
}
