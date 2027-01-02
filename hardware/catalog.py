"""Modeling vocabulary. A family never grants access, a driver, or a write capability."""
from lfe.catalog import require
from . import assurance
from .values import MAX_ASSETS, choice, code, fields, instant, integer, items, label

# Domain, physical role, families. A passive primary can be observed by a separate instrument.
# A local authority can provide evidence but is never a target for an automated change.
GROUPS = (
    ("supply", "passive", "utility-boundary nuclear-grid-boundary intake penstock dam reservoir "
     "steam-generator heat-recovery boiler condenser fuel-supply heat-exchanger cooling-tower"),
    ("supply", "machine", "wind-turbine hydro-turbine gas-turbine steam-turbine engine generator "
     "wind-rotor gearbox alternator pump motor synchronous-condenser flywheel"),
    ("supply", "local", "governor excitation flame-safeguard pitch-controller plant-controller "
     "generator-controller plant-protection"),
    ("network", "passive", "base-voltage terminal connectivity-node grid-supply line pole tower conductor insulator arrester cable joint "
     "bus busway transformer distribution-transformer autotransformer instrument-transformer "
     "current-transformer voltage-transformer bushing radiator capacitor-bank shunt-reactor "
     "harmonic-filter grounding-grid fuse isolator bay switchgear switch breaker recloser "
     "sectionalizer ring-main-unit feeder service-drop voltage-regulator tap-changer"),
    ("network", "electronics", "solid-state-transformer hybrid-transformer inverter rectifier "
     "power-converter variable-speed-drive converter-valve power-module gate-driver "
     "hvdc-terminal statcom static-var-compensator series-compensator"),
    ("station", "local", "protection-relay protection-ied safety-interlock breaker-failure "
     "automation-ied bay-controller regulator-controller capacitor-controller "
     "recloser-controller plc safety-plc remote-io actuator trip-coil valve valve-drive rtu"),
    ("station", "instrument", "sensor transducer temperature-sensor current-sensor oil-monitor "
     "gas-monitor contact pressure-sensor level-sensor flow-meter leak-sensor vibration-sensor "
     "weather-station irradiance-sensor line-monitor lidar merging-unit power-meter "
     "power-quality-meter fault-recorder pmu phasor-concentrator"),
    ("control", "system", "scada historian hmi alarm-server ems dms adms derms dcs "
     "logical-device logical-node logical-access-point tag-folder scada-tag substation voltage-level "
     "substation-server asset-register historian-bridge engineering-station head-end mdms "
     "meter-concentrator scheduling-service evidence-store"),
    ("edge", "communications", "gateway serial-bridge network-switch firewall router radio "
     "cellular-modem optical-terminal wireless-mesh-node time-server clock ptp-clock gnss-receiver"),
    ("edge", "passive", "fiber copper-link antenna patch-panel enclosure pcb connector terminal-block "
     "heat-sink battery-cell pv-cell semiconductor"),
    ("edge", "electronics", "embedded-board microcontroller processor fpga memory secure-element "
     "adc dac transceiver power-supply charger dc-converter"),
    ("customer", "passive", "premises load flexible-load computing-load solar-module solar-string "
     "solar-array battery-module battery-rack thermal-store"),
    ("customer", "instrument", "smart-meter revenue-meter pulse-meter prepayment-meter submeter "
     "gas-meter water-meter heat-meter"),
    ("customer", "electronics", "solar-inverter microinverter optimizer mppt charger-port evse "
     "electric-vehicle battery home-battery industrial-battery storage-converter heat-pump "
     "thermostat building-controller energy-gateway"),
    ("customer", "local", "battery-management microgrid-controller transfer-switch islanding-relay"),
    ("facility", "passive", "rack cold-plate manifold containment water-loop air-duct"),
    ("facility", "machine", "cooling-loop fan compressor chiller coolant-distribution-unit "
     "computer-room-ac computer-room-air-handler dry-cooler"),
    ("facility", "electronics", "ups pdu rack-pdu static-transfer-switch server compute-board "
     "accelerator service-processor environmental-monitor cooling-controller"),
    ("facility", "passive", "data-hall drone-pad heliport runway hangar apron warehouse "
     "service-bay spare-part work-site loading-bay fuel-tank air-filter"),
    ("facility", "machine", "generator-set conveyor automated-storage crane"),
    ("facility", "electronics", "landing-light"),
    ("facility", "local", "emergency-stop"),
    ("robotics", "mobile", "drone quadruped ground-robot crawler underwater-robot "
     "uncrewed-ground-vehicle autonomous-mobile-robot automated-guided-vehicle "
     "robotic-service-truck helicopter fixed-wing-aircraft"),
    ("robotics", "machine", "service-manipulator gripper"),
    ("robotics", "local", "flight-controller motion-controller collision-avoidance"),
    ("robotics", "instrument", "camera thermal-camera range-sensor imu navigation-sensor "
     "acoustic-sensor gas-camera"),
    ("robotics", "electronics", "dock payload-controller companion-computer inspection-payload"),
    ("software", "component", "firmware device-driver software-library software-platform "
     "operating-system software-service"),
    ("extension", "passive", "unclassified"),
    ("extension", "instrument", "external-monitor"),
)
FAMILIES = {kind: dict(domain=domain, role=role) for domain, role, kinds in GROUPS
            for kind in kinds.split()}

LINKS = ("analog", "contact", "pulse", "serial", "rs485", "bus", "copper", "fiber", "ethernet",
         "radio", "cellular", "mesh", "powerline", "wireless", "internal", "file", "unknown")
