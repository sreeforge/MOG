"""Turn a freshly computed or verified MOG dispatch window into a read-only modeled twin."""
from lfe.catalog import require
from . import examples as ex
from .site import Site
from .values import MAX_SAMPLES, digest, integer, timestamp

FAMILIES = {"load": "load", "solar": "solar-array", "home-storage": "home-battery",
            "industrial-storage": "industrial-battery", "gas-turbine": "gas-turbine"}


def _when(slot):
    # The energy calendar has minute resolution with an explicit Z.
    return timestamp(slot["utc_end"].removesuffix("Z") + ":00Z")


def projection(report, end=None):
    """Internal boundary. The caller must use energy.study.plan or storage.read first."""
    require(report["selected"] is not None, "study-unresolved")
    times = report["calendar"]
    end = len(times) if end is None else integer(end, 1, len(times), "interval-index")
    request = report["request"]
    source = digest(report)
    doc = ex.empty(request["name"].strip()[:64].rstrip(), "study", "modeled", _when(times[end-1]))
    doc.update(study_sha256=source, owner="planning")
    doc["assets"] = [
        ex.asset("bus", "Site bus", "bus"),
        ex.asset("grid", "Grid supply", "grid-supply"),
        ex.asset("Model", "Dispatch study", "asset-register", ports=[ex.port("study/v1")]),
    ]
    doc["links"] = [ex.link("grid", "bus")]
    ttl = request["time"]["interval_minutes"] * 60000

    def series(key, label, target, unit="W"):
        doc["points"].append(ex.point(key, label, target, "study/v1", unit,
                                      dict(tag=key), "Model", ttl))

    series("Grid", "Import minus export", "grid")
    series("Shed", "Unserved load", "bus")
    doc["links"] += [ex.link("Model", name, "measures") for name in ("grid", "bus")]
    for i, item in enumerate(request["assets"]):
        kind, name = item["kind"], item["id"]
        doc["assets"].append(ex.asset(name, item["name"].strip()[:64].rstrip(), FAMILIES[kind]))
        doc["links"].extend([ex.link("Model", name, "measures"),
                             ex.link("bus", name) if kind == "load" else ex.link(name, "bus")])
        if kind == "load":
            series("P" + str(i), "Served including cooling", name)
            if item["cooling_permille"]:
                target = "Cooling" + str(i)
                doc["assets"].append(ex.asset(target, "Cooling for " + name, "cooling-loop",
                                              "facility", name))
                doc["links"] += [ex.link("Model", target, "measures"), ex.link(target, name, "cools")]
                series("C" + str(i), "Requested cooling", target)
        elif kind in ("home-storage", "industrial-storage"):
            series("P" + str(i), "Discharge minus charge", name)
            series("E" + str(i), "Stored energy at end", name, "Wh")
            doc["links"].append(ex.link("bus", name))
        else:
            series("P" + str(i), "Active generation", name)
    for item in doc["assets"]:
        item.update(source="Energy study " + source, stage="planned", owner="planning")
    start = max(0, end - min(8, MAX_SAMPLES // len(doc["points"])))
    doc["reference"] = (f"MOG intervals {start + 1}–{end} of {len(times)}. "
                        "Average W and end Wh at interval close.")
    for pos in range(start, end):
        slot = report["selected"]["intervals"][pos]
        powers = slot["power_w"]
        observed = {"Grid": powers["import"] - powers["export"], "Shed": powers["unserved"]}
        loads = {row["id"]: row for row in slot["loads"]}
        pv = {row["id"]: row for row in slot["solar"]}
        storage = {row["id"]: row for row in slot["storage"]}
        for i, item in enumerate(request["assets"]):
            uid = item["id"]
            if uid in loads:
                power = loads[uid]["served_w"]
                if item["cooling_permille"]:
                    observed["C" + str(i)] = loads[uid]["cooling_w"]
            elif uid in pv:
                power = pv[uid]["local_w"] + pv[uid]["export_w"]
            elif uid in storage:
                power = storage[uid]["discharge_w"] - storage[uid]["charge_w"]
                observed["E" + str(i)] = storage[uid]["soc_wh"]
            else:
                require(slot["gas"]["id"] == uid, "unknown-dispatch-asset")
                power = slot["gas"]["output_w"]
            observed["P" + str(i)] = power
        for point in doc["points"]:
            key = point["id"]
            value = dict(tag=key, unit=point["unit"], milli=1000 * observed[key])
            doc["samples"].append(ex.sample(key, value, pos+1, _when(times[pos])))
    return Site(doc).doc
