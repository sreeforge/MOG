import { $, actions, button, clone, el, field, fields, fmt, hint, icon, input, kw,
         names, row, select, table } from "./energy-ui.js";

const numeric = {
  rated_w:"Rated power (W)", priority:"Priority (1–3, 1 first)", cooling_permille:"Cooling per 1,000 W (W)",
  seed_w:"Prior interval (W)", capacity_wh:"Capacity (Wh)", charge_w:"Charge limit (W)",
  discharge_w:"Discharge limit (W)", min_wh:"Minimum (Wh)", reserve_wh:"Backup reserve (Wh)",
  initial_wh:"Opening energy (Wh)", max_wh:"Maximum (Wh)", terminal_wh:"End floor (Wh)",
  eta_in:"Charge efficiency (‰)", eta_out:"Discharge efficiency (‰)", wear_per_mwh:"Wear per MWh moved",
  start_steps:"Startup intervals", start_fuel_wh:"Start fuel (Wh thermal)", start_milli:"Start cost (milli units)",
  heat_wh_per_kwh:"Thermal Wh per kWh", fuel_per_mwh:"Fuel price per thermal MWh",
  emissions_g_per_kwh_fuel:"Grams per thermal kWh", variable_per_mwh:"Other cost per MWh",
  ramp_w_per_min:"Ramp (W/min)",
  import_w:"Import limit (W)", export_w:"Export limit (W)", request_import_w:"Requested load (W)",
  request_export_w:"Requested injection (W)", derate_permille:"Stressed limit (‰)",
  queue_months:"Queue estimate (months)", connection_cost:"Connection cost", upgrade_cost:"Upgrade cost",
  peak_milli_per_kw:"Peak charge (milli units/kW)", shed_per_mwh:"Unserved penalty per MWh",
  shortfall_per_mwh:"VPP penalty per MWh", solar_stress_permille:"Stressed solar (‰)",
  price_shift_per_mwh:"Import price change per MWh", fuel_stress_permille:"Stressed fuel price (‰)"
};
const switches = {enrolled:"Participates in VPP", grid_charge:"Allow grid charging",
  allow_export:"Allow export", release_reserve:"Release reserve during outage"};
const symbols = {load:"house", solar:"panel", "home-storage":"cell", "industrial-storage":"cell",
  "gas-turbine":"engine"};
const picks = items => Object.fromEntries(items.map(x => [x, x.replaceAll("-", " ")]));
const byKind = (a, b) => a.kind === b.kind;

function modelFields(obj, changed=() => {}) {
  const group = fields();
  for (const [key, text] of Object.entries({...numeric, ...switches})) {
    if (!Object.hasOwn(obj, key)) continue;
    const optional = obj.kind === "gas-turbine" && key !== "rated_w" ||
      ["seed_w","queue_months","connection_cost","upgrade_cost"].includes(key);
    group.append(field(text, input(text, obj[key], value => {
      obj[key] = value;
      changed();
    }, Object.hasOwn(switches, key) ? "checkbox" : "number", optional)));
  }
  return group;
}

function connection(kind, label, css="feed") {
  const shape = kind === "bus" ? el("span", [], "bus") : icon(kind);
  return el("div", [shape, label], "branch " + css);
}

function resize(a, n, blank=false) {
  for (const [key, fill] of [["profile_w", null], ["availability", blank ? 1000 : 0],
                              ["maintenance", false]]) {
    if (!(key in a)) continue;
    a[key].length = Math.min(a[key].length, n);
    while (a[key].length < n) a[key].push(fill);
  }
}

function nextID(prefix, entries) {
  for (let n = 1; ; n++) if (!entries.some(a => a.id === prefix + "-" + n)) return prefix + "-" + n;
}

