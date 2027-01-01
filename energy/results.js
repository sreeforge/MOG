import { $, actions, button, details, el, field, fields, fmt, hint, json, kw, kwh, list,
         money, pretty, row, saveFile, select, stamp, svg, table } from "./energy-ui.js";

const flags = {
  "islanded":"Grid supply and export are unavailable.",
  "load-shed":"Available supply or the load's availability could not cover demand.",
  "import-limit":"The connection has no remaining import headroom.",
  "export-limit":"The connection or policy has no remaining export headroom.",
  "vpp-shortfall":"Enrolled metered exports are below the target.",
  "solar-curtailment":"Available solar was unused after local consumption, storage and sales.",
  "reserve-used":"An outage used backup reserve. Recovery may still be pending.",
  "start":"Turbine startup fuel and cost are counted here.",
  "ramp-limit":"The output change is bounded by the ramp or a coming stop.",
  "quiet":"Quiet hours prevent turbine operation."
};
const changes = {
  base:"As entered", connection:"Lower site limits", island:"Island throughout",
  "without-storage":"No storage", prices:"Import price change", fuel:"Fuel price change",
  solar:"Lower solar", "turbine-out":"Turbine unavailable"
};
const reasons = {propose:"Propose a disposition", respond:"Respond to a proposal",
  note:"Record a note", withdraw:"Withdraw a source"};
const color = {solar:"#edb744", turbine:"#677e95", discharge:"#228477", import:"#4d81ca"};
function barChart(r) {
  const data = r.selected.intervals;
  const step = Math.max(42, Math.floor(910 / data.length));
  const width = step * data.length + 106;
  const root = svg("svg", {viewBox:"0 0 " + width + " 248", role:"img", class:data.length > 18 ? "chart long" : "chart",
    "aria-label":"Supply by interval with requested load line. Exact values in the interval table."});
  const peak = Math.max(1, ...data.map(({power_w:w}) =>
    Math.max(w.requested, w.import + w.solar + w.turbine + w.discharge)));
  const y = v => 206 - 184 * v / peak;
  const x = i => 90 + step * (i + 0.5);
  function text(t, left, top, anchor="middle") {
    const node = svg("text", {x:left, y:top, "text-anchor":anchor, "font-size":14, fill:"#304e54"}, root);
    node.textContent = t;
  }
  for (let i=0; i<=4; i++) {
    const fraction = peak * i / 4;
    svg("line", {x1:90, x2:width - 10, y1:y(fraction), y2:y(fraction), stroke:"#d4e1e0"}, root);
    text(fmt(fraction / 1000, 2), 80, y(fraction) + 5, "end");
  }
  const path = [];
  data.forEach(({power_w:w}, i) => {
    let level = 0;
    for (const [key, fill] of Object.entries(color)) {
      const value = w[key];
      level += value;
      svg("rect", {x:x(i) - step * .29, y:y(level), width:step * .58,
        height:value * 184 / peak, fill}, root);
    }
    path.push(x(i) + "," + y(w.requested));
    if (data.length <= 14 || i % 3 === 0) text(r.calendar[i].utc_start.slice(11,16), x(i), 229);
  });
  svg("polyline", {points:path.join(" "), stroke:"#102631", "stroke-width":3, fill:"none"}, root);
  data.forEach((s, i) => svg("circle", {cx:x(i), cy:y(s.power_w.requested), r:4, fill:"#102631"}, root));
  const labels = Object.entries({...color, requested:"#102631"}).map(([k, fill]) => {
    const swatch = svg("svg", {viewBox:"0 0 10 10", "aria-hidden":"true"});
    svg("rect", {width:10, height:10, fill}, swatch);
    return el("span", [swatch, {solar:"Solar", discharge:"Battery", import:"Grid", turbine:"Turbine",
      requested:"Requested load"}[k]]);
  });
  const graph = el("div", root, "graph");
  graph.tabIndex = 0;
  graph.setAttribute("role", "region");
  graph.setAttribute("aria-label", "Supply chart by UTC start. Scroll for later intervals.");
  return el("figure", [el("div", labels, "legend"), graph,
    hint("Bars show supply in kW, including charging and exports. The line shows requested demand. Times are UTC. Scroll horizontally for later intervals on smaller screens.")]);
}

