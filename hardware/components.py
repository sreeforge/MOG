"""Inventory-only bill of materials, component dependencies and supplier status claims."""
import re

from lfe.catalog import require
from .values import (MAX_ASSETS, choice, code, digest, fields, flag, hash_value, integer, items,
                     label)

FORMAT = "CycloneDX 1.6"
KINDS = {"device": "unclassified", "firmware": "firmware", "device-driver": "device-driver",
         "application": "software-service", "library": "software-library",
         "operating-system": "operating-system", "platform": "software-platform"}
STATES = ("in_triage", "exploitable", "not_affected", "false_positive", "resolved")
SERIAL = r"urn:uuid:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"


def convert(doc, bom, add):
    fields(bom, "bomFormat specVersion serialNumber version", "bom-fields",
           "metadata components dependencies vulnerabilities")
    require(bom["bomFormat"] == "CycloneDX" and bom["specVersion"] == "1.6", "bom-edition")
    require(type(bom["serialNumber"]) is str and re.fullmatch(SERIAL, bom["serialNumber"]),
            "bom-serial")
    doc["bill"] = dict(format=FORMAT, series=digest(bom["serialNumber"]), sha256=digest(bom),
                       version=integer(bom["version"], 1, 2**31-1, "bom-version"))
    parts = {}

    def visit(node, parent=None, depth=1):
        require(depth <= 10, "bom-depth")
        fields(node, "type bom-ref name", "component-fields", "version hashes components properties")
        key = code(node["bom-ref"])
        require(key not in parts, "duplicate-component")
        kind = choice(node["type"], KINDS, "component-type")
        family = KINDS[kind]
        if "properties" in node:
            prop, = items(node["properties"], 1, "component-properties", 1)
            fields(prop, "name value", "component-property")
            require(kind == "device" and prop["name"] == "mog:family", "component-property")
            family = prop["value"]
        version = label(node["version"], 48) if "version" in node else None
        checksum = None
        if "hashes" in node:
            entry, = items(node["hashes"], 1, "component-hash", 1)
            fields(entry, "alg content", "component-hash")
            require(entry["alg"] == "SHA-256", "component-algorithm")
            checksum = hash_value(entry["content"])
        info = dict(type=kind, version=version, sha256=checksum, container=parent,
                    dependencies_declared=False, advisories=[])
        parts[key] = info
        add(doc, key, label(node["name"]), family, profile=FORMAT, component=info)
        if parent is not None:
            doc["links"].append({"from": parent, "to": key, "relation": "contains"})
        for child in items(node.get("components", []), MAX_ASSETS, "bill-children"):
            visit(child, key, depth+1)

    if "metadata" in bom:
        visit(fields(bom["metadata"], "component", "bill-metadata")["component"])
    for component in items(bom.get("components", []), MAX_ASSETS, "component-count"):
        visit(component)
    require(parts, "empty-bill")
    for dependency in items(bom.get("dependencies", []), len(parts), "dependency-count"):
        fields(dependency, "ref dependsOn", "component-dependencies")
        key = code(dependency["ref"])
        require(key in parts and not parts[key]["dependencies_declared"], "dependency-source")
        parts[key]["dependencies_declared"] = True
        for dep in items(dependency["dependsOn"], len(parts), "dependency-targets"):
            require(code(dep) in parts, "dependency-target")
            doc["links"].append({"from": key, "to": dep, "relation": "depends-on"})
            require(len(doc["links"]) <= 240, "link-count")
    for issue in items(bom.get("vulnerabilities", []), 64, "advisory-count"):
        fields(issue, "id affects", "advisory-fields", "analysis")
        state = "unknown"
        if "analysis" in issue:
            state = choice(fields(issue["analysis"], "state", "analysis-fields")["state"],
                           STATES, "analysis-state")
        for target in items(issue["affects"], len(parts), "advisory-targets", 1):
            ref = code(fields(target, "ref", "component-reference")["ref"])
            require(ref in parts, "advisory-reference")
            parts[ref]["advisories"].append(dict(id=code(issue["id"]), state=state))


def validate(site):
    """Apply the same invariants to a reopened file. No advisory claim clears a guard."""
    doc = site.doc
    if "bill" not in doc:
        require(all("component" not in a for a in site.assets.values()) and
                all(rel != "contains" for _, _, rel in site.edges), "bill-required")
        return
    bill = fields(doc["bill"], "format series version sha256", "bill-fields")
    require(bill["format"] == FORMAT and site.lane == "observed-export" and
            not site.points and not site.samples and "source_sha256" in doc
            and "inspection" not in doc, "inventory-only")
    hash_value(bill["sha256"])
    hash_value(bill["series"])
    integer(bill["version"], 1, 2**31-1, "bom-version")
    containers = set()
    for key, asset in site.assets.items():
        require(asset["stage"] == "unverified" and not asset.get("ports") and
                asset["owner"] == site.owner and asset["parent"] is None and
                asset["kind"] != "nuclear-grid-boundary", "component-boundary")
        info = fields(asset.get("component"), "type version sha256 container dependencies_declared advisories",
                      "component-record")
        kind = choice(info["type"], KINDS, "component-type")
        require((kind == "device" and asset["kind"] not in set(KINDS.values())-{"unclassified"})
                or asset["kind"] == KINDS[kind], "component-class")
        if info["version"] is not None:
            label(info["version"], 48)
        if info["sha256"] is not None:
            hash_value(info["sha256"])
        if info["container"] is not None:
            containers.add((code(info["container"]), key, "contains"))
        require(flag(info["dependencies_declared"]) or not site.needs[key], "dependency-source")
        seen = set()
        for claim in items(info["advisories"], 64, "advisory-count"):
            fields(claim, "id state", "advisory")
            choice(claim["state"], STATES+("unknown",), "analysis-state")
            require(code(claim["id"]) not in seen, "duplicate-advisory")
            seen.add(claim["id"])
    require(containers == {e for e in site.edges if e[2] != "depends-on"}, "assembly-links")
    for key in site.assets:
        path = set()
        while key:
            require(key not in path and len(path) < 10, "assembly-chain")
            path.add(key)
            key = site.assets[key]["component"]["container"]


def concerns(info):
    if not info["dependencies_declared"]:
        yield "dependencies-unknown"
    if info["version"] is None:
        yield "version-unknown"
    if info["type"] != "device" and info["sha256"] is None:
        yield "unverified-artifact"
    if any(v["state"] in ("exploitable", "in_triage", "unknown") for v in info["advisories"]):
        yield "advisory-open"
    if info["advisories"]:
        yield "verify-supplier-claim"
