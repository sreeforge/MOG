"""Lossless panel audit trace for the optional native arithmetic check.

An independent checker gets bounded case inputs, in-service flags, integer minute
results and totals. Site provenance and topology stay in the facility record.
"""
from lfe.catalog import require, sha

REVISION = "mog.panel-trace/v1"
MAX_BYTES = 65_536


def export(facility):
    power = facility.power
    require(power, "no-panel")
    plan = facility.doc["power"]
    active = set(power["in_service"])
    standby, ups = plan["standby"], plan["ups"]
    loads = sorted(plan["loads"], key=lambda a: (a["priority"], a["asset"]))
    lines = []

    def emit(*args):
        lines.append(" ".join("-" if n is None else str(n) for n in args))

    emit(REVISION, facility.head, power["power_model_sha256"], power["case"])
    emit("panel", plan["minutes"], plan["grid_w"], int(plan["grid"] in active),
         int(plan["transfer"] in active), int(plan["panel"] in active), len(loads), power["demand_w"])
    if standby:
        enabled = int({standby["tank"], standby["asset"]} <= active)
        emit("generator", enabled, standby["rated_w"], standby["delay_min"], standby["ramp_w_per_min"],
             standby["fuel_wh"], standby["start_wh"], standby["eta_out"])
    else:
        emit("generator", "-")
    if ups:
        emit("ups", int(ups["asset"] in active), ups["discharge_w"], ups["capacity_wh"],
             ups["initial_wh"], ups["reserve_wh"], ups["eta_out"])
    else:
        emit("ups", "-")
    for load in loads:
        k = load["asset"]
        cooling = facility.site.assets[k]["kind"] in ("cooling-loop", "chiller")
        emit("load", k, load["priority"], load["watts"], int(k in active), int(cooling))
    for row in power["rows"]:
        emit("minute", row["minute"], row["grid_w"], row["generator_w"], row["generator"],
             row["fuel_ticks"], row["ups_w"], row["ups_ticks"], row["ups_wh"], row["unserved_w"],
             *(row["deficits_w"].get(a["asset"], 0) for a in loads))
    emit("total", power["unserved_w_min"], power["unserved_wh"], power["fuel_used_wh"])
    text = "\n".join(lines) + "\n"
    raw = text.encode("ascii")
    require(len(raw) <= MAX_BYTES, "panel-trace-size")
    return dict(revision=REVISION, basis=facility.head, operational_authority=False,
                power_model_sha256=power["power_model_sha256"], text=text, sha256=sha(raw))
