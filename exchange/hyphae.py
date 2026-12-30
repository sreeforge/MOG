"""Read two saved Hyphae APIS formats. No service discovery or equipment interface."""
from datetime import datetime
import math
import re

from capacity.study import digest, require

MAX_UNITS = 256
MAX_READING = 2**31 - 1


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


def emulator(data):
    """Project one apis-emulator sample. Its local time has no UTC offset."""
    rows = []
    times = set()
    for key, row in records(data):
        # apis-web may keep a legacy emu subtree alongside scoped battery data.
        require("apis" not in row and "battery" not in row, "wrong-profile")
        label = row.get("time")
        require(type(label) is str and re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}-"
                                                    r"[0-9]{2}:[0-9]{2}:[0-9]{2}", label),
                "invalid-local-time")
        datetime.strptime(label, "%Y/%m/%d-%H:%M:%S")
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
