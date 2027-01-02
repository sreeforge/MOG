"""Local file binding. A profile restricts a parser and mapping, never enables a transport."""
from copy import deepcopy

from lfe.catalog import ROOT, decode, encode, require, sha
from .. import catalog, examples
from ..site import CODECS
from ..values import REVISION as HARDWARE, choice, code, digest, fields, flag, hash_value, instant, integer, items, label
from . import RECORD, companies, model
from .examples import NOW

REVISION = "mog.reader-file/v1"
LIMIT = 32_768
CONCEPT = "concept"
READERS = {k: c for k, c in CODECS.items() if k not in ("study/v1", "cim/v1")}
FAMILIES = sorted(k for k, v in catalog.FAMILIES.items()
                  if v["role"] not in ("local", "component") and k != "nuclear-grid-boundary")
CATEGORIES = {
    "Station": ("register", "register-block", "dnp-analog", "serial-asdu", "serial-group",
                "asdu", "frequency", "indication", "ua", "sdo", "loop", "contact"),
    "Energy": ("solar", "cosem", "sep", "charging-16", "charging-201", "usage"),
    "Facility": ("building", "facility", "ups", "historian", "snapshot"),
    "Robotics": ("robot-battery", "robot-temperature", "agv", "flight-pack"),
}


def directory():
    samples = ROOT / "examples/twin-readers.json"
    require(samples.is_file() and samples.resolve() == samples, "reader-examples")
    examples_by_id = decode(samples.read_bytes(), LIMIT)
    groups = {k + "/v1": group for group, keys in CATEGORIES.items() for k in keys}
    require(groups.keys() == READERS.keys() == examples_by_id.keys(), "reader-coverage")
    entries = []
    for name, reader in READERS.items():
        unit = examples_by_id[name]
        template = dict(revision=REVISION, reader=name, protocol=reader.protocol, version=reader.version,
                        lane="simulated", as_of=NOW, uncertainty_ms=1000, ttl_ms=180000,
                        unit=unit["unit"], mapping=unit["mapping"],
                        samples=[dict(seq=1, at=NOW, received=NOW,
                                      quality="good", raw=unit["raw"])])
        entries.append(dict(id=name, category=groups[name], sample=template, **reader.describe()))
    return dict(revision=REVISION, readers=entries, families=FAMILIES, max_file_bytes=LIMIT,
                catalogue=companies.directory(),
                concept=dict(id=CONCEPT, fictional=True, transport=False, driver=False),
                operational_authority=False)


def bind(data, actor):
    """One unverified observation source per isolated site. No credentials or discovery."""
    hash_value(actor)
    fields(data, "option reader id name family reference authorized file", "binding-fields", "listing")
    require(flag(data["authorized"]), "file-authorization-required")
    key = code(data["id"], "asset-id")
    name = label(data["name"])
    reference = code(data["reference"], "evidence-reference")
    family = choice(data["family"], FAMILIES, "reader-family")
    which = choice(data["reader"], READERS, "unknown-reader")
    concept = data["option"] == CONCEPT
    require(concept or data["option"] == which, "reader-mismatch")
    require(not concept or family == "unclassified", "concept-family")
    identity = {}
    selection = data.get("listing")
    if "listing" in data or concept:
        if "listing" not in data:
            selection = dict(revision=companies.REVISION, company=companies.STARK, product="arc-reactor")
        manufacturer, product = companies.resolve(selection, "manufacturer")
        require((selection["company"] == companies.STARK) == concept, "product-scope")
        require(family == product["family"], "product-family")
        identity = dict(manufacturer=manufacturer["name"], product=product["name"])
    text = data["file"]
    require(type(text) is str and len(text) <= LIMIT, "reader-file")
    try:
        raw = text.encode("utf-8")
    except UnicodeError:
        raise ValueError("reader-encoding") from None
    source = fields(decode(raw, LIMIT),
                    "revision reader protocol version lane as_of uncertainty_ms ttl_ms unit mapping samples",
                    "reader-fields")
    codec = READERS[which]
    require(source["revision"] == REVISION and source["reader"] == which and
            source["protocol"] == codec.protocol and source["version"] == codec.version,
            "reader-version")
    lane = choice(source["lane"], ("observed-export", "simulated"), "reader-source")
    when = instant(source["as_of"])
    uncertainty = integer(source["uncertainty_ms"], 0, 86400000, "clock-uncertainty")
    doc = examples.empty(identity.get("product", "Reader review"), "review", lane, when)
    doc.update(reference=reference, source_sha256=sha(raw), owner="review")
    port = dict(examples.port(which, clock="export"), uncertainty_ms=uncertainty)
    via = "Reader" if key != "Reader" else "Monitor"
    target = examples.asset(key, name, family)
    target.update(identity)
    adapter = examples.asset(via, "File observation", "external-monitor", "exchange", key, ports=[port])
    for a in (target, adapter):
        a.update(owner="review", stage="unverified", source=reference, commissioned=False)
    adapter["source"] = "sha256-" + doc["source_sha256"]
    doc["assets"] = [target, adapter]
    doc["points"] = [examples.point("value", "Mapped value", key, which, source["unit"],
                                    source["mapping"], via, ttl=source["ttl_ms"])]
    for sample in items(source["samples"], 96, "reader-count", 1):
        fields(sample, "seq at received quality raw", "reader-sample")
        doc["samples"].append(dict(sample, point="value", op="sample"))
    facility = model.from_hardware(doc)
    if concept:
        facility["facility"] = "Separate inventory"
    study = model.Facility(facility)
    reading = study.hardware.signals["value"]
    result = dict(revision="mog.mapping-receipt/v1", option=data["option"], reader=which, asset=key,
                  evidence=reference, actor=actor, file_sha256=sha(raw), site_sha256=study.site.hash,
                  basis=study.head, lane=lane, state=reading["state"], usable_at_file_time=reading["usable"],
                  fictional=concept, operational_authority=False, source_authenticated=False,
                  connected=False, commands=False)
    if identity:
        result.update(identity, listing=deepcopy(selection), verified_integration=False)
    return dict(receipt=dict(result, sha256=digest(result)), **study.view())


