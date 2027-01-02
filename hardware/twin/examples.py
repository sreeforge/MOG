"""Invented facilities. No facility, aircraft, utility or equipment performance data."""
from functools import lru_cache

from .. import assurance, examples as ex
from ..values import choice, digest, iso, timestamp
from . import REVISION, missions

NOW = timestamp("2027-01-15T11:45:00Z")
SITES = {
    "ridge": ("North Ridge", "Utility campus"),
    "warehouse": ("West Works", "Robotic warehouse"),
    "aviation": ("Lake Point", "Aviation facilities"),
    "compute": ("East Fork", "Data center"),
    "station": ("Pine Creek", "Substation"),
}


def _yard(key):
    site = ex.station()
    site.update(id=key, name=SITES[key][0], now=NOW, reference="Synthetic facility exercise 1")
    del site["inspection"], site["response"]
    site["samples"] = [ex.sample("oil", 4000 + 160 * temp, i+1, NOW-(7-i)*900000)
                       for i, temp in enumerate((74, 76, 78, 79, 81, 83, 85, 86))] + site["samples"][8:]
    for p in site["points"]:
        p["ttl_ms"] = 1_800_000
    for s in site["samples"][8:]:
        s.update(at=NOW, received=NOW)
        if s["point"] in ("ground", "air"):
            s["raw"] = ex.robot_reading("QD-08" if s["point"] == "ground" else "DR-07", .82, NOW)
        elif s["point"] == "coolant":
            s["raw"]["ReadingTime"] = iso(NOW)
    for k in ("assets", "points", "samples", "links"):
        skip = set()
        if key != "ridge":
            skip.update(("DR-07", "air", "CAM-07"))
        if key not in ("ridge", "warehouse"):
            skip.update(("QD-08", "ground", "CAM-08", "DOCK"))
        if key in ("station", "aviation"):
            skip.update(("CL-06", "coolant", "PV-04", "INV-04", "solar", "BT-05", "reserve"))
        site[k] = [row for row in site[k] if not any(row.get(f) in skip
                   for f in ("id", "point", "from", "to"))]
    return site


def _add(site, key, name, kind, parent=None, zone="facility"):
    a = ex.asset(key, name, kind, zone, parent)
    site["assets"].append(a)
    return a


def _feed(site, *chain):
    for a, b in zip(chain, chain[1:]):
        site["links"].append(ex.link(a, b))


def _panel(site, pos):
    items = {
        "HALL": ("Data hall", "data-hall", 41, 24),
        "ATS": ("Transfer switch", "transfer-switch", 29, 4),
        "GEN": ("Standby generator", "generator-set", 34, 4),
        "TANK": ("Fuel storage", "fuel-tank", 39, 4),
        "UPS": ("Protected supply", "ups", 26, 16),
        "PDU": ("Hall panel", "pdu", 32, 16),
        "RACK": ("Server rack", "rack", 41, 24),
        "HOST": ("Planning host", "server", 41, 22),
        "CHILL": ("Hall cooling", "chiller", 53, 31),
        "LAN": ("Access switch", "network-switch", 53, 16),
        "MOG": ("MOG workspace", "software-service", 41, 20),
    }
    aviation = site["id"] == "aviation"
    if aviation:
        # Grouped light loads and symbolic power equipment, never design or siting advice.
        items = {k: (*items[k][:2], e, n) for k, e, n in (
            ("ATS", 21, 28), ("GEN", 25, 28), ("TANK", 30, 28),
            ("UPS", 21, 18), ("PDU", 27, 18))}
        items["PDU"] = ("Field panel", "pdu", 27, 18)
        items.update({"L-HELI": ("Heliport lights", "landing-light", -28, -34),
                      "L-PLANE": ("Runway lights", "landing-light", 25, -76)})
    for k, (name, kind, e, n) in items.items():
        parent = {"HOST": "RACK", "MOG": "HOST", "RACK": "HALL"}.get(k)
        _add(site, k, name, kind, parent)
        pos[k] = [e, n, 0]
    _feed(site, "BUS", "ATS", "UPS", "PDU")
    _feed(site, "TANK", "GEN", "ATS")
    if aviation:
        loads = []
        for i, k in enumerate(("HELI", "PLANE")):
            light = "L-" + k
            _feed(site, "PDU", light)
            for end in ("0", "1"):
                site["links"].append(ex.link(k + end, light, "depends-on"))
            loads.append(dict(asset=light, watts=(1200, 2000)[i], priority=i+1))
        return dict(reference="Illustrative lighting groups and standby assumptions", minutes=30,
                    grid="BUS", grid_w=5000, transfer="ATS", panel="PDU", loads=loads,
                    standby=dict(asset="GEN", tank="TANK", rated_w=4000, delay_min=2,
                                 ramp_w_per_min=2500, fuel_wh=12000, start_wh=250, eta_out=350),
                    ups=dict(asset="UPS", discharge_w=3500, eta_out=950, capacity_wh=500,
                             initial_wh=300, reserve_wh=75))
    site["links"].extend([ex.link("CHILL", "RACK", "cools"), ex.link("HOST", "CHILL", "depends-on"),
                         ex.link("MOG", "LAN", "depends-on")])
    loads = [("HOST", 12000), ("CHILL", 5000), ("LAN", 1000)]
    if "DOCK" in pos:
        loads.append(("DOCK", 2000))
    if site["id"] == "warehouse":
        # Both warehouse missions require the same powered material transfer.
        # The housed spare still has to reach the appropriate bay and be reviewed.
        loads.extend([("STORE", 6000), ("BELT", 1000)])
        site["links"].append(ex.link("STORE", "BELT", "depends-on"))
    for asset, w in loads:
        _feed(site, "PDU", asset)
    return dict(reference="Assumed panel loads and one-minute response 1", minutes=15,
                grid="BUS", grid_w=40000, transfer="ATS", panel="PDU",
                standby=dict(asset="GEN", tank="TANK", rated_w=24000, delay_min=2,
                             ramp_w_per_min=12000, fuel_wh=20000, start_wh=300, eta_out=350),
                ups=dict(asset="UPS", discharge_w=23000, eta_out=950, capacity_wh=2000,
                         initial_wh=1600, reserve_wh=400),
                loads=[dict(asset=a, watts=w, priority=i+1) for i, (a, w) in enumerate(loads)])


