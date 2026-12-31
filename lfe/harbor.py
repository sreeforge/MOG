"""Screen a verified six-hour storage schedule against MOG's synthetic transfer example."""
from datetime import timedelta

from capacity import study as transfer
from exchange.native_flexmeasures import START
from . import evidence
from .catalog import decode, encode, require, sha
from .study import check_study

OPTIMIZERS = ("flexmeasures", "rtc-tools")


def load(path):
    """Accept only a reproducible MOG transfer report, never an arbitrary network model."""
    with path.open("rb") as stream:
        raw = decode(stream.read(65537), 65536)
    require(type(raw) is dict and type(raw.get("request")) is dict, "expected-transfer")
    report = transfer.calculate(raw["request"])
    require(encode(raw) == encode(report), "transfer-report-mismatch")
    return report


def hour(i, model, power, energy):
    """Hold the storage exchange fixed. Remove the optional storage source before solving."""
    store = model["battery"]
    start, end = energy[i:i + 2]
    flow = power[i]  # Positive is charging, negative offsets the load at the district.
    require(abs(flow) <= store["power_limit_kw"] and end - start == flow and
            all(store["reserve_kwh"] <= level <= store["capacity_kwh"] for level in (start, end)),
            "storage-bounds")
    local, = [load for load in model["loads"] if load["bus"] == store["bus"]]
    require(local["demand_kw"] + flow >= 0, "district-export-unsupported")
    demand = sum(load["demand_kw"] for load in model["loads"])
    arcs = [(key, u, v, cap + flow if key == local["id"] else cap)
            for key, u, v, cap in transfer.capacities(model) if key != store["id"]]
    required = demand + flow
    available = sum(limit for _, origin, _, limit in arcs if origin == "+")
    maximum, cut = transfer.bound(arcs)
    gap = required - maximum
    supply_gap = max(0, required - available)
    require(gap >= supply_gap, "inconsistent-transfer")
    timestamp = (START + timedelta(hours=i)).isoformat().replace("+00:00", "Z")
    return dict(start_utc=timestamp, opening_kwh=start, closing_kwh=end, battery_net_load_kw=flow,
                grid_requirement_kw=required, grid_delivery_upper_kw=maximum,
                shortfall_lower_kw=gap, supply_gap_kw=supply_gap, transfer_gap_kw=gap - supply_gap,
                minimum_cut=cut)


def screen(report, schedule):
    model = report["snapshot"]
    store = model["battery"]
    require(model["topology_revision"] == "harbor/v1" and model["duration_minutes"] == 60
            and model["start_utc"] == START.isoformat().replace("+00:00", "Z"), "time-or-topology")
    require(store == dict(id="store-1", bus="district", capacity_kwh=16000, opening_kwh=6000,
                          reserve_kwh=schedule["reserve_kwh"], power_limit_kw=8000), "battery-mismatch")
    power, energy = schedule["power_kw"], schedule["energy_kwh"]
    require(len(power) == 6 and len(energy) == 7 and energy[0] == energy[-1] == store["opening_kwh"],
            "schedule-extent")
    hours = [hour(i, model, power, energy) for i in range(6)]
    gaps = [h["shortfall_lower_kw"] for h in hours]
    return dict(scenario=model["scenario"], transfer_snapshot_sha256=report["snapshot_sha256"],
                baseline_hour=report["result"], intervals=hours, hours_with_gap=sum(g > 0 for g in gaps),
                maximum_gap_kw=max(gaps), full_schedule_with_loads_possible_in_model=not any(gaps))


def compare(doc, receipts, *, source=None):
    doc = check_study(doc)
    rows = list(receipts)
    verified = evidence.compose(doc["projects"], rows, study=doc)
    data = {r["project"]: r["result"] for r in rows}
    selected = [name for name in OPTIMIZERS if name in data]
    require(selected, "storage-optimizer-required")
    schedule = data[selected[0]]
    require(all(encode(data[k]) == encode(schedule) for k in selected), "schedule-disagreement")
    cases = [load(source)] if source is not None else [
        transfer.calculate(dict(transfer.defaults(key), reserve_kwh=schedule["reserve_kwh"]))
        for key in sorted(transfer.SCENARIOS)]
    result = dict(revision="mog.lfe-harbor/v1", mode="synthetic", operational_authority=False,
                  comparison_sha256=verified["comparison_sha256"], optimizers=selected,
                  citylearn_replay="citylearn" in data, schedule=schedule,
                  scenarios=[screen(case, schedule) for case in cases],
                  assumptions=["Repeat the initial demand, generation and link limits in each hour.",
                               "Positive power charges storage. Discharge offsets district demand only.",
                               "Gaps include charging. Later hours assume the proposed inventory path.",
                               "Lossless directed transport only. No dispatch, AC or safety assessment."])
    return dict(result, report_sha256=sha(encode(result)))
