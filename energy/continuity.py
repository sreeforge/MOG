"""Single-interval exposure to loss of one scheduled supply. No automatic redispatch."""
from lfe.catalog import require


def sources(step):
    yield "grid", step["power_w"]["import"]
    if step["gas"]:
        yield step["gas"]["id"], step["power_w"]["turbine"]
    for a in step["solar"]:
        yield a["id"], a["local_w"] + a["export_w"]
    for a in step["storage"]:
        yield a["id"], a["discharge_w"]


def screen(schedule, minutes):
    """Hold other injections fixed. Stop exports and charging before reducing served load."""
    by_id = {}
    for i, step in enumerate(schedule):
        w = step["power_w"]
        supply = dict(sources(step))
        require(sum(supply.values()) == w["served"] + w["charge"] + w["export"],
                "exposure-balance")
        for key, lost in supply.items():
            residual = sum(supply.values()) - lost
            additional = max(0, w["served"] - residual)
            reduction = additional
            affected = []
            for load in reversed(step["loads"]):
                shed = min(reduction, load["served_w"])
                if shed:
                    affected.append(dict(id=load["id"], priority=load["priority"], additional_w=shed))
                reduction -= shed
            require(reduction == 0 and additional == max(0, lost - w["charge"] - w["export"]),
                    "exposure-allocation")
            by_id.setdefault(key, []).append(dict(index=i, lost_supply_w=lost,
                forgone_export_or_charge_w=lost - additional,
                baseline_unserved_w=w["unserved"], additional_unserved_w=additional,
                total_unserved_w=additional + w["unserved"], affected=affected))
    traces = []
    for key, rows in by_id.items():
        peak = max(rows, key=lambda r: r["additional_unserved_w"])
        traces.append(dict(omitted=key, peak_index=peak["index"],
                           peak_additional_w=peak["additional_unserved_w"],
                           peak_interval_w_min=peak["additional_unserved_w"] * minutes, rows=rows))
    worst = max(traces, key=lambda t: t["peak_additional_w"])
    return dict(revision="mog.scheduled-supply-loss/v1", traces=traces,
                maximum_additional_w=worst["peak_additional_w"],
                worst_omission=worst["omitted"] if worst["peak_additional_w"] else None,
                assumptions=["one supplied interval at a time, beginning at its left boundary",
                             "no subsequent state propagation or ramp response",
                             "other resources hold scheduled injections",
                             "exports and charging may stop before any additional load shedding",
                             "no probability, AC validation or switching feasibility"])