def _electric(site, profiles, pos, task, key, name, kind, e, n, base, target, **options):
    vehicle = _add(site, key, name, kind, zone="fleet")
    pos[key] = [e, n, 0]
    battery = "agv/v1" if kind == missions.AGV else "robot-battery/v1"
    vehicle["ports"] = [ex.port(battery)]
    meter = "B-" + key
    guided = kind == missions.AGV
    site["points"].append(ex.point(meter, "Charge", key, battery, "%",
                                    {} if guided else dict(frame=key), ttl=1800000))
    sample = dict(batteryCharge=78, charging=False) if guided else ex.robot_reading(key, .76, NOW)
    site["samples"].append(ex.sample(meter, sample, at=NOW))
    payload = "P-" + key
    k = missions.PAYLOADS[task][0]
    _add(site, payload, k.capitalize(), k, key, "fleet")
    profiles.append(dict(id="use-"+key, vehicle=key, base=base, target=target, payload=payload,
                         task=task, duration_s=180, charge=meter, cost_milli=16000,
                         reserve_milli=25000, **options))


def _workshop(site, profiles, pos):
    for key, name, kind, e, n in (
        ("WORKS", "Robotic warehouse", "warehouse", -29, -46),
        ("STORE", "Automated storage and retrieval", "automated-storage", -39, -46),
        ("BELT", "Material transfer", "conveyor", -27, -51),
        ("LOAD", "Loading bay", "loading-bay", -16, -46),
    ):
        _add(site, key, name, kind, None if key == "WORKS" else "WORKS")
        pos[key] = [e, n, 0]
    _add(site, "ITEM", "Spare housing", "spare-part")
    _electric(site, profiles, pos, "deliver", "AMR", "Mobile robot", missions.AMR,
              -31, -43, "STORE", "BAY", part="SPARE")
    _electric(site, profiles, pos, "deliver", "AGV", "Guided vehicle", missions.AGV,
              -22, -43, "STORE", "LOAD", part="ITEM")


def _airfield(site, profiles, pos):
    _add(site, "HGR", "Aircraft hangar", "hangar")
    pos["HGR"] = [53, 12, 0]
    for k, vehicle, pad, n in (("HELI", "helicopter", "heliport", -34),
                                ("PLANE", "fixed-wing-aircraft", "runway", -76)):
        _add(site, k, vehicle.capitalize(), vehicle, zone="fleet")
        pos[k] = [-12, n, 0]
        for i, e in enumerate((-12, 75)):
            _add(site, k+str(i), ("Origin " if not i else "Destination ") + pad, pad)
            pos[k+str(i)] = [e, n, 0]
        profiles.append(dict(id="use-"+k, task="flight", vehicle=k, base=k+"0", target=k+"1",
                             duration_s=600, endurance_s=6600, reserve_s=3000))