function health(r) {
  return table("Modeled resource availability", ["Resource", "Status", "Available", "Reduced", "Maintenance"],
    r.inventory.map(a => [a.name, a.profile_status, a.available_intervals, a.derated_intervals,
      a.maintenance_intervals]));
}

function metrics(values) {
  return el("div", values.map(([title, text, caution]) =>
    el("div", [title, el("strong", text)], caution ? "attention" : "")), "metrics");
}

function failure(r) {
  const issues = [
    ...r.holds.map(([role, state]) => role + " source is " + state + "."),
    ...r.missing.map(([id, item, i]) => id + " · " + pretty(item) +
      (i == null ? "" : " · interval " + (i + 1)))];
  return el("div", [el("p", "Calculation held. Check source validity, prices and resource inputs.", "warning"),
    list(issues), hint("Return to Site & assets to correct the draft. The saved record stays unchanged.")]);
}

function explain(r, i, panel) {
  const s = r.selected.intervals[i];
  const w = s.power_w;
  const period = r.calendar[i];
  const warnings = s.flags.map(f => flags[f] ?? pretty(f) + " reached for this interval.");
  if (s.gas?.reason) warnings.push("Turbine unavailable during " + s.gas.reason + ".");
  panel.replaceChildren(hint(period.local_start + " to " + period.local_end + " · " +
    r.request.time.zone + " · import " + s.import_per_mwh + " / export " + s.export_per_mwh +
    " " + r.request.policy.currency + "/MWh"),
    metrics([["Served", kw(w.served)], ["Unserved", kw(w.unserved), w.unserved > 0],
      ["Curtailed solar", kw(w.curtailed)], ["VPP delivered / target", kw(w.vpp_delivered) + " / " + kw(w.vpp_target)]]),
    warnings.length ? list(warnings) : hint("No additional limit flags in this interval."),
    table("Per-load service", ["Load", "Priority", "Base", "Cooling", "Served", "Shed"],
      s.loads.map(a => [a.id, a.priority, kw(a.base_w), kw(a.cooling_w), kw(a.served_w), kw(a.unserved_w)])));
  if (s.solar.length) panel.append(table("Solar contributions",
    ["Solar", "Potential", "Available", "At site", "Export", "VPP credit", "Curtailed"],
    s.solar.map(a => [a.id, kw(a.potential_w), kw(a.available_w), kw(a.local_w),
      kw(a.export_w), kw(a.credited_w), kw(a.curtailed_w)])));
  if (s.storage.length) panel.append(table("Storage contributions",
    ["Storage", "Charge", "To load", "Export", "VPP credit", "End state", "Reserve"],
    s.storage.map(a => [a.id, kw(a.charge_w), kw(a.to_load_w), kw(a.export_w), kw(a.credited_w),
      fmt(a.soc_wh) + " Wh", a.below_reserve ? "Below" : "Held"])));
  if (s.gas) panel.append(el("p", "Turbine " + s.gas.state + " · " + kw(s.gas.output_w) + " · " +
    fmt(s.thermal_wh) + " Wh thermal · " + fmt(s.emissions_g) + " g modeled emissions"));
  panel.append(details("Interval cost components and exact storage ticks", json(s)));
}