export function editor(state, {changed, validate, calendar, errorText}) {
  const dialog = $("editor");
  let submit;
  $("cancel").onclick = () => dialog.close();
  dialog.onclose = () => {
    if (dialog.open) return;
    submit = null;
    $("fields").replaceChildren();
    $("form-status").textContent = $("dialog-title").textContent = "";
  };
  $("edit-form").onsubmit = async event => {
    event.preventDefault();
    if ($("apply").disabled) return;
    $("apply").disabled = $("cancel").disabled = true;
    dialog.oncancel = ev => ev.preventDefault();
    try {
      await submit();
      dialog.close();
    } catch (error) {
      if (state.session) $("form-status").textContent = errorText(error);
      else $("notice").textContent = errorText(error);
    } finally {
      $("apply").disabled = $("cancel").disabled = false;
      dialog.oncancel = null;
    }
  };
  function edit(title, body, save, caption="Save changes") {
    $("dialog-title").textContent = title;
    $("fields").replaceChildren(body);
    $("apply").textContent = caption;
    $("form-status").textContent = "";
    submit = save;
    dialog.showModal();
  }

  function mark(roles) {
    for (const source of state.draft.sources) {
      if (!roles.includes(source.role)) continue;
      source.origin = "user-input";
      if (source.reference === "illustration-v1") source.reference = "edited-example-v1";
    }
    changed();
    claims();
  }

  async function commit(next, roles) {
    const checked = await validate(next);
    state.draft = checked.request;
    mark(roles);
    render();
  }

  function resource(index) {
    const d = state.draft;
    const existing = d.assets[index];
    let a;
    const box = el("div");
    const values = el("div");
    const examples = state.setup.examples;
    const templates = [...d.assets, ...examples.home.assets, ...examples.fleet.assets, ...examples.compute.assets];
    function draw(kind) {
      a = clone(existing ?? templates.find(x => x.kind === kind));
      if (!existing) {
        a.id = nextID(kind, d.assets);
        a.name = names[kind] + " " + a.id.split("-").at(-1);
        resize(a, d.periods.length, true);
      }
      const title = fields(field("Name", input("Name", a.name, x => a.name = x, "text")),
        field("Resource ID", input("Resource ID", a.id, x => a.id = x, "text")));
      values.replaceChildren(title, modelFields(a));
      if (kind === "gas-turbine") {
        values.append(hint("Generic turbine. Example heat, start, ramp, emissions and cost inputs are invented. Clear any unknown value to hold dispatch."));
      } else if (kind.includes("storage")) {
        values.append(hint("Internal energy in Wh. Enter efficiencies from 1 to 1,000. A value of 950 means 95%."));
      }
      values.append(el("h3", "Interval inputs"), hint("Availability limits output or demand served. 1,000 means fully available. Empty profile values stay unknown."));
      const headers = ["UTC start", "Availability (‰)"];
      if (a.profile_w) headers.push(kind === "load" ? "Base load (W)" : "Potential solar (W)");
      if (a.maintenance) headers.push("Maintenance");
      values.append(table(a.name + " profile", headers, d.periods.map((t, i) => {
        const inputs = [t.utc_start, input("Availability " + (i + 1), a.availability[i],
          x => a.availability[i] = x)];
        if (a.profile_w) inputs.push(input("Profile W " + (i + 1), a.profile_w[i],
          x => a.profile_w[i] = x, "number", true));
        if (a.maintenance) inputs.push(input("Maintenance " + (i + 1), a.maintenance[i],
          x => a.maintenance[i] = x, "checkbox"));
        return inputs;
      })));
    }
    const types = Object.fromEntries(Object.entries(names).filter(([kind]) =>
      kind !== "gas-turbine" || !d.assets.some(x => x.kind === kind)));
    if (!existing) box.append(field("Resource type", select(types, "load", draw)),
      hint("Starting values use the first resource of this type on site, or an editable example. Verify the rating, units and profile before saving."));
    box.append(values);
    draw(existing?.kind ?? "load");
    edit(existing ? "Edit " + existing.name : "Add resource", box, async () => {
      const next = clone(d);
      if (existing) next.assets[index] = a;
      else next.assets.push(a);
      if (a.kind === "gas-turbine" && !existing) {
        next.sources.push(clone(state.setup.examples.compute.sources.at(-1)));
      }
      await commit(next, ["inventory", "profiles", ...(a.kind === "gas-turbine" ? ["fuel"] : [])]);
    });
  }

  function remove(index, key) {
    const next = clone(state.draft);
    const [removed] = next[key].splice(index, 1);
    if (removed.kind === "gas-turbine") next.sources.pop();
    edit("Remove " + removed.name + "?", el("p", "Only this draft changes. Saved studies keep their original inputs."),
      () => commit(next, key === "assets" ? ["inventory","profiles"] : ["connection"]), "Remove");
  }

  function inventory() {
    const d = state.draft;
    const has = kind => d.assets.some(x => x.kind === kind);
    const island = d.policy.mode === "islanded";
    $("topology").replaceChildren(connection("grid", island ? "Isolated" : "Grid", island ? "island" : ""),
      connection("bus", "Site bus", ""), connection("house", "Load"));
    if (has("solar")) $("topology").append(connection("panel", "Solar"));
    if (has("home-storage") || has("industrial-storage")) $("topology").append(connection("cell", "Battery"));
    if (has("gas-turbine")) $("topology").append(connection("engine", "Turbine"));
    $("count").textContent = d.assets.length + (d.assets.length === 1 ? " resource" : " resources");
    $("add").hidden = d.assets.length >= 10;
    $("inventory").replaceChildren(table("Site resources",
      ["Resource", "Type", "Rating", "Availability", ""], d.assets.map((a, i) => {
        const isLoad = a.kind === "load";
        const name = el("div", [icon(isLoad && a.priority > 1 ? "plug" : symbols[a.kind]), a.name], "resource");
        const count = a.availability.filter((v, t) => v && !a.maintenance?.[t]).length;
        const kind = isLoad ? "Priority " + a.priority + " load" : names[a.kind];
        const rating = a.capacity_wh ? fmt(a.capacity_wh / 1000) + " kWh" : kw(a.rated_w);
        const controls = actions(button("Edit", () => resource(i), "text", "Edit " + a.name));
        if (!isLoad || d.assets.filter(b => byKind(a, b)).length > 1) {
          controls.append(button("Remove", () => remove(i, "assets"), "text", "Remove " + a.name));
        }
        const derated = a.availability.some(x => x > 0 && x < 1000);
        return [name, kind, rating, count + " of " + d.periods.length + (derated ? " · limited" : ""), controls];
      })));
  }

  function site(index) {
    const d = state.draft;
    const existing = d.sites[index];
    const a = clone(existing ?? state.setup.examples.home.sites[0]);
    if (!existing) {
      a.id = nextID("site", d.sites);
      a.name = "Candidate " + (d.sites.length + 1);
    }
    const group = fields(field("Site name", input("Site name", a.name, x => a.name = x, "text")),
      field("Site ID", input("Site ID", a.id, x => a.id = x, "text")),
      field("Queue stage", select(picks(["unknown","concept","queued","screened"]), a.stage, x => a.stage = x)));
    edit(existing ? "Edit site" : "Add candidate site", el("div", [
      group, modelFields(a), hint("Limits, costs and queue estimates are assumptions. Unknown upgrade or connection costs leave the combined estimate unknown.")
    ]), () => {
      const next = clone(d);
      if (existing) next.sites[index] = a;
      else next.sites.push(a);
      return commit(next, ["connection"]);
    });
  }

  function changeTime() {
    const d = state.draft;
    const t = clone(d.time);
    let count = d.periods.length;
    const areas = state.setup.clock.areas;
    const zones = {...areas, "GB-GBN":areas.GB, "GB-NIR":areas.GB};
    const zone = el("select");
    function updateZones() {
      zone.replaceChildren();
      for (const k of new Set(["UTC", ...zones[t.area], t.zone])) zone.add(new Option(k, k));
      zone.value = t.zone;
      zone.onchange = () => t.zone = zone.value;
    }
    updateZones();
    const parts = fields(
      field("Jurisdiction", select(picks(Object.keys(zones)), t.area, x => {
        t.area = x;
        t.zone = "UTC";
        updateZones();
      })), field("Time zone", zone),
      field("Day", input("Day", t.day, x => t.day = x, "date")),
      field("First period (1-based)", input("First period", t.first, x => t.first = x)),
      field("Number of intervals", input("Number of intervals", count, x => count = x))
    );
    edit("Study calendar", el("div", [parts, hint("The market day starts at local midnight. Values stay in row order. Shorter windows drop draft rows. New rows have missing data and zero availability. Review every profile after a change.")]), async () => {
      const slots = await calendar(t, count);
      const next = clone(d);
      next.time = t;
      next.periods = slots.map(({utc_start}, i) => ({import_per_mwh:null, export_per_mwh:null,
        target_w:0, outage:false, quiet:false, ...next.periods[i], utc_start}));
      next.assets.forEach(a => resize(a, count));
      if (next.feeder) next.feeder.meter_var = slots.map((t,i) => next.feeder.meter_var[i] ?? null);
      await commit(next, ["profiles","prices","inventory","connection"]);
    });
  }

  function series() {
    const d = state.draft;
    $("duration").textContent = d.periods.length + " intervals · " + d.time.zone;
    $("profiles").replaceChildren(row(el("strong", d.time.area + " · " + d.time.day + " · " + d.time.zone),
      button("Edit calendar", changeTime, "accent")),
      hint("Prices are in " + d.policy.currency + "/MWh. Signed prices are allowed. Outages isolate the meter. Quiet intervals prohibit the turbine. Edit each resource for its power profile."),
      table("Prices and restrictions", ["UTC start", "Import", "Export", "VPP target (W)", "Outage", "Quiet"],
        d.periods.map((p, i) => [p.utc_start,
          ...["import_per_mwh","export_per_mwh","target_w","outage","quiet"].map((key, k) =>
            input(["Import price","Export price","VPP target","Outage","Quiet"][k] + " " + (i + 1),
              p[key], value => {
                p[key] = value;
                mark(k < 2 ? ["prices"] : ["profiles"]);
              }, k > 2 ? "checkbox" : "number", k < 2))
        ])));
  }

  function editFeeder() {
    const next = clone(state.draft);
    const example = state.setup.examples.compute.feeder;
    const network = next.feeder ?? {template:example.template, pairs:1,
      meter_var:next.periods.map(() => null)};
    const box = el("div", [
      hint("This optional exercise uses a fixed 10 kV, 50 Hz example. Each independent pair of parallel circuits takes an equal share of site power. Each omission affects one pair. This model does not establish a connection rating."),
      fields(field("Independent pairs", input("Independent pairs", network.pairs,
        value => network.pairs = value))),
      hint("Enter total signed reactive power at the site meter. Positive means absorption. Leave a value empty to withhold that interval. Islanded periods have no feeder result."),
      table("Reactive profile", ["UTC start", "Site reactive power (var)"],
        next.periods.map((p,i) => [p.utc_start, input("Reactive var " + (i + 1),
          network.meter_var[i], value => network.meter_var[i] = value, "number", true)]))
    ]);
    edit("Parallel feeder assumptions", box, () => {
      next.feeder = network;
      return commit(next, ["connection"]);
    });
  }

  function feederControls(d) {
    const choices = actions(button(d.feeder ? "Edit feeder" : "Add feeder", editFeeder, "accent"));
    if (d.feeder) choices.append(button("Remove feeder", () => {
      const next = clone(d);
      delete next.feeder;
      edit("Remove the feeder check?", hint("Only the draft changes. Meter limits still apply."),
        () => commit(next, ["connection"]), "Remove");
    }));
    return el("div", [row(el("h3", "Optional AC check"), choices),
      hint(d.feeder ? "10 kV, 50 Hz · " + d.feeder.pairs + " independent circuit pairs · " +
        d.feeder.meter_var.filter(x => x !== null).length + " of " + d.periods.length +
        " reactive values supplied. Review these assumptions after changing sites." :
        "Dispatch uses one meter. Add an illustrative parallel feeder to check voltage and loading separately.")]);
  }

  function settings() {
    const d = state.draft;
    const charges = d.policy;
    const body = $("settings");
    const header = row(el("h3", "Candidate connections"));
    if (d.sites.length < 3) header.append(button("Add site", () => site(), "accent"));
    body.replaceChildren(header,
      hint("The first connection supplies the primary result. Compare up to three sites under identical assumptions."),
      table("Candidate sites", ["Site", "Import", "Export", "Queue", ""],
        d.sites.map((s, i) => {
          const controls = actions(button("Edit", () => site(i), "text", "Edit site " + s.name));
          if (i) controls.append(button("Use as primary", () => {
            d.sites.unshift(...d.sites.splice(i, 1));
            mark(["connection"]);
            settings();
          }));
          if (d.sites.length > 1) controls.append(button("Remove", () => remove(i, "sites"), "text", "Remove site " + s.name));
          return [s.name + (i ? "" : " · primary"), kw(s.import_w), kw(s.export_w), s.stage, controls];
        })),
      feederControls(d), el("h3", "Market and operating assumptions"),
      fields(field("Study name", input("Study name", d.name, x => {
        d.name = x;
        mark(["inventory"]);
      }, "text")), field("Currency", select(picks(["XTS","USD","EUR","GBP","INR"]), charges.currency, x => {
        charges.currency = x;
        mark(["prices"]);
        series();
      }))),
      hint("Rates are user assumptions for this horizon. Changing currency relabels all prices without converting them. Availability, efficiency and stress factors use parts per thousand."),
      modelFields(charges, () => mark(["prices"])));
    const notes = el("textarea");
    notes.value = d.assumptions.join("\n");
    notes.oninput = () => {
      d.assumptions = notes.value.split("\n");
      changed();
    };
    body.append(field("Assumptions · one per line, up to eight lines of 80 characters", notes));
  }

  function claims() {
    const d = state.draft;
    const root = $("claims");
    root.replaceChildren(hint("Each role names the input revision and a UTC validity window. The end is excluded. Synthetic exercises only. A source label cannot verify the information."));
    for (const s of d.sources) {
      function dateField(key, label) {
        const utc = s[key] == null ? "" : new Date(1000 * s[key]).toISOString().slice(0,19);
        const value = input(s.role + " " + label, utc, v => {
          s[key] = v ? Date.parse(v + "Z") / 1000 : null;
          changed();
        }, "datetime-local");
        value.step = "1";
        return field(label, value);
      }
      const mode = (key, values) => select(picks(values), s[key], v => {
        s[key] = v;
        changed();
      }, s.role + " " + key);
      root.append(el("h3", s.role[0].toUpperCase() + s.role.slice(1)), fields(
        field("Reference", input(s.role + " reference", s.reference, v => {
          s.reference = v;
          changed();
        }, "text")),
        field("Origin", mode("origin", ["simulation","estimate","user-input","reported-observation"])),
        field("State", mode("state", ["present","unknown","missing","conflict","revoked"])),
        dateField("recorded", "Recorded (UTC)"), dateField("expires", "Expires (UTC)")));
    }
  }

  function render() {
    $("mode").value = state.draft.policy.mode;
    $("objective").value = state.draft.policy.objective;
    $("minutes").value = state.draft.time.interval_minutes;
    $("template").value = state.template;
    inventory();
    series();
    settings();
    claims();
  }

  $("add").onclick = () => resource();
  $("mode").onchange = event => {
    state.draft.policy.mode = event.target.value;
    mark(["connection"]);
    inventory();
  };
  $("objective").onchange = event => {
    state.draft.policy.objective = event.target.value;
    changed();
  };
  $("minutes").onchange = event => {
    const next = clone(state.draft);
    const spec = next.time;
    const elapsed = (spec.first - 1) * spec.interval_minutes;
    spec.interval_minutes = Number(event.target.value);
    spec.first = 1 + Math.floor(elapsed / spec.interval_minutes);
    event.target.value = state.draft.time.interval_minutes;
    edit("Change to " + spec.interval_minutes + " minutes?",
      el("p", "Values keep their row positions. This changes the study duration and energy totals. The start rounds down to the nearest period. Review prices, outage windows and resource profiles before running."),
      async () => {
        const slots = await calendar(spec, next.periods.length);
        slots.forEach((t, i) => next.periods[i].utc_start = t.utc_start);
        await commit(next, ["prices","profiles","connection"]);
      }, "Change interval");
  };
  return render;
}