def _service(site, profiles, pos):
    _add(site, "FILTER", "Cooling filter", "air-filter", "CL-06")
    _add(site, "SPARE", "Replacement filter", "spare-part")
    _add(site, "BAY", "Service bay", "service-bay")
    pos.update(BAY=[35, -58, 0], FILTER=[5, 4, 0])
    inspection = dict(task="inspect", target="TX-01", point="oil", scene="chipped-insulator")
    if site["id"] == "ridge":
        _add(site, "PAD", "Drone pad", "drone-pad")
        pos.update(PAD=[69, -6, 0], **{"DR-07": [69, -6, 0]})
        site["links"].append(ex.link("PAD", "DOCK", "depends-on"))
        profiles.append(dict(id="aerial", vehicle="DR-07", base="PAD", charge="air", payload="CAM-07",
                             duration_s=180, cost_milli=19000, reserve_milli=25000, **inspection))
    profiles.append(dict(id="patrol", vehicle="QD-08", base="DOCK", charge="ground", payload="CAM-08",
                         duration_s=240, cost_milli=15000, reserve_milli=25000, **inspection))
    _electric(site, profiles, pos, "inspect", "UGV", "Survey rover", missions.UGV,
              32, -47, "DOCK", "TX-01", point="oil", scene="reference-transformer")
    _electric(site, profiles, pos, "maintain", "TRUCK", "Service truck", missions.TRUCK,
              54, -41, "BAY", "FILTER", point="oil", spare="SPARE")


def example(key="ridge"):
    name, facility = SITES[choice(key, SITES, "unknown-facility")]
    site = _yard(key)
    pos = {"TX-01": [0, 0, 0], "BUS": [-28, 14, 0], "GRID": [-40, 29, 0],
           "PV-04": [9, -55, 0], "BT-05": [29, -40, 0], "CL-06": [4, 5, 0],
           "DOCK": [31, -52, 0], "QD-08": [33, -50, 0]}
    for i, (e, n) in enumerate(((-49, 55), (-16, 68), (21, 74))):
        k = "TWR-"+str(i+1)
        _add(site, k, "Line tower "+str(i+1), "tower", zone="field")
        site["links"].append(ex.link(k, "GRID", "connects"))
        pos[k] = [e, n, 0]
    pos = {k: v for k, v in pos.items() if any(a["id"] == k for a in site["assets"])}
    profiles = []
    if key in ("ridge", "warehouse"):
        _service(site, profiles, pos)
    if key == "warehouse":
        _workshop(site, profiles, pos)
    if key == "aviation":
        _airfield(site, profiles, pos)
    has_hall = key in ("ridge", "warehouse", "compute")
    power = _panel(site, pos) if has_hall or key == "aviation" else None
    for a in site["assets"]:
        config = digest(["fixture", a["id"]])
        a.update(commissioned=True, interlock=True, patch="current", support_end=NOW+86_400_000)
        a["assurance"] = dict(alias="Lab-"+a["id"], checked_at=NOW-30000, review_due=NOW+3600000,
                              credential_until=None, binding=assurance.binding(a, site["points"], site["links"]),
                              expected_config=config, reported_config=config, exposure="reviewed")
    policy = None
    if profiles:
        kinds = {a["id"]: a["kind"] for a in site["assets"]}
        gates = {c: True for p in profiles for c in missions.checks(p["task"], kinds[p["vehicle"]])}
        policy = dict(reference="Invented checks for training only", jurisdiction="US training scenario",
                      checked_at=NOW, ttl_ms=1800000, conditions=gates, profiles=profiles)
    survey = dict(reference="Illustrative local grid", origin=None, uncertainty_mm=5000,
                  positions={k: [v*1000 for v in xyz] for k, xyz in pos.items()})
    return dict(revision=REVISION, facility=facility, site=site, survey=survey, operations=policy,
                power=power, host="MOG" if has_hall else None, case="normal")

def _structure(site):
    return digest([sorted((a["id"], a["kind"], a["parent"]) for a in site["assets"]),
                   sorted((e["from"], e["relation"], e["to"]) for e in site["links"])])


@lru_cache(maxsize=len(SITES))
def _built_in(key):
    doc = example(key)
    return (_structure(doc["site"]), doc["survey"]["positions"],
            frozenset(a["id"] for a in doc["site"]["assets"]))


def illustration(site, survey):
    """Only show template scenery for the exact fictional layout, never by name alone."""
    key = site.doc["id"]
    if key in SITES and site.lane == "simulated":
        structure, positions, original = _built_in(key)
        if survey["positions"] != positions or not original <= site.assets.keys():
            return None
        # Unplaced additions from file review have no geometry. They may neither
        # replace a depicted component nor introduce supply or control edges.
        unseen = site.assets.keys() - original
        if any(site.assets[k]["stage"] != "unverified" or site.assets[k].get("commissioned", True)
               or site.assets[k]["parent"] is not None for k in unseen):
            return None
        visible = []
        for e in site.doc["links"]:
            if {e["from"], e["to"]} & unseen:
                if (e["relation"] != "measures" or e["from"] not in unseen
                        or site.assets[e["from"]]["kind"] != "external-monitor"):
                    return None
            else:
                visible.append(e)
        if _structure(dict(assets=[site.assets[k] for k in original], links=visible)) == structure:
            return key
    return None
