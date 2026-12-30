"""Read saved Hyphae APIS data. No service discovery or equipment interface."""
from datetime import datetime, timedelta
import math
import re

from capacity.study import digest, require

MAX_UNITS = 256
MAX_READING = 2**31 - 1
MAX_STEPS = 288


def identifier(value):
    require(type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value)
            and value != "NA", "invalid-identity")
    return value


def number(value, maximum=MAX_READING):
    require(type(value) in (int, float) and 0 <= value <= maximum, "invalid-reading")
    return value


def records(data):
    require(type(data) is dict and 1 <= len(data) <= MAX_UNITS, "invalid-unit-count")
    for key, row in sorted(data.items()):
        require(type(row) is dict and type(row.get("oesunit")) is dict, "missing-unit")
        require(identifier(key) == row["oesunit"].get("id"), "unit-mismatch")
        yield key, row


def report(profile, rows, **fields):
    charges = [row["rsoc_percent"] for row in rows]
    snapshot = dict(profile=profile, unit_count=len(rows), units=rows,
                    min_rsoc_percent=min(charges), max_rsoc_percent=max(charges), **fields)
    return {"revision": "mog.storage-snapshot/v1", "mode": "synthetic",
            "snapshot": snapshot, "snapshot_sha256": digest(snapshot),
            "freshness": "unknown", "native_import_verified": False,
            "operational_authority": False, "telemetry": False}


def web(data):
    """Project an apis-web /get/log response onto one community and cluster."""
    rows = []
    scope = None
    for key, row in records(data):
        unit = row["oesunit"]
        pair = identifier(unit.get("communityId")), identifier(unit.get("clusterId"))
        require(scope is None or pair == scope, "mixed-scope")
        scope = pair
        require(type(row.get("apis")) is dict and type(row.get("battery")) is dict,
                "missing-battery")
        wh = row["apis"].get("remaining_capacity_wh")
        require(type(wh) is int and 0 <= wh <= MAX_READING, "invalid-remaining-wh")
        percent = number(row["battery"].get("rsoc"), 100)
        require(percent > 0 or wh == 0, "inconsistent-charge")
        rows.append(dict(id=key, remaining_wh=wh, rsoc_percent=percent))

    return report("hyphae.apis-web/v1", rows, community_id=scope[0], cluster_id=scope[1],
                  remaining_wh=sum(row["remaining_wh"] for row in rows))


def inventory(data):
    """Compare an APIS Web response to an independently supplied member list."""
    require(type(data) is dict and set(data) == {"community_id", "cluster_id", "unit_ids", "records"},
            "invalid-inventory-fields")
    scope = identifier(data["community_id"]), identifier(data["cluster_id"])
    roster = data["unit_ids"]
    require(type(roster) is list and 1 <= len(roster) <= MAX_UNITS, "invalid-roster")
    expected = {identifier(uid) for uid in roster}
    require(len(expected) == len(roster), "duplicate-member")
    require(type(data["records"]) is dict and data["records"].keys() == expected,
            "roster-mismatch")
    result = web(data["records"])
    snapshot = result["snapshot"]
    require((snapshot["community_id"], snapshot["cluster_id"]) == scope, "unexpected-scope")
    return dict(result, roster_matched=True)


def local_time(label):
    require(type(label) is str and re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}-"
                                                r"[0-9]{2}:[0-9]{2}:[0-9]{2}", label),
            "invalid-local-time")
    return datetime.strptime(label, "%Y/%m/%d-%H:%M:%S")


def emulator(data):
    """Project one apis-emulator sample. Its local time has no UTC offset."""
    rows = []
    times = set()
    for key, row in records(data):
        # apis-web may keep a legacy emu subtree alongside scoped battery data.
        require("apis" not in row and "battery" not in row, "wrong-profile")
        label = row.get("time")
        local_time(label)
        times.add(label)
        require(len(times) == 1, "mixed-local-time")
        emu = row.get("emu")
        require(type(emu) is dict, "missing-emulator")
        rows.append(dict(id=key, rsoc_percent=number(emu.get("rsoc"), 100),
                         demand_w=number(emu.get("ups_output_power")),
                         pv_w=number(emu.get("pvc_charge_power"))))

    demand = math.fsum(row["demand_w"] for row in rows)
    pv = math.fsum(row["pv_w"] for row in rows)
    return report("hyphae.apis-emulator/v1", rows, local_time=times.pop(), utc_offset=None,
                  demand_w=demand, pv_w=pv, demand_minus_pv_w=demand - pv)


def series(data):
    """Integrate fixed simulator steps. The emulator labels each step at its end."""
    require(type(data) is dict and set(data) == {"start_local", "end_local", "step_seconds",
                                                "samples"}, "invalid-series-fields")
    seconds, samples = data["step_seconds"], data["samples"]
    require(type(seconds) is int and 1 <= seconds <= 3600, "invalid-step")
    require(type(samples) is list and 1 <= len(samples) <= MAX_STEPS, "invalid-sample-count")
    start, end = local_time(data["start_local"]), local_time(data["end_local"])
    step = timedelta(seconds=seconds)
    require(end - start == len(samples) * step, "incomplete-series")

    snapshots = []
    for i, sample in enumerate(samples, 1):
        snap = emulator(sample)["snapshot"]
        require(local_time(snap["local_time"]) == start + i * step, "nonconsecutive-step")
        # The single-snapshot reader checks each unit's identity and sorts by ID.
        require(sample.keys() == samples[0].keys(), "changed-unit-set")
        snapshots.append(snap)

    rows = []
    for i, last in enumerate(snapshots[-1]["units"]):
        readings = [s["units"][i] for s in snapshots]
        rows.append({"id": last["id"], "final_rsoc_percent": last["rsoc_percent"],
                     "demand_wh": math.fsum(r["demand_w"] for r in readings) * seconds / 3600,
                     "pv_wh": math.fsum(r["pv_w"] for r in readings) * seconds / 3600})
    summary = {"start_local": data["start_local"], "end_local": data["end_local"],
               "step_seconds": seconds, "sample_count": len(samples), "utc_offset": None,
               "unit_count": len(rows), "units": rows, "snapshots_sha256": digest(snapshots),
               "demand_wh": math.fsum(r["demand_wh"] for r in rows),
               "pv_wh": math.fsum(r["pv_wh"] for r in rows)}
    return {"revision": "mog.emulator-series/v1", "mode": "synthetic",
            "series": summary, "series_sha256": digest(summary),
            "freshness": "unknown", "native_import_verified": False,
            "operational_authority": False, "telemetry": False}
