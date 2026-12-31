"""Render a reproducible Markdown summary only after the full selection verifies."""
from . import compose, evidence, harbor, study
from .catalog import catalog, select

HIGHLIGHTS = {
    "ainetus": "Mean episode score {reference} → {shifted}, relative gap {relative:.2%}",
    "assetlife": "Median lifetime {median_years:.2f} years",
    "battery-data-alliance": "{samples} cell samples over {duration_s} s, missing current rejected",
    "cds-customer-data": "{energy_kwh:,.0f} kWh in four {interval_s} s intervals",
    "cds-power-systems-data": "Mean load {mean_w:,.0f} W over {duration_s} s",
    "citrineos": "OCPP {ocpp}, {constant_hour_kwh:g} kWh for one hour at constant power",
    "compas": "SCL {edition}, nominal voltage {nominal_v:,} V, {xpath_rules} XPath rules",
    "cupid": "Active {load_w:,} W, reactive {load_var:,} var",
    "data-services": "{journal[events]} distinct events after {journal[deliveries]} deliveries via Kafka",
    "energnn": "{graphs} graphs with selected branch resistance {branch_r_ohm[0][1]:g} Ω",
    "everest": "OCPP {ocpp}, {request[meterValue][0][sampledValue][0][value]:g} W",
    "fidopower": "Demand {demand_mw:g} MW, network losses {losses_mw:g} MW",
    "geisa": "{voltage_v:g} V × {current_a:g} A = {power_w:g} W",
    "grid2op": "Step {step}, total demand {total_demand_mw:g} MW",
    "hyphae": "{ticks} intervals, demand {demand_wh:g} Wh and solar generation {pv_wh:g} Wh",
    "hyphae-apis": "{complete_wh} Wh reported, {cache_replay_wh} Wh on cache replay, freshness {freshness}",
    "node-collective": "{incentives} storage rebates, {required_tables} linked tables and {rejected_examples} invalid examples refused",
    "opendsm": "Hourly baseline RMSE {rmse_kwh:g} kWh over {hours} hours",
    "opengridfm": "Sending power {injection_w:,.3f} W, line loss {line_loss_w:,.3f} W",
    "openleadr": "OpenADR {version}, reply limit {reply_limit}, {status} event acknowledged with {opted}",
    "opensynth": "Quarter-hour autocorrelation {correlations[quarter]:g}",
    "operatorfabric": "First reminder at {reminder_offset_s[0]} s, {remaining_after_delete} after deletion",
    "p-swamp": "{sample_hz:g} Hz, {nominal_v:,.0f} V, inconsistent frame width rejected",
    "seapath": "Synthetic pacing {pacing_us[0]} µs, {missing_count} missing sample",
    "sef": "SPARQL result {energy_kwh:,} kWh, partial answer rejected",
    "shapeshifter": "First settlement period {first_isp}, {window_minutes} minutes, response matched",
    "smart-hems-benchmark": "Forecast RMSE {rmse_kwh:g} kWh, mean absolute error {mae_kwh:g} kWh",
    "trolie": "Limits {limits[0][amps]} A, {limits[1][mw]:g} MW and {limits[2][mvar]:g} Mvar",
    "varen": "Estimated sag {sag_m:g} m over a {span_m:g} m span",
}

DERIVED = {
    "current_margin_a": ("Current margin", "A"),
    "active_margin_kw": ("Active power margin", "kW"),
    "reactive_margin_kvar": ("Reactive power margin", "kvar"),
    "forecast_rmse_kwh": ("Quarter-hour forecast RMSE", "kWh"),
    "hourly_energy_charge_eur": ("Illustrative hourly energy charge", "EUR"),
    "hourly_total_kwh": ("Hourly energy", "kWh"),
}