function dispatch(r) {
  const root = $("dispatch");
  root.replaceChildren(el("h2", "Dispatch · " + r.request.sites[0].name));
  if (!r.selected) {
    root.append(failure(r), health(r));
    return;
  }
  const {dispatch:d, summary:s, intervals, candidates} = r.selected;
  const e = s.energy_w_min;
  const currency = r.request.policy.currency;
  root.append(hint(pretty(r.request.policy.objective) + " · " + candidates.length +
    " candidate schedules · " + pretty(d.storage.name) + " storage · turbine " + d.turbine));
  if (s.issues.length) root.append(el("p", "Constraints unmet · " + s.issues.map(pretty).join(", ") +
    ". Check interval limits and alternatives.", "warning"));
  if (r.feeder && (r.feeder.flagged || r.feeder.unevaluated_connected_indices.length)) {
    root.append(el("p", "The separate AC example has flagged or unevaluated cases. Review the feeder results in Compare.", "warning"));
  }
  root.append(metrics([["Net cost (" + currency + ")", money(s.cost_micro.net)],
    ["Peak import", kw(s.peak_import_w)], ["Energy served", kwh(e.served)],
    ["Unserved", kwh(e.unserved), e.unserved > 0]]),
    barChart(r), el("h3", "Inspect an interval"));
  const info = el("div");
  const choose = select(Object.fromEntries(r.calendar.map((t, i) => [i,
    (i+1) + " · " + t.utc_start + (intervals[i].flags.length ? " · flags" : "")])),
    0, value => explain(r, Number(value), info), "Interval to inspect");
  explain(r, 0, info);
  root.append(actions(choose), info, el("h3", "Interval ledger"),
    table("Interval ledger", ["UTC", "Load kW", "Solar kW", "Gas kW", "Battery kW", "Grid kW", "Shed kW", currency],
      intervals.map((s, i) => {
        const w = s.power_w;
        return [button(r.calendar[i].utc_start.slice(11,16), () => {
          choose.value = i;
          explain(r, i, info);
          choose.focus();
        }), ...[w.requested, w.solar, w.turbine, w.discharge - w.charge, w.import - w.export,
          w.unserved].map(x => fmt(x / 1000)), money(s.cost_micro.net)];
      })), hint("Positive battery power discharges. Positive grid power imports. Select a UTC time to inspect its limits."),
    details("Revenue, costs and penalties",
      table("Money components", ["Component", currency], Object.entries(s.cost_micro).map(
        ([k,v]) => [pretty(k), money(v)])),
      hint("Net cost subtracts signed export revenue. Peak charges apply once per study. Values are rounded after summation.")),
    details("Terminal storage deficits in thousandths of a Wh", json(s.terminal_deficit_milliwh)),
    details("Availability from input profiles", health(r), hint("Profile summaries only. No instrument readings or diagnostics.")));
}

function feederPanel(f, calendar) {
  const pairs = f.network.pairs;
  const rows = [];
  for (const r of f.rows) {
    const left = [calendar[r.index].utc_start, kw(r.meter_w), fmt(r.meter_var)];
    if (!r.cases.length) rows.push([...left, "—", "—", "—", "—", pretty(r.status)]);
    for (const c of r.cases) rows.push([...left, c.omitted ?? "Intact",
      fmt(c.receiving_ppm / 1e6, 6),
      c.lines.map(l => l.id + " · " + fmt(l.loading_ppm / 10000, 3) + "%").join(", "),
      fmt(c.line_loss_milliwatts / 1000),
      c.flags.map(pretty).join(", ") || "None flagged"]);
  }
  const caveats = f.unevaluated_connected_indices.length;
  const summary = el("p", f.flagged + " flagged of " + f.checked + " evaluated snapshots · " +
    caveats + " connected intervals held", caveats || f.flagged ? "warning" : "hint");
  return el("div", [el("h3", "Parallel feeder check"), summary,
    hint("Analytical reference · " + pairs + " independent pairs of 10 kV circuits at 50 Hz. " +
      "Each carries an equal share of the scheduled meter power. Each omission affects one pair. These checks leave dispatch unchanged."),
    details("Inspect voltage and loading",
      table("Circuit omissions", ["UTC start", "Meter P", "Meter var", "Omitted", "Voltage (pu)",
        "Line · loading", "Loss W/pair", "Status"], rows),
      hint("Transfer is positive for import. Holding limits are 4 MW and 1 Mvar magnitude per pair. Islanded intervals have no grid solution."),
      list(f.network.assumptions), json(f.network))]);
}

