"""Validate immutable site declarations. Interface identity, semantics and wiring are separate."""
from lfe.catalog import encode, require
from . import assurance, catalog, components, disturbance, exchange, field, messages, profiles, response, series
from .values import (LANES, MAX_POINTS, MAX_SAMPLES, MAX_SITE, REVISION, UNITS, choice, code,
                     digest, fields, flag, hash_value, instant, integer, interchange, items, label, scaled)

CODECS = {**field.CODECS, **exchange.CODECS, **messages.CODECS, **profiles.CODECS}
SITE_FIELDS = "revision id name owner lane reference now assets links points samples"
POINT_FIELDS = "id name asset via port codec map unit ttl_ms"
FLAGS = ("link", "zone_clear", "weather", "local_release", "camera_ready", "dock_ready")
FAULTS = ("none", "link-loss", "sensor-loss", "dock-busy", "image-failure", "unknown-outcome")


def directory():
    return dict(revision=REVISION, families=catalog.FAMILIES, stages=catalog.STAGES,
                codecs={k: v.describe() for k, v in CODECS.items()}, links=catalog.LINKS,
                relations=catalog.RELATIONS, zones=catalog.ZONES, units=UNITS, lanes=LANES,
                security=catalog.SECURITY, clocks=catalog.CLOCKS, patches=catalog.PATCH,
                faults=FAULTS, response_faults=response.FAULTS,
                inventory_only="Every unbound port and unlisted protocol or edition",
                operational_authority=False)


def _point(p, assets, edges, ports, lane):
    fields(p, POINT_FIELDS, "point-fields", "alarm")
    code(p["id"])
    label(p["name"])
    asset, via, port = code(p["asset"]), code(p["via"]), code(p["port"])
    require(asset in assets and (via, port) in ports, "point-endpoint")
    require(assets[asset]["kind"] != "nuclear-grid-boundary", "inventory-only")
    require(asset == via or assets[via]["parent"] == asset or
            (via, asset, "measures") in edges, "missing-measurement-link")
    binding = ports[via, port]
    codec = CODECS[choice(p["codec"], CODECS, "unsupported-codec")]
    require((binding["protocol"], binding["version"]) == (codec.protocol, codec.version),
            "unsupported-protocol-version")
    if p["codec"] in ("study/v1", "cim/v1"):
        require(lane == "modeled", "study-lane")
    unit = choice(p["unit"], UNITS, "engineering-unit")
    integer(p["ttl_ms"], 1, 604_800_000, "point-ttl")
    codec.check(p["map"], unit)
    if "alarm" in p:
        alarm = fields(p["alarm"], "high_milli reset_milli", "alarm-settings")
        require(scaled(alarm["reset_milli"], unit) < scaled(alarm["high_milli"], unit),
                "alarm-hysteresis")


def _inspection(policy, points, assets):
    fields(policy, "conditions checked_at ttl_ms fleet", "inspection")
    fields(policy["conditions"], " ".join(FLAGS), "inspection-conditions")
    for value in policy["conditions"].values():
        flag(value)
    instant(policy["checked_at"])
    integer(policy["ttl_ms"], 1, 3_600_000, "conditions-ttl")
    used = set()
    for member in items(policy["fleet"], 12, "fleet-size", 1):
        fields(member, "robot charge camera dock cost_milli reserve_milli zones", "fleet-member")
        robot, camera, dock, charge = (code(member[k]) for k in ("robot", "camera", "dock", "charge"))
        require(robot in assets and assets[robot]["kind"] in ("drone", "quadruped")
                and robot not in used, "inspection-robot")
        used.add(robot)
        require(camera in assets and assets[camera]["parent"] == robot
                and assets[camera]["kind"] == "thermal-camera", "inspection-payload")
        require(dock in assets and assets[dock]["kind"] == "dock", "inspection-dock")
        require(charge in points and points[charge]["asset"] == robot and
                points[charge]["unit"] == "%" and points[charge]["codec"] == "robot-battery/v1",
                "inspection-battery")
        integer(member["cost_milli"], 1, 100_000, "inspection-cost")
        integer(member["reserve_milli"], 0, 100_000, "inspection-reserve")
        for zone in items(member["zones"], len(catalog.ZONES), "zone-count", 1):
            choice(zone, catalog.ZONES, "inspection-zone")


class Site:
    """Compiled view of a single bounded document. No external discovery or dynamic plugins."""

    def __init__(self, doc):
        fields(doc, SITE_FIELDS, "site-fields", "inspection study_sha256 source_sha256 response bill disturbance series")
        require(doc["revision"] == REVISION, "site-revision")
        self.doc = doc
        self.owner = code(doc["owner"])
        self.lane = choice(doc["lane"], LANES, "site-lane")
        code(doc["id"])
        label(doc["name"])
        label(doc["reference"], 120)
        self.now = instant(doc["now"])
        self.assets = catalog.hierarchy(doc["assets"])
        self.edges = catalog.topology(doc["links"], self.assets)
        self.needs, self.dependents = catalog.dependencies(self.assets, self.edges)
        self.ports = {(a["id"], p["id"]): p for a in doc["assets"] for p in a.get("ports", [])}
        self.points = {}
        self.bindings = {}
        for p in items(doc["points"], MAX_POINTS, "point-count"):
            _point(p, self.assets, self.edges, self.ports, self.lane)
            require(p["id"] not in self.points, "duplicate-point")
            self.points[p["id"]] = p
            self.bindings[p["id"]] = self.ports[p["via"], p["port"]]
        self.samples = items(doc["samples"], MAX_SAMPLES, "sample-count")
        if "inspection" in doc:
            _inspection(doc["inspection"], self.points, self.assets)
        if "response" in doc:
            response.validate(doc["response"], self)
        if "source_sha256" in doc:
            hash_value(doc["source_sha256"])
        if "study_sha256" in doc:
            require(self.lane == "modeled", "study-lane")
            hash_value(doc["study_sha256"])
        require(len(encode(doc)) <= MAX_SITE, "site-size")
        series.validate(self)
        components.validate(self)
        self.disturbance = disturbance.validate(self)
        self.hash = digest(interchange(doc))
        self.posture = {key: assurance.posture(self, key) for key in self.assets}

    def prerequisites(self, key):
        yield key
        yield from self.needs[key]
