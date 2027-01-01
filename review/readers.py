"""Strict offline adapters. Recompute the underlying study before reading any claim."""
from lfe.catalog import HEX, decode, encode, require
from . import core

MAX_PACKAGE = 2 * 1024 * 1024
KINDS = ("transfer", "outage", "loop", "shift")
INPUTS = (*KINDS, "energy")


def _grid(data):
    assets, links = [], []
    for component, items in data.items():
        for entry in items:
            key = entry["id"]
            assets.append((key, component))
            if component == "line":
                links += [(key, "from", entry["from_node"]), (key, "to", entry["to_node"])]
            elif "node" in entry:
                links.append((key, "at", entry["node"]))
    return assets, links


def transfer(value, expected):
    from capacity import study
    report = study.calculate(value["request"])
    require(core.digest(report) == expected and encode(report) == encode(value),
            "transfer-mismatch")
    model = report["snapshot"]
    assets = [(bus, "bus") for bus in model["buses"]]
    links = []
    for category, group in (("generation", model["generation"]), ("load", model["loads"]),
                            ("battery", [model["battery"]])):
        for a in group:
            assets.append((a["id"], category))
            links.append((a["id"], "at", a["bus"]))
    for a in model["links"]:
        assets.append((a["id"], a["kind"]))
        links.extend((a["id"], k, a[k]) for k in ("from", "to"))
    return core.subject("transfer", study.REVISION, model, report, [
        (label, "kW", ["result", label]) for label in
        ("demand_kw", "deliverable_upper_kw", "shortfall_lower_kw")], assets, links)


def outage(value, expected):
    from contingency import journal
    require(type(value) is str, "transcript-required")
    job = journal.restore(value.encode("utf-8"), expected)
    require(job.result is not None, "incomplete")
    assets, links = _grid(job.plan["grid_template"]["data"])
    assets += [(name, "demand") for name in ("compute", "cooling", "auxiliary")]
    for dependent, parents in job.plan["site"]["dependencies"].items():
        links.extend((dependent, "depends-on", key) for key in parents)
    facts = []
    for i, row in enumerate(job.result["rows"]):
        if row["profile"] == "central" and row["offset_kw"] == 0:
            key = "omit-" + str(row["omitted"]) if row["omitted"] else "intact"
            facts.append((key + "-gap", "kW", ["rows", i, "screen", "gap_kw"]))
            if row["ac"]:
                facts.append((key + "-peak", "ppm of rating", ["rows", i, "ac", "peak_ppm"]))
    return core.subject("outage", job.plan["method"]["reference"], job.plan,
                        job.result, facts, assets, links)


def loop(value, expected):
    from contingency import continuity
    report = continuity.replay(value, expected)
    plan = report["scenario"]
    facts = []
    for i, row in enumerate(report["cases"]):
        if row["active_kw"] == 1800:
            key = "omit-" + str(row["omitted"]) if row["omitted"] else "intact"
            facts.append((key + "-disconnected", "W", ["cases", i, "disconnected_w"]))
    return core.subject("loop", plan["method"]["name"], plan, report, facts,
                        *_grid(plan["grid"]["data"]))


def shift(value, expected):
    from agents import context, decision
    require(value.keys() == {"settings", "review", "source"}, "shift-fields")
    options, source = value["settings"], value["source"]
    require(options.keys() == {"profile", "age_s"}, "shift-settings")
    if source.keys() == {"alternate"}:
        require(type(source["alternate"]) is bool, "shift-example")
        frame = context.fixture(**options, **source)
    else:
        require(source.keys() == {"event", "key"}, "shift-source")
        frame = context.from_event(source["key"], encode(source["event"]), **options)
    report = decision.replay(frame, value["review"], expected=expected)
    return core.subject("shift", report["method"], frame.context(), report,
                        [("outcome", "status", ["outcome"]), ("feasible", "pairs", ["feasible"]),
                         ("input", "basis", ["context", "inputs", "source"])],
                        [(s, "site") for s in context.SITES])


def read(kind, value, expected):
    require(type(expected) is str and HEX.fullmatch(expected) and kind in KINDS, "expected-input")
    result = {"transfer": transfer, "outage": outage, "loop": loop, "shift": shift}[kind](
        value, expected)
    return dict(result, artifact_sha256=core.digest(value), original_receipt=expected)


def capture(kind, raw, expected, at, expires, actor):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_PACKAGE, "artifact-size")
    value = raw.decode("utf-8") if kind == "outage" else decode(raw, MAX_PACKAGE)
    if kind == "energy":
        from energy import records
        report = records.verify_report(value, expected)
        require(at is None and expires is None, "embedded-source-window")
        package = records.capture(report, actor, "local")
        require(len(encode(package)) < MAX_PACKAGE, "package-size")
        return package
    binding = read(kind, value, expected)
    origin = core.source("artifact", binding["artifact_sha256"], "simulation", at, expires)
    case = core.open_case(binding, [origin], at, actor, "local")
    package = dict(artifact=value, case=case)
    require(len(encode(package)) < MAX_PACKAGE, "package-size")
    return package


def recover(raw, head):
    package = decode(raw, MAX_PACKAGE)
    require(type(package) is dict and package.keys() == {"case", "artifact"}, "package-fields")
    case = package["case"]
    base = case["base"]
    b = base["binding"]
    if b["kind"] == "energy-evidence":
        from energy import evidence
        return evidence.restore(package, head)
    if b["kind"] in ("energy", "energy-economic", "energy-ac"):
        from energy import records
        return records.restore(package, head)
    binding = read(b["kind"], package["artifact"], b["original_receipt"])
    claim, = base["sources"]
    require(base["scope"] == "local" and claim == core.source(
        "artifact", binding["artifact_sha256"], "simulation", base["captured"], claim["expires"]),
        "invalid-source")
    package["case"] = core.restore(binding, case, head)
    return package