def highlight(key, data, arch):
    if key in HIGHLIGHTS:
        return HIGHLIGHTS[key].format_map(data)
    if key in (*compose.AC, "sogno"):
        flow = data.get("loaded", data.get("flow", data))
        return ("Receiving voltage {receiving_v:,.3f} V, current {current_a:,.3f} A, "
                "line loss {line_loss_w:,.3f} W").format_map(flow)
    if key in harbor.OPTIMIZERS:
        output = data.get("optimization", data)
        cases = output.get("schedules", [output])
        return ", ".join("{net_cost_eur:,} EUR net at {reserve_kwh:,} kWh reserve".format_map(c) for c in cases)
    if key == "cds-registration":
        return f"{len(data['required'])} required metadata fields, missing coverage rejected"
    if key == "citylearn":
        energy = data["energy_kwh"]
        return f"Stored energy {min(energy):,} to {max(energy):,} kWh, closing at {energy[-1]:,} kWh"
    if key == "covxtreme":
        i = len(data["threshold_a"]) // 2
        return f"Empirical CDF at {data['threshold_a'][i]} A is {data['empirical'][i]:.2%}"
    if key == "dynawo":
        source = "IDA simulation matched" if arch == "amd64" else "Read reference trace with"
        return f"Minimum {min(data['voltage_v']):,.3f} V. {source} {data['benchmark']['points']} points"
    if key == "grid-vantage":
        return (f"OMF feeder with {data['original_lines']} lines and {data['phases']} phases, "
                f"{len(data['separated'])} groups after separation")
    if key == "openstef":
        return "Forecast in kWh by quarter hour " + ", ".join(f"{v:g}" for v in data["forecast_kwh"])
    if key == "ores":
        return f"Filter gain {data.get('notch_gain', data.get('gain_50_hz')):g} at {data.get('notch_hz', 50)} Hz"
    if key == "rtdip":
        return f"{len(data['readings_kwh'])} AMI readings, {data['energy_kwh']:,.0f} kWh"
    if key == "urpx":
        if "checked_start_day" in data:
            return f"Flat rate {data['rate_eur_per_mwh']} EUR/MWh, billing starts on day {data['checked_start_day']}"
        return f"Flat rate {data['rate_eur_per_mwh']} EUR/MWh, ambiguous price rejected"
    raise ValueError("missing-report-projection")


def storage(rows, doc):
    check = harbor.compare(doc, rows)
    schedule = check["schedule"]
    yield "## Storage and transfer limits"
    yield ""
    yield ("Positive power charges the battery. Negative power offsets local demand. "
           "A negative net cost means the modeled discharge credit exceeds the charging cost.")
    yield ""
    yield "| Hour | Tariff (€/MWh) | Power (kW) | Closing energy (kWh) |"
    yield "| ---: | ---: | ---: | ---: |"
    for i, price in enumerate(doc["parameters"]["prices_eur_per_mwh"]):
        yield f"| {i+1} | {price} | {schedule['power_kw'][i]:,} | {schedule['energy_kwh'][i+1]:,} |"
    yield ""
    yield ("The Harbor model repeats the same loads and link limits for six hours. "
           "The minimum gaps below include charging. Each hour assumes the scheduled opening energy.")
    yield ""
    yield "| Harbor scenario | Hours with a gap | Largest minimum gap (kW) |"
    yield "| --- | ---: | ---: |"
    for case in check["scenarios"]:
        yield f"| {case['scenario']} | {case['hours_with_gap']} | {case['maximum_gap_kw']:,} |"
    yield ""
    yield "This is a lossless transport bound. A gap of zero gives no assurance of AC feasibility."
    yield ""


def measurements(keys, rows, summary, *, doc=None, platforms=None):
    """Format measurements only after the caller has verified the original inputs and receipts."""
    lines = []
    by_project = {r["project"]: r for r in rows}
    metadata = catalog(labs=True)
    if summary["derived"]:
        lines.extend(["## Combined results", ""])
        for k, value in sorted(summary["derived"].items()):
            label, unit = DERIVED[k]
            note = " **Limit exceeded.**" if "margin" in k and value < 0 else ""
            lines.append(f"- {label} is {value:,} {unit}.{note}")
        lines.append("")
    lines.extend(["## Component results", "", "| Project | Linux CPU | Selected measurement |",
                  "| --- | --- | --- |"])
    for key in study.ordered(keys):
        record = by_project[key]
        for arch in platforms[key] if platforms else [record["architecture"]]:
            result = highlight(key, record["result"], arch)
            lines.append(f"| {metadata[key]['name']} | {arch} | {result} |")
    lines.append("")
    if doc is not None and set(keys).intersection(harbor.OPTIMIZERS):
        lines.extend(storage(rows, doc))
    if summary["comparisons"]:
        lines.extend(["## Agreement across projects", "",
                      "Each row lists the projects that reported the same value at the agreed precision.", ""])
        for signal, ids in sorted(summary["comparisons"].items()):
            projects = ", ".join(metadata[key]["name"] for key in ids)
            lines.append(f"- **{signal.replace('-', ' ').capitalize()}** · {projects}")
        lines.append("")
    return lines


def render(names, records, *, doc=None):
    """All interpolated strings come from the trusted release or previously checked numeric inputs."""
    keys = select(names, labs=doc is None)
    rows = list(records)
    summary = evidence.compose(keys, rows, study=doc)
    title = "Synthetic LF Energy study" if doc else "Synthetic component checks"
    lines = [f"# {title}", "",
             "All supplied results matched the selected reference checks. "
             "This comparison does not authenticate the sender or authorize operational use.", ""]
    lines.extend(measurements(keys, rows, summary, doc=doc))
    lines.extend(["## Verification", ""])
    if doc is not None:
        lines.append(f"- Study SHA-256 `{summary['study_sha256']}`")
    lines.append(f"- Comparison SHA-256 `{summary['comparison_sha256']}`")
    return "\n".join(lines)
