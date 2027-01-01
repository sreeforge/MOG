"""Declared identity, configuration review and drift. Receipts are not device authentication."""
from lfe.catalog import require
from . import components, disturbance
from .values import choice, code, digest, fields, hash_value, instant

KEYS = "alias checked_at review_due credential_until binding expected_config reported_config exposure"


def validate(entry):
    fields(entry, KEYS, "assurance-fields", "software manifest")
    code(entry["alias"])
    require(instant(entry["checked_at"]) < instant(entry["review_due"]), "review-window")
    if entry["credential_until"] is not None:
        instant(entry["credential_until"])
    choice(entry["exposure"], ("unknown", "reviewed", "open", "mitigated"), "exposure-review")
    for k in ("binding", "expected_config", "reported_config", "software", "manifest"):
        if k in entry:
            hash_value(entry[k])


def binding(asset, points, links):
    """Pin the inventory identity and all declared signal semantics, including alarm thresholds."""
    keys = ("id", "kind", "parent", "zone", "owner", "profile", "manufacturer",
            "product", "config_version", "firmware", "ports")
    meta = {k: asset[k] for k in keys if k in asset}
    assigned = {p["id"]: p for p in points if asset["id"] in (p["asset"], p["via"])}
    needs = sorted(e["to"] for e in links if e["from"] == asset["id"] and e["relation"] == "depends-on")
    return digest([meta, assigned, needs])


def posture(site, name):
    asset = site.assets[name]
    token = binding(asset, site.points.values(), site.doc["links"])
    holds = []
    if "component" in asset:
        holds.extend(components.concerns(asset["component"]))
    entry = asset.get("assurance")
    if not entry:
        holds.append("identity-unreviewed")
    else:
        if entry["binding"] != token:
            holds.append("mapping-changed")
        if entry["expected_config"] != entry["reported_config"]:
            holds.append("configuration-drift")
        if not entry["checked_at"] <= site.now < entry["review_due"]:
            holds.append("review-required")
        if entry["exposure"] in ("unknown", "open"):
            holds.append("exposure-" + entry["exposure"])
        if entry["credential_until"] is not None and entry["credential_until"] <= site.now:
            holds.append("expired-identity")
        if any(p["security"] in ("mutual", "authenticated", "signed-export")
               for p in asset.get("ports", [])) and entry["credential_until"] is None:
            holds.append("credential-unreviewed")
    if any(p["security"] in ("none", "unknown") for p in asset.get("ports", [])):
        holds.append("untrusted-interface")
    if asset.get("enabled") is False:
        holds.append("disabled")
    return dict(binding=token, holds=holds)


def compare(baseline, candidate):
    """File comparison only. Never silently match assets across sites or channels."""
    left, right = baseline.site, candidate.site
    require((left.doc["id"], left.owner, left.lane) == (right.doc["id"], right.owner, right.lane),
            "different-twin-scope")
    old_bill, new_bill = left.doc.get("bill"), right.doc.get("bill")
    versions = None
    if old_bill or new_bill:
        require(old_bill and new_bill and old_bill["series"] == new_bill["series"], "bill-series")
        require(new_bill["version"] > old_bill["version"] or
                (old_bill == new_bill and left.assets == right.assets and left.edges == right.edges),
                "bill-revision")
        versions = [old_bill["version"], new_bill["version"]]
    previous = {v["id"]: v for v in baseline.inventory()}
    current = {v["id"]: v for v in candidate.inventory()}
    changes = []
    for name in sorted(set(previous) | set(current)):
        old, new = baseline.assets.get(name), candidate.assets.get(name)
        changed = []
        if old is None or new is None:
            changed.append("added" if new else "removed")
        else:
            changed.extend(k for k in sorted(old.keys() | new.keys())
                           if digest(old.get(k)) != digest(new.get(k)))
            if previous[name]["binding"] != current[name]["binding"]:
                changed.append("binding")
            if previous[name]["holds"] != current[name]["holds"]:
                changed.append("holds")
            if baseline.plans.get(name) != candidate.plans.get(name):
                changed.append("patch-plan")
        if changed:
            impacted = set(left.dependents.get(name, ())) | set(right.dependents.get(name, ()))
            changes.append(dict(id=name, changed=changed, before=digest(old) if old else None,
                                after=digest(new) if new else None,
                                holds=current[name]["holds"] if new else [],
                                dependent_assets=sorted(impacted)))
    added, removed = sorted(right.edges-left.edges), sorted(left.edges-right.edges)
    conditions = digest(left.doc.get("inspection")) != digest(right.doc.get("inspection"))
    summary = dict(revision="mog.hardware-diff/v1", baseline=baseline.head, candidate=candidate.head,
                   bill_versions=versions,
                   previous_at=left.now, current_at=right.now, changes=changes,
                   added_links=[list(e) for e in added], removed_links=[list(e) for e in removed],
                   inspection_changed=conditions,
                   response_changed=digest(left.doc.get("response")) != digest(right.doc.get("response")),
                   chronological=right.now >= left.now,
                   operational_authority=False)
    if left.disturbance or right.disturbance:
        require(left.disturbance and right.disturbance and
                left.disturbance["station"] == right.disturbance["station"], "capture-station")
        summary["trigger_comparison"] = disturbance.alignment(left.disturbance, right.disturbance)
    return dict(summary=summary, receipt=digest(summary))