function workerPanel(kind, current, checkWorker, attach) {
  const ac = kind === "ac";
  const r = current.package.artifact;
  const box = details(ac ? "Check detached AC observations" : "Compare a detached economic schedule");
  const storage = r.request.assets.filter(a => a.kind.endsWith("-storage"));
  const eligible = ac ? r.feeder?.checked && !r.feeder.unevaluated_connected_indices.length :
    storage.length > 0 && storage.length <= 2;
  if (!r.selected || !eligible || r.calendar.length > 12 ||
      current.brief.current_holds.length || current.brief.at_capture.length) {
    box.append(hint("Requires an unheld study with dispatch, at most 12 intervals and " +
      (ac ? "a complete feeder check with at least one connected interval." : "1–2 batteries.")));
    return box;
  }
  const file = el("input");
  file.type = "file";
  file.accept = "application/json,.json";
  const receipt = el("input");
  receipt.type = "text";
  receipt.maxLength = 64;
  receipt.autocomplete = "off";
  receipt.spellcheck = false;
  const controls = fields();
  controls.append(field(ac ? "AC JSON" : "Economic JSON", file),
    field(ac ? "Separate AC SHA-256" : "Separate report SHA-256", receipt));
  const output = el("div");
  function reset() {
    output.replaceChildren();
    attach(kind, null);
  }
  file.onchange = receipt.oninput = reset;
  const buttonCheck = button(ac ? "Check AC file" : "Check schedule", () => {
    reset();
    checkWorker(kind, file.files[0], receipt.value.trim(), display);
  }, "accent");
  box.append(hint("Run a separate, isolated " + (ac ? "Power Grid Model" : "HiGHS") +
      " worker with the arguments below. Pass this input on standard input. Keep the receipt from standard error separately. After checking a file, open Evidence to save it with this case."),
    actions(button(ac ? "Save AC input" : "Save worker input", () => saveFile("mog-input.json", JSON.stringify(r.request)))),
    el("pre", (ac ? "check-ac" : "optimize") + " --input --expect " + r.request_sha256 + " --as-of " + r.as_of + " --output json"),
    controls, actions(buttonCheck), output);
  function display(v, attachment) {
    attach(kind, attachment);
    if (ac) {
      output.replaceChildren(el("h3", "AC observations replayed"),
        hint(v.checked + " snapshots matched the analytical reference within tolerance. " +
          v.flagged + " flagged. Agreement cannot verify solver execution or physical conditions."),
        details("Comparison details and settings", json(v)),
        actions(button("Save AC comparison", () => saveFile("mog-ac-check.json", JSON.stringify(v)))));
      return;
    }
    const currency = r.request.policy.currency;
    const s = v.candidate;
    output.replaceChildren(el("h3", "Replayed schedule"),
      hint("Same load service and turbine path. The economic objective can differ from the original objective. Replay checks feasibility and arithmetic. It cannot attest to execution or prove optimality."),
      metrics([["Original cost (" + currency + ")", money(v.baseline.cost_micro.net)],
        ["Candidate cost", money(s.cost_micro.net)], ["Cost change", money(v.delta_cost_micro)],
        ["Peak import", kw(s.peak_import_w)]]),
      table("Economic comparison", ["UTC", "Baseline grid", "Candidate grid", "Battery charge",
        "Discharge", "End state (Wh)", "VPP credit", "Cost (" + currency + ")"],
        v.intervals.map((step,i) => {
          const a = r.selected.intervals[i].power_w;
          const w = step.power_w;
          return [r.calendar[i].utc_start, kw(a.import - a.export), kw(w.import - w.export),
            kw(w.charge), kw(w.discharge), step.storage.map(b => b.id + " " + fmt(b.soc_wh)).join(", "),
            kw(w.vpp_delivered), money(step.cost_micro.net)];
        })),
      hint("Positive grid values import. Maximum additional shedding after one supply loss changes from " +
        kw(r.exposure.maximum_additional_w) + " to " + kw(v.exposure.maximum_additional_w) +
        ". Review this risk alongside the cost change."),
      ...(v.feeder ? [feederPanel(v.feeder,r.calendar)] : []),
      list(v.limits), details("Comparison and exposure details", json(v)),
      actions(button("Save comparison JSON", () =>
        saveFile("mog-comparison.json", JSON.stringify(v)))),
      hint("Keep both original files, the receipt and the case head. The application audits the check and leaves the case unchanged."));
  }
  return box;
}