RELATIONS = ("connects", "feeds", "measures", "protects", "cools", "communicates", "synchronizes",
             "serves", "charges", "inspects", "depends-on", "contains")
STAGES = {
    "unverified": ("planned", "installed"),
    "planned": ("installed", "retired"),
    "installed": ("in-service", "maintenance", "quarantined", "retired"),
    "in-service": ("maintenance", "quarantined", "retired"),
    "maintenance": ("installed", "quarantined", "retired"),
    "quarantined": ("maintenance", "retired"),
    "retired": ("disposed",),
    "disposed": (),
}
ZONES = ("control-center", "station", "plant", "protected", "edge", "field", "customer",
         "facility", "fleet", "exchange", "unknown")
SECURITY = ("none", "unknown", "isolated", "authenticated", "mutual", "signed-export")
CLOCKS = ("unknown", "unsynced", "export", "gateway", "ntp", "ptp", "irig-b", "gnss", "model")
PATCH = ("unknown", "current", "review", "deferred", "unsupported")
# Inventory records can carry other profile/version pairs, always inventory-only until matched.
ASSET_KEYS = "id name kind owner zone parent stage source"
ASSET_OPTIONAL = ("manufacturer product config_version firmware patch support_end profile ports "
                  "commissioned interlock enabled "
                  "assurance component")


def validate_asset(a):
    fields(a, ASSET_KEYS, "asset-fields", ASSET_OPTIONAL)
    code(a["id"])
    label(a["name"])
    family = FAMILIES[choice(a["kind"], FAMILIES, "unknown-family")]
    code(a["owner"], "owner")
    choice(a["zone"], ZONES, "zone")
    if a["parent"] is not None:
        code(a["parent"], "parent")
    choice(a["stage"], STAGES, "lifecycle")
    label(a["source"], 96)
    for key in ("manufacturer", "product", "config_version", "firmware", "profile"):
        if key in a:
            label(a[key])
    if "patch" in a:
        choice(a["patch"], PATCH, "patch-state")
    if "support_end" in a:
        instant(a["support_end"])
    for key in ("commissioned", "interlock", "enabled"):
        if key in a:
            require(type(a[key]) is bool, "asset-guard")
    if "assurance" in a:
        assurance.validate(a["assurance"])
    ports = items(a.get("ports", []), 6, "asset-ports")
    require(not ports or family["role"] not in ("passive", "component"), "passive-endpoint")
    seen = set()
    for p in ports:
        fields(p, "id link protocol version security clock", "port-fields",
               "transport model vendor_profile uncertainty_ms")
        key = code(p["id"])
        require(key not in seen, "duplicate-port")
        seen.add(key)
        choice(p["link"], LINKS, "physical-link")
        choice(p["security"], SECURITY, "security-declaration")
        choice(p["clock"], CLOCKS, "clock-source")
        for attr in ("protocol", "version", "transport", "model", "vendor_profile"):
            if attr in p:
                label(p[attr], 48)
        if "uncertainty_ms" in p:
            integer(p["uncertainty_ms"], 0, 86_400_000, "clock-uncertainty")


def hierarchy(assets):
    """Part relationships form a forest. Physical supply and communications may be meshed."""
    index, aliases = {}, set()
    for asset in items(assets, MAX_ASSETS, "asset-count", 1):
        validate_asset(asset)
        require(asset["id"] not in index, "duplicate-asset")
        if "assurance" in asset:
            alias = asset["assurance"]["alias"]
            require(alias not in aliases, "duplicate-identity")
            aliases.add(alias)
        index[asset["id"]] = asset
    for asset in assets:
        parent = asset["parent"]
        path = {asset["id"]}
        while parent is not None:
            require(parent in index and parent not in path and len(path) < 12, "invalid-ancestry")
            path.add(parent)
            parent = index[parent]["parent"]
    # Keep the nuclear boundary an inventory leaf at the public grid interface.
    for asset in assets:
        if asset["parent"]:
            require(index[asset["parent"]]["kind"] != "nuclear-grid-boundary", "inventory-only")
    return index


def topology(edges, assets):
    seen = set()
    for e in items(edges, 240, "link-count"):
        fields(e, "from to relation", "relationship")
        start, end = code(e["from"]), code(e["to"])
        rel = choice(e["relation"], RELATIONS, "link-type")
        require(start in assets and end in assets and start != end, "link-endpoint")
        if "nuclear-grid-boundary" in (assets[start]["kind"], assets[end]["kind"]):
            require(rel == "feeds", "inventory-only")
        require((start, end, rel) not in seen, "duplicate-link")
        seen.add((start, end, rel))
    return seen


def dependencies(assets, edges):
    """Only explicit prerequisites and ownership of components imply a hard dependency."""
    waiting = {name: {item["parent"]} if item["parent"] else set()
               for name, item in assets.items()}
    for start, end, relation in edges:
        if relation == "depends-on":
            waiting[start].add(end)
    resolved = {}
    while waiting:
        ready = [name for name, refs in waiting.items() if refs <= resolved.keys()]
        require(ready, "dependency-cycle")
        for name in ready:
            refs = waiting.pop(name)
            resolved[name] = tuple(sorted(refs.union(*(resolved[ref] for ref in refs))))
    dependents = {key: tuple(sorted(k for k, refs in resolved.items() if key in refs))
                  for key in assets}
    return resolved, dependents