# Suggested evidence review order, never incident severity or a maintenance schedule.
GUIDANCE = {
    "unresolved-mission": "Preserve the record. Ask the responsible person to reconcile the held resources.",
    "active-alarm": "Check the instrument, last usable value and alarm history with the site owner.",
    "unavailable-signal": "Review quality, clock and receipt history. Obtain a new verified baseline if needed.",
    "configuration-review": "Compare the declared revision, mapping and inventory against the approved baseline.",
    "supplier-review": "Check supplier evidence, applicability and affected dependents before planning a change.",
    "identity-review": "Reconcile the asset identity and review dates with the authorized owner.",
    "interface-review": "Verify isolation and access at the source. Keep unsupported interfaces offline.",
    "unmapped-port": "Request the exact profile and sanitized point map. A name match cannot establish support.",
    "support-review": "Check maintenance responsibility, support horizon, backup and recovery evidence.",
}


def review(site, head, inventory):
    """A reproducible handoff of references only. Findings carry no approval or action."""
    by_rule = {rule: [] for rule in GUIDANCE}
    ports = bound = 0
    for asset in sorted(inventory, key=lambda a: a["id"]):
        def add(rule, refs):
            if refs:
                by_rule[rule].append(dict(asset=asset["id"], refs=sorted(refs)))

        holds = set(asset["holds"])
        add("unresolved-mission", holds & {"unresolved-mission"})
        add("active-alarm", asset["alarm_points"])
        add("unavailable-signal", asset["unavailable"])
        add("configuration-review", holds & {"configuration-drift", "baseline-changed", "mapping-changed"})
        add("supplier-review", asset["advisory_sources"] or holds & {"exposure-open", "exposure-unknown"})
        if asset["role"] != "passive" or "assurance" in site.assets[asset["id"]]:
            add("identity-review", holds & {"identity-unreviewed", "review-required", "expired-identity",
                                            "credential-unreviewed"})
        if "untrusted-interface" in holds:
            add("interface-review", [p["id"] for p in site.assets[asset["id"]].get("ports", [])
                                     if p["security"] in ("unknown", "none")])
        unmapped = [p["id"] for p in asset["ports"] if not p["bound"]]
        add("unmapped-port", unmapped)
        ports += len(asset["ports"])
        bound += len(asset["ports"]) - len(unmapped)
        add("support-review", [k for k in holds if k.startswith(("patch-", "support-"))])
    groups = [dict(rule=k, guidance=GUIDANCE[k], findings=rows) for k, rows in by_rule.items() if rows]
    summary = dict(revision="mog.hardware-review/v1", site=site.doc["id"], owner=site.owner, lane=site.lane,
                   at=site.now, basis=head, assets=len(inventory), ports=ports, bound_ports=bound,
                   review_assets=len({v["asset"] for rows in by_rule.values() for v in rows}),
                   groups=groups, operational_authority=False, authenticated_source=False)
    return dict(summary=summary, receipt=digest(summary))