function savedPanel(state, compareSaved) {
  const current = state.current;
  const b = current.brief;
  const box = el("div");
  const controls = actions();
  const note = hint("");
  const output = el("div");
  box.append(controls, note, output);
  function selectReference() {
    state.reference = {id:current.id, head:b.head, name:current.package.artifact.request.name};
    update(true);
  }
  function update(focus=false) {
    output.replaceChildren();
    controls.replaceChildren();
    const ref = state.reference;
    const allowed = !b.current_holds.length && !b.at_capture.length && current.package.artifact.selected;
    if (ref) {
      note.textContent = "Reference · " + ref.name + " · " + ref.id.slice(0,8) +
        " · review " + ref.head.slice(0,10) + (ref.id === current.id ?
          ". Open or run a second study with matching time and currency." : "");
      if (allowed && ref.id !== current.id)
        controls.append(button("Compare saved studies", () => {
          output.replaceChildren();
          compareSaved(display);
        }, "primary"));
      controls.append(button("Clear reference", () => { delete state.reference; update(true); }));
    } else note.textContent = "Keep one reference in this session to compare with another saved design.";
    if (allowed && (!ref || ref.head !== b.head))
      controls.append(button(ref ? "Use this study instead" : "Use as reference", selectReference, "accent"));
    if (!allowed) note.textContent += " Comparison requires dispatch and current, unheld evidence.";
    if (focus) controls.querySelector("button")?.focus();
  }
  function display(v, receipt) {
    const s = v.reference.summary;
    const t = v.candidate.summary;
    const d = v.delta;
    const a = v.reference, z = v.candidate;
    const measure = (title,x,y,delta,unit) => [title,unit(x),unit(y),unit(delta)];
    const title = el("h3", "Saved design comparison");
    const name = side => side.name + " (" + side.grid_mode + ", " + pretty(side.objective) + ")";
    title.tabIndex = -1;
    output.replaceChildren(title,
      hint(name(a) + " to " + name(z) + " · " + stamp(v.as_of) + " · candidate minus reference"),
      v.same_load_service ? hint("Modeled load service matches at every interval.") :
        el("p", "Load service or priority differs. A lower cost may reflect less energy served.", "warning"),
      table("Saved study differences", ["Measure", "Reference", "Candidate", "Change"], [
        measure("Net cost (" + v.currency + ")",s.cost_micro.net,t.cost_micro.net,d.cost_micro.net,money),
        measure("Peak import",s.peak_import_w,t.peak_import_w,d.peak_import_w,kw),
        measure("Demand",s.energy_w_min.requested,t.energy_w_min.requested,d.energy_w_min.requested,kwh),
        measure("Served",s.energy_w_min.served,t.energy_w_min.served,d.energy_w_min.served,kwh),
        measure("Unserved",s.energy_w_min.unserved,t.energy_w_min.unserved,d.energy_w_min.unserved,kwh),
        measure("VPP shortfall",s.energy_w_min.vpp_shortfall,t.energy_w_min.vpp_shortfall,d.energy_w_min.vpp_shortfall,kwh),
        measure("Peak extra shed on loss",a.maximum_extra_shed_w,z.maximum_extra_shed_w,d.maximum_extra_shed_w,kw),
        measure("Fuel (thermal Wh)",s.thermal_wh,t.thermal_wh,d.thermal_wh,fmt),
        measure("Direct emissions (g)",s.emissions_g,t.emissions_g,d.emissions_g,fmt),
        ["Issues",s.issues.map(pretty).join(", ") || "None flagged",t.issues.map(pretty).join(", ") || "None flagged","—"]
      ]),
      hint("Changed input sections · " + (v.changed_request_sections.join(", ") || "None")),
      details("Interval differences", table("Saved interval changes",
        ["UTC", "Same service", "Served Δ", "Import Δ", "Export Δ", "Unserved Δ", "Net cost Δ"],
        v.intervals.map(x => [x.utc_start,x.same_load_service ? "Yes" : "No",kw(x.delta_w.served),
          kw(x.delta_w.import),kw(x.delta_w.export),kw(x.delta_w.unserved),money(x.delta_cost_micro)]))),
      details("Assumptions, constraints and provenance", list(v.limitations), json(v)),
      el("p", ["Comparison SHA-256 · ", el("code", receipt)]),
      actions(button("Save differences JSON", () => saveFile("mog-alternatives.json", JSON.stringify(v)), "accent")),
      hint("Keep both case exports and all three receipts separately to verify this result offline."));
    title.focus();
  }
  update();
  return box;
}