def incorporate(data, actor):
    """Build a new portable study with an untrusted, separate, file-only observer.

    Revalidate the exact file and receipt for this actor. The original readings, ports,
    release gates, identity, clock and survey are immutable. Never infer an association
    by proximity or a matching name. Even an accepted addition is not a device binding.
    """
    fields(data, "record before mapping expected mode confirmed", "addition-fields")
    require(flag(data["confirmed"]), "confirmation-required")
    mode = choice(data["mode"], ("new-asset", "additional-point"), "addition-mode")
    original = data["record"]
    require(type(original) is dict and original.get("revision") == RECORD, "record-required")
    base = model.restore(original)
    require(base.head == hash_value(data["before"]), "stale-record")
    require(not base.steps and base.doc["site"]["revision"] == HARDWARE, "preserve-history")
    # Compound imports have their own immutable contracts and source identities.
    site = base.site
    require(not {"study_sha256", "response", "bill", "disturbance", "series", "inspection"}.intersection(
        site.doc), "separate-inventory-required")
    mapping = bind(data["mapping"], actor)
    receipt = mapping["receipt"]
    require(hash_value(data["expected"]) == receipt["sha256"], "mapping-changed")
    require(not receipt["fictional"] and not companies.isolated(base.doc["facility"], site),
            "separate-inventory-required")
    incoming = mapping["record"]["facility"]["site"]
    require(site.lane == incoming["lane"], "different-lanes")
    require(incoming["now"] <= site.now, "later-source")
    asset, observer = incoming["assets"]
    subject = asset["id"]
    raw = receipt["file_sha256"]
    require(raw != site.doc.get("source_sha256") and
            not any(a["source"] == "sha256-" + raw for a in site.assets.values()), "file-already-mapped")
    previous = site.assets.get(subject)
    if mode == "new-asset":
        require(previous is None, "duplicate-asset")
    else:
        require(previous and previous["kind"] == asset["kind"] and previous["name"] == asset["name"],
                "asset-mismatch")
        if "listing" in receipt:
            require(all(previous.get(k) == asset[k] for k in ("manufacturer", "product")), "identity-mismatch")

    doc = deepcopy(base.doc)
    updated = doc["site"]
    # Namespaces do not depend on input ordering or an incrementing server counter.
    via, point = "Monitor-" + raw[:22], "Point-" + raw[:22]
    require(via not in site.assets and via != subject and point not in site.points, "addition-conflict")
    if previous is None:
        updated["assets"].append(asset)
    observer.update(id=via, name="File " + receipt["evidence"], parent=None)
    updated["links"].append(examples.link(via, subject, "measures"))
    updated["assets"].append(observer)
    value, = incoming["points"]
    updated["points"].append(dict(value, via=via, id=point, name="Reading " + receipt["evidence"]))
    updated["samples"].extend(dict(row, point=point) for row in incoming["samples"])
    # Merge in receipt order. Equal timestamps preserve the original per-source ordering.
    updated["samples"].sort(key=lambda row: row["received"])
    result = model.Facility(doc)
    # Preserve earlier calculations and withhold any protected association we didn't request.
    require(all(result.hardware.signals[k] == s for k, s in base.hardware.signals.items())
            and result.power == base.power, "existing-state-changed")
    reading = result.hardware.signals[point]
    record = dict(revision="mog.inventory-addition/v1", before=base.head, mode=mode, asset=subject,
                  via=via, point=point, reader=receipt["reader"], actor=actor, evidence=receipt["evidence"],
                  mapping=receipt["sha256"], file_sha256=raw, file_at=incoming["now"], site_at=site.now,
                  basis=result.head, site_sha256=result.site.hash, lane=site.lane, state=reading["state"],
                  usable_at_site_time=reading["usable"], source_authenticated=False,
                  connected=False, commands=False, operational_authority=False)
    if "listing" in receipt:
        record.update({k: receipt[k] for k in ("listing", "manufacturer", "product", "verified_integration")})
    return dict(receipt=dict(record, sha256=digest(record)), **result.view())
