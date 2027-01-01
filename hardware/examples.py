"""Small invented sites and frames. All times, ratings, thresholds and ownership are fictional."""
from . import assurance
from .site import CODECS, FLAGS
from .values import REVISION, digest, iso, timestamp

NOW = timestamp("2027-01-15T08:00:00Z")


def empty(name="North station", key="north", lane="simulated", now=NOW):
    return dict(revision=REVISION, id=key, name=name, owner="station", lane=lane, now=now,
                reference="Invented training site v1", assets=[], links=[], points=[], samples=[])


def asset(key, name, kind, zone="station", parent=None, **extra):
    return dict(id=key, name=name, kind=kind, zone=zone, owner="station", parent=parent,
                source="Bench inventory v1", stage="in-service", **extra)


def port(codec, key="signal", link="file", clock="model"):
    profile = CODECS[codec]
    return dict(id=key, link=link, protocol=profile.protocol, version=profile.version,
                clock=clock, security="isolated", uncertainty_ms=0)


def point(key, name, target, codec, unit, mapping, via=None, ttl=180000, **extra):
    return dict(id=key, name=name, asset=target, via=via or target, port="signal",
                codec=codec, map=mapping, unit=unit, ttl_ms=ttl, **extra)


def sample(key, raw, seq=1, at=NOW, quality="good"):
    return dict(point=key, raw=raw, op="sample", seq=seq, at=at, received=at, quality=quality)


def link(start, end, relation="feeds"):
    return dict({"from": start}, to=end, relation=relation)


def robot_reading(key, ratio, at=NOW):
    stamp = dict(sec=at // 1000, nanosec=(at % 1000) * 1_000_000)
    return dict(header=dict(frame_id=key, stamp=stamp), percentage=ratio,
                present=True, power_supply_health=1)


def station():
    site = empty()
    ready = dict(interlock=True, commissioned=True, patch="current", support_end=NOW+86_400_000)
    site["assets"] = [
        asset("TX-01", "Main transformer", "transformer", **ready),
        asset("RY-02", "Bay relay", "protection-relay", "protected",
              ports=[port("asdu/v1", link="fiber")], firmware="bench-2", patch="current"),
        asset("MT-03", "Site meter", "revenue-meter", ports=[port("cosem/v1")]),
        asset("PV-04", "Solar array", "solar-array", "field"),
        asset("BT-05", "Battery bank", "industrial-battery",
              ports=[port("register/v1", link="rs485")]),
        asset("CL-06", "Cooling loop", "cooling-loop", "facility", ports=[port("facility/v1")],
              **ready),
        asset("DR-07", "Survey drone", "drone", "fleet", **ready, ports=[port("robot-battery/v1")]),
        asset("QD-08", "Patrol dog", "quadruped", "fleet", **ready, ports=[port("robot-battery/v1")]),
        asset("OIL-01", "Oil sensor", "temperature-sensor", parent="TX-01",
              ports=[port("loop/v1", link="analog")], **ready),
        asset("INV-04", "Solar inverter", "solar-inverter", "field", "PV-04",
              ports=[port("solar/v1", link="ethernet")]),
        asset("GRID", "Grid supply", "grid-supply"),
        asset("BUS", "Main bus", "bus"),
        asset("CAM-07", "Aerial imager", "thermal-camera", "fleet", "DR-07", **ready),
        asset("CAM-08", "Ground imager", "thermal-camera", "fleet", "QD-08", **ready),
        asset("DOCK", "Shared dock", "dock", "fleet", **ready),
    ]
    site["links"] = [link("GRID", "TX-01"), link("TX-01", "BUS"), link("PV-04", "BUS"),
                     link("BUS", "BT-05"), link("BUS", "CL-06"), link("OIL-01", "TX-01", "measures"),
                     link("CL-06", "TX-01", "cools"), link("RY-02", "TX-01", "protects"),
                     link("DOCK", "DR-07", "charges"), link("DOCK", "QD-08", "charges"),
                     link("DR-07", "DOCK", "depends-on"), link("QD-08", "DOCK", "depends-on")]
    obis = [1, 0, 1, 8, 0, 255]
    site["points"] = [
        point("oil", "Oil temperature", "TX-01", "loop/v1", "C",
              dict(low_milli=0, high_milli=100000), "OIL-01",
              alarm=dict(high_milli=80000, reset_milli=73000)),
        point("contact", "Indication", "RY-02", "asdu/v1", "state",
              dict(station=1, object=11, type=1, exponent=0)),
        point("energy", "Import register", "MT-03", "cosem/v1", "Wh",
              dict(obis=obis, tag=6, exponent=0)),
        point("solar", "Active power", "PV-04", "solar/v1", "W",
              dict(function=3, register=10), "INV-04"),
        point("reserve", "State of charge", "BT-05", "register/v1", "%",
              dict(function=4, register=1, signed=False, exponent=-1, missing=65535)),
        point("coolant", "Return temperature", "CL-06", "facility/v1", "C", dict(id="Return")),
        point("air", "Battery charge", "DR-07", "robot-battery/v1", "%", dict(frame="DR-07")),
        point("ground", "Battery charge", "QD-08", "robot-battery/v1", "%", dict(frame="QD-08")),
    ]
    site["samples"] = [
        sample("oil", 4000 + 160 * temp, i + 1, NOW - (7 - i) * 60000)
        for i, temp in enumerate((55, 59, 58, 66, 71, 76, 82, 86))
    ] + [
        sample("contact", "0101030001000b000000"),
        sample("energy", dict(obis=obis, data="06000186a0")),
        sample("solar", dict(register=10, pdu="030410680000")),
        sample("reserve", dict(register=1, pdu="040202d0")),
        sample("coolant", {"@odata.type": "#Sensor.v1_11_0.Sensor", "Id": "Return",
                            "ReadingType": "Temperature", "ReadingTime": iso(NOW),
                            "Reading": 28.5, "ReadingUnits": "C",
                            "Status": {"State": "Enabled", "Health": "OK"}}),
        sample("air", robot_reading("DR-07", 0.84)),
        sample("ground", robot_reading("QD-08", 0.76)),
    ]
    site["inspection"] = dict(
        checked_at=NOW, ttl_ms=120000, conditions={k: True for k in FLAGS},
        fleet=[dict(robot="DR-07", camera="CAM-07", dock="DOCK", charge="air",
                    cost_milli=19000, reserve_milli=25000, zones=["station", "field"]),
               dict(robot="QD-08", camera="CAM-08", dock="DOCK", charge="ground",
                    cost_milli=15000, reserve_milli=25000, zones=["station", "facility"])])
    site["response"] = dict(point="oil", cooler="CL-06", coolant="coolant",
                            source="Invented constant thermal rates v1", capacity_j_per_k=100000,
                            gain_w=10000, removal_w=50000, auxiliary_w=1800, budget_wh=25,
                            seconds=10, steps=8, ceiling_milli=92000)
    for a in site["assets"]:
        if a.get("commissioned"):
            config = digest(["invented-config", a["id"]])
            a["assurance"] = dict(alias="Lab-"+a["id"], checked_at=NOW-60000, review_due=NOW+3600000,
                                  credential_until=None,
                                  binding=assurance.binding(a, site["points"], site["links"]),
                                  expected_config=config, reported_config=config, exposure="reviewed")
    return site