function compare(state, checkWorker, compareSaved, attach) {
  const current = state.current;
  const r = current.package.artifact;
  const root = $("compare");
  root.replaceChildren(el("h2", "Compare alternatives"),
    savedPanel(state, compareSaved), el("h3", "Site limits"),
    hint("Site margins use the requested load and injection independently. A negative value exceeds a supplied limit. Unknown queue or upgrade data remain unknown."),
    table("Interconnection screen", ["Candidate", "Load margin", "Injection margin", "Stressed load",
      "Stressed injection", "Queue", "Connection", "Upgrade", "Combined"], r.sites.map(s =>
      [s.name, kw(s.load.margin_w), kw(s.injection.margin_w), kw(s.load.derated_margin_w),
        kw(s.injection.derated_margin_w), s.queue_months === null ? "Unknown" : s.stage + " · " +
        s.queue_months + " months", fmt(s.connection_cost), fmt(s.upgrade_cost), fmt(s.combined_cost)])),
    hint("One-time estimates in " + r.request.policy.currency + " are separate from operating costs. Screening requires utility and engineering review. It grants no approval."));
  if (r.selected) {
    const p = r.request.policy;
    if (r.feeder) root.append(feederPanel(r.feeder, r.calendar), workerPanel("ac", current, checkWorker, attach));
    root.append(el("h3", "Unexpected loss of one supply"),
      hint("Each loss lasts one interval. Other sources hold their scheduled output. Export and charging stop first. These independent snapshots do not predict frequency, voltage or later battery state."),
      table("Sudden loss screen", ["Lost supply", "Most exposed UTC start", "Extra load shed", "Extra unserved energy", "Affected loads"],
        r.exposure.traces.map(t => {
          const at = t.rows[t.peak_index];
          return [t.omitted, t.peak_additional_w ? r.calendar[t.peak_index].utc_start : "—",
            kw(t.peak_additional_w), kwh(t.peak_interval_w_min),
            at.affected.map(a => a.id + " " + kw(a.additional_w)).join(", ") || "None"];
        })),
      details("Inspect independent supply losses", json(r.exposure.traces)));
    root.append(el("h3", "Site and sensitivity runs"),
      hint("Each row reschedules the same profiles with one change. Differences use the primary run. The scenarios have no assigned probabilities."),
      table("Scenario comparison", ["Site", "Change", "Cost", "Cost Δ", "Peak kW", "Unserved kWh",
        "Fuel kWh", "Emissions kg", "Issues"], r.comparisons.map(c => {
        const s = c.summary;
        return [c.site, changes[c.change], money(s.cost_micro.net), money(c.delta_cost_micro),
          fmt(s.peak_import_w / 1000), fmt(s.energy_w_min.unserved / 60000), fmt(s.thermal_wh / 1000),
          fmt(s.emissions_g / 1000), s.issues.map(pretty).join(", ") || "None flagged"];
      })),
      hint("Import price change " + p.price_shift_per_mwh + " " + p.currency + "/MWh · solar " +
        p.solar_stress_permille / 10 + "% · fuel price " + p.fuel_stress_permille / 10 +
        "%. Fuel and emissions include the simulated turbine only."),
      details("Why this schedule was selected",
        hint("Minimize unserved energy by priority, then terminal deficits. Self-consumption reduces purchases plus turbine energy, then curtailment plus exports. Peak targets maximum import. Cost and arbitrage minimize modeled net cost. Arbitrage also protects opening inventory. The search is limited to the listed policies."),
        table("Policies", ["Storage rule", "Turbine rule", "Unserved", "End gap (Wh)", "Peak", "Net cost"],
          r.selected.candidates.map(c => [c.storage.name, c.turbine, kwh(c.unserved_w_min),
            fmt(c.terminal_deficit_milliwh/1000), kw(c.peak_import_w), money(c.cost_micro)])),
        json(r.selected.dispatch)));
  } else root.append(failure(r));
  root.append(workerPanel("economic", current, checkWorker, attach), el("h3", "One-step forecasts"),
    hint("The previous interval predicts the next base load or available solar potential before derating. The seed predicts the first. Positive error is overprediction. Dispatch uses supplied profiles. This is an in-sample diagnostic."),
    table("Forecast metrics", ["Resource", "Scored pairs", "Missing inputs", "Mean absolute error", "Bias"],
      r.forecasts.map(f => [f.id, f.pairs, f.missing_input_indices.length,
        f.mae_w == null ? "Unknown" : f.mae_w + " W", f.bias_w == null ? "Unknown" : f.bias_w + " W"])));
  for (const f of r.forecasts) root.append(details(f.id + " · forecast and supplied values",
    table(f.id + " errors", ["UTC start", "Predicted W", "Input W", "Error W"],
      r.calendar.map((t, i) => [t.utc_start, fmt(f.predicted_w[i]), fmt(f.actual_input_w[i]), fmt(f.error_w[i])]))));
}

export function brief(root, b, refresh) {
  const title = el("h2", "Study brief");
  title.tabIndex = -1;
  root.replaceChildren(row(title, button("Recheck brief", refresh, "accent")),
    hint("Checked " + stamp(b.as_of)));
  for (const [label, holds] of [["At capture", b.at_capture], ["Current", b.current_holds]]) {
    if (holds.length) root.append(el("p", label + " · " + holds.map(x => x.join(" ")).join(", "), "warning"));
  }
  const history = b.notes + (b.notes === 1 ? " review entry" : " review entries");
  root.append(el("p", history + " · " + (b.response_pending ? "Response pending" : "No pending response"),
      b.response_pending ? "warning" : "message"),
    hint("Only analysts can inspect responses and challenges. No engineering signoff or equipment authority."),
    table("Historical facts", ["Fact and report path", "Value", "Unit"],
      b.facts.map(f => [el("div", [pretty(f.label), el("code", f.path.join(" / "))]), f.value, f.unit])),
    el("p", ["Result SHA-256 · ", el("code", b.facts[0].result_sha256)]),
    el("p", ["Review head · ", el("code", b.head)]));
}

// Checked files live only as long as this particular rendering of a saved revision.
function packetPanel(exportPacket) {
  const root = el("div");
  const files = {};
  function attach(kind, attachment) {
    if (attachment) files[kind] = attachment;
    else delete files[kind];
    root.replaceChildren();
    if (!Object.keys(files).length) return;
    const receipt = el("p");
    receipt.setAttribute("role", "status");
    function showHead(head, stem) {
      receipt.replaceChildren("Linked review head · ", el("code", head),
        actions(button("Save linked head", () => saveFile(stem + ".head", head + "\n", "text/plain"))));
    }
    root.append(el("h3", "Linked case for offline review"),
      hint("Includes this case, its review history and the checked reports below. AC observations apply only to the original dispatch. Any candidate feeder screen is analytical."),
      ...Object.entries(files).map(([name, file]) => el("p", [
        name === "ac" ? "Original AC · " : "Economic schedule · ", el("code", file.receipt)])),
      button("Save linked case", () => {
        receipt.replaceChildren();
        exportPacket(files, showHead);
      }, "accent"), receipt,
      hint("Keep the linked head separately. New reviews of that file stay offline. Editing inputs, changing a file or reopening a case clears the corresponding attachments."));
  }
  return {root, attach};
}

function evidence(current, setup, annotate, refresh, download, packet) {
  const r = current.package.artifact;
  const c = current.package.case;
  const b = current.brief;
  const root = $("evidence");
  const link = (name, file) => button(name, () => download(file), "");
  const save = actions(button("Input JSON", () => saveFile("mog-input.json", JSON.stringify(r.request, null, 2)), ""),
    link("Case JSON", "export"), link("Review events", "events"), link("OpenLineage", "lineage"));
  if (r.selected) save.append(link("Interval CSV", "intervals.csv"));
  const controls = fields();
  const reason = el("select");
  const types = b.response_pending ? ["respond","note","withdraw"] : ["note","propose","withdraw"];
  const action = select(Object.fromEntries(types.map(k => [k,reasons[k]])), types[0], update);
  function update() {
    const withdrawn = c.notes.filter(n => n.action === "withdraw").map(n => n.reason);
    const choices = action.value === "withdraw" ?
      c.base.sources.map(x => x.role).filter(x => !withdrawn.includes(x)) : setup.actions[action.value];
    reason.replaceChildren();
    for (const item of choices) reason.add(new Option(pretty(item),item));
  }
  update();
  controls.append(field("Action", action), field("Reason or response", reason),
    button("Record review", () => {
      if (reason.value && (action.value !== "withdraw" ||
          window.confirm("Withdraw this source for this case? Reinstatement requires a new study."))) {
        annotate({head:c.head, action:action.value, reason:reason.value});
      }
    }, "primary"));
  root.replaceChildren(row(el("h2", "Evidence and review"),
    button("Recheck saved case", refresh, "accent")), save, packet,
    hint("Input JSON starts a new draft. Case JSON includes the frozen inputs, full result and review history. Keep the head separately for offline verification. CSV contains rounded interval summaries."),
    hint("Review events and OpenLineage describe captured records. Neither format proves solver execution. Protect identifiers in both exports."),
    el("p", ["Case ID · ", el("code", current.id)]),
    el("p", ["Result SHA-256 · ", el("code", c.base.binding.result_sha256)]),
    el("p", ["Review head · ", el("code", c.head)]),
    hint("Captured " + stamp(c.base.captured) + " · checked " + stamp(b.as_of)));
  for (const [label, holds] of [["At capture", b.at_capture], ["Current", b.current_holds]]) {
    if (holds.length) root.append(el("p", label + " · " + holds.map(x => x.join(" ")).join(", "), "warning"));
  }
  root.append(el("h3", "Human review"),
    hint("A different analyst must respond to a proposal. A single-user lab cannot supply that second identity. Reviews preserve the calculation and grant no authority."));
  if (c.notes.length) root.append(table("Review history", ["Revision", "Recorded", "Actor reference", "Action", "Reason", "Reply to"],
    c.notes.map(n => [n.index,stamp(n.at),n.actor.slice(0,10),n.action,pretty(n.reason),n.responds_to ?? "—"])));
  root.append(controls, el("h3", "Source declarations"),
    table("Source history", ["Role","Origin","Reference","Recorded","Expires","State"],
      c.base.sources.map(s => [s.role,pretty(s.origin),s.reference,stamp(s.recorded),stamp(s.expires),s.state])),
    el("h3", "Assumptions and limits"), list([...r.request.assumptions,...r.limitations]),
    details("Support levels and calculation identity", json({revision:r.revision,method:r.method,
      provenance:r.provenance, support:r.support})), details("Dependencies and cited facts", json(current.graph), json(b.facts)),
    details("Inspect the full case", json(current.package)));
}

export function results(state, annotate, refresh, download, checkWorker, compareSaved, exportPacket) {
  const saved = state.current;
  if (!saved) {
    for (const id of ["dispatch","compare","evidence"]) {
      const root = $(id);
      root.replaceChildren(el("h2", $("tab-" + id).textContent),
        hint("Run the current draft or open a saved study to see results here."));
      if (id === "evidence" && state.draft) {
        root.append(button("Save draft JSON", () =>
          saveFile("mog-draft.json", JSON.stringify(state.draft,null,2)), "accent"));
      }
    }
    return;
  }
  dispatch(saved.package.artifact);
  const packet = packetPanel(exportPacket);
  compare(state, checkWorker, compareSaved, packet.attach);
  evidence(saved, state.setup, annotate, refresh, download, packet.root);
}
