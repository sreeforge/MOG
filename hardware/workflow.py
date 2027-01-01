"""Append-only rehearsal records. A digest detects change, it does not authorize an action."""
from copy import deepcopy

from lfe.catalog import encode, require
from . import assurance, catalog, response, telemetry
from .fleet import Fleet, asset_gates
from .site import CODECS, FAULTS, Site
from .values import (MAX_ACTIONS, MAX_INPUT, RECORD, choice, code, digest, fields, flag, hash_value,
                     integer, interchange, items, label, scaled)

ENGINE = "mog.hardware-replay/v1"
LIMIT = MAX_INPUT - 1500
OFFLINE_ACTOR = digest(["offline", "unverified"])
ACTIONS = {
    "acknowledge": "point",
    "inspect": "point proposal robot fault confirmed",
    "review": "job photo decision drop_milli confirmed",
    "response": "job photo fault confirmed",
    "lifecycle": "asset stage evidence confirmed",
    "patch-plan": "asset firmware package evidence confirmed",
    "control": "asset", "configure": "asset",
}


def intent(value):
    require(type(value) is dict, "operation")
    kind = choice(value.get("kind"), ACTIONS, "operation")
    fields(value, "kind " + ACTIONS[kind], "operation-fields")
    for key in ("asset", "job", "point", "robot"):
        if key in value:
            code(value[key])
    if "confirmed" in value:
        flag(value["confirmed"])
    for key in ("proposal", "photo", "evidence", "package"):
        if key in value:
            hash_value(value[key])
    if kind == "inspect":
        choice(value["fault"], FAULTS, "fault-scenario")
    if kind == "response":
        choice(value["fault"], response.FAULTS, "response-fault")
    if kind == "review":
        choice(value["decision"], ("refer", "model-cooling"), "review-decision")
        integer(value["drop_milli"], 0, 100000, "temperature-change")
        require((value["decision"] == "refer") == (value["drop_milli"] == 0), "review-assumption")
    if kind == "lifecycle":
        choice(value["stage"], catalog.STAGES, "lifecycle")
    if kind == "patch-plan":
        label(value["firmware"], 48)
    return kind


class Trial:
    def __init__(self, document):
        self.site = site = Site(deepcopy(document))
        self.timeline = []
        self.signals, self.receipts, source = telemetry.replay(site, timeline=self.timeline)
        self.head = digest([ENGINE, site.hash, source])
        self.assets = {k: dict(a) for k, a in site.assets.items()}
        self.ack, self.changed = set(), set()
        self.fleet = Fleet(site, self.signals, self.assets, self.changed)
        self.jobs, self.steps, self.audit, self.plans = {}, [], [], {}
        self.by_key = {}

    def proposal(self, key):
        pending = any(j["point"] == key and j["state"] in ("review", "held")
                      for j in self.jobs.values())
        return self.fleet.proposal(self.site.points[key], self.head, pending)

    def _inventory(self, action):
        name = action["asset"]
        if name not in self.assets:
            return "unknown-asset"
        a = self.assets[name]
        if a["owner"] != self.site.owner:
            return "outside-owner"
        if (a["kind"] == "nuclear-grid-boundary" or a["zone"] in ("protected", "unknown") or
                catalog.FAMILIES[a["kind"]]["role"] == "local"):
            return "local-authority"
        if name in self.fleet.holds or self.fleet.holds.intersection(self.site.dependents[name]):
            return "unresolved-mission"
        if action["kind"] == "patch-plan":
            if a["stage"] != "maintenance":
                return "maintenance-required"
            if catalog.FAMILIES[a["kind"]]["role"] == "passive":
                return "no-firmware"
            if a.get("firmware") == action["firmware"]:
                return "unchanged-firmware"
            self.plans[name] = dict(current=a.get("firmware"), proposed=action["firmware"],
                                    package=action["package"], evidence=action["evidence"],
                                    installed=False)
        else:
            following = action["stage"]
            if following not in catalog.STAGES[a["stage"]]:
                return "invalid-transition"
            if following in ("in-service", "installed") and any(
                    self.assets[x]["stage"] in ("retired", "disposed", "quarantined")
                    for x in self.site.needs[name]):
                return "parent-unavailable"
            if following in ("retired", "disposed") and any(
                    self.assets[x]["stage"] not in ("retired", "disposed")
                    for x in self.site.dependents[name]):
                return "dependent-components"
            if following == "in-service" and (a.get("commissioned") is not True or
                    a.get("interlock") is not True or a.get("patch") != "current"
                    or a.get("support_end", 0) <= self.site.now or name in self.plans
                    or any(asset_gates(self.site, self.assets, x, self.changed) for x in self.site.needs[name])
                    or self.site.posture[name]["holds"]):
                return "recommissioning-required"
            a["stage"] = following
        self.changed.add(name)
        return "recorded"

    def _response(self, action, job):
        site = self.site
        policy = site.doc.get("response")
        if not policy or policy["point"] != job["point"]:
            return "no-response-model"
        horizon = site.now + policy["steps"] * policy["seconds"] * 1000
        profile = site.doc["inspection"]
        if horizon >= profile["checked_at"] + profile["ttl_ms"]:
            return "expired-conditions"
        for key in (policy["point"], policy["coolant"]):
            point = site.points[key]
            latest = self.signals[key]["latest"]
            if not self.signals[key]["usable"] or (
                    horizon + site.bindings[key].get("uncertainty_ms", 0) >=
                    latest["at"] + point["ttl_ms"]):
                return "state-window"
            for name in (point["asset"], point["via"]):
                holds = asset_gates(site, self.assets, name, self.changed)
                if holds:
                    return holds[0]
                for ancestor in site.prerequisites(name):
                    asset = self.assets[ancestor]
                    proof = asset["assurance"]
                    if (horizon >= proof["review_due"] or horizon >= asset["support_end"]
                            or horizon >= (proof["credential_until"] or horizon+1)):
                        return "review-window"
        start = self.signals[job["point"]]["latest"]["milli"]
        floor = self.signals[policy["coolant"]]["latest"]["milli"]
        alarm = site.points[job["point"]]["alarm"]
        job["remediation"] = response.run(policy, alarm, start, floor, action["fault"])
        job["state"] = "reviewed"
        return "recorded"

    def _review(self, action):
        job = self.jobs.get(action["job"])
        if not job or job["state"] != "review":
            return "not-reviewable"
        if job["photo"]["sha256"] != action["photo"]:
            return "photo-mismatch"
        if action["kind"] == "response":
            return self._response(action, job)
        if action["decision"] == "refer":
            job["state"] = "referred"
            return "recorded"
        # This counterfactual never updates a sample, clears an alarm or orders a repair.
        point = job["point"]
        observed = self.signals[point]["latest"]["milli"]
        after = observed - action["drop_milli"]
        if after < -273150:
            return "invalid-assumption"
        reset = self.site.points[point]["alarm"]["reset_milli"]
        job["remediation"] = dict(before_milli=observed, drop_milli=action["drop_milli"],
                                  projected_milli=scaled(after, "C"), unit="C", reset_milli=reset,
                                  reaches_reset=after <= reset, physical_change=False,
                                  next="independent-verification" if after <= reset else "escalate")
        job["state"] = "reviewed"
        return "recorded"

    def decide(self, action, key, role):
        kind = intent(action)
        if kind in ("control", "configure"):
            return "no-device-channel"
        if role != "analyst":
            return "operator-required"
        if self.site.lane != "simulated":
            return "read-only-lane"
        if not action.get("confirmed", True):
            return "confirmation-required"
        if "asset" in action:
            return self._inventory(action)
        if kind in ("review", "response"):
            return self._review(action)
        target = action["point"]
        if target not in self.signals or self.signals[target]["alarm_seq"] is None:
            return "no-active-alarm"
        if self.assets[self.site.points[target]["asset"]]["owner"] != self.site.owner:
            return "outside-owner"
        if kind == "acknowledge":
            if target in self.ack:
                return "already-acknowledged"
            self.ack.add(target)
            return "recorded"
        proposal = self.proposal(target)
        if action["proposal"] != proposal["sha256"]:
            return "stale-proposal"
        if proposal["reason"] == "review-open":
            return "review-open"
        option = next((r for r in proposal["options"] if r["robot"] == action["robot"]), None)
        if not option:
            return "unknown-robot"
        if option["reasons"]:
            return option["reasons"][0]
        job = self.fleet.run(option, target, key, action["fault"])
        self.jobs[key] = job
        return "held" if job["state"] == "held" else "recorded"

    def append(self, before, key, action, actor=OFFLINE_ACTOR, role="analyst"):
        code(key, "operation-key")
        hash_value(actor)
        hash_value(before)
        choice(role, ("analyst", "reader", "advisor"), "role")
        step = dict(key=key, before=before, action=deepcopy(action), actor=actor, role=role)
        if key in self.by_key:
            require(encode(self.by_key[key]) == encode(step), "operation-key-conflict")
            return
        require(self.head == before, "stale-record")
        require(len(self.steps) < MAX_ACTIONS, "record-full")
        require(len(encode(step)) <= 1100 and len(encode(self.record())) + len(encode(step)) + 1
                <= LIMIT, "record-size")
        outcome = self.decide(action, key, role)
        self.head = digest([ENGINE, step, outcome, self.jobs.get(action.get("job", key))])
        self.steps.append(step)
        self.by_key[key] = step
        self.audit.append(dict(key=key, kind=action["kind"], actor=actor, role=role, before=before,
                               outcome=outcome, accepted=outcome in ("recorded", "held"), head=self.head))

    def record(self):
        return interchange(dict(revision=RECORD, site=self.site.doc, steps=self.steps, head=self.head))

    def inventory(self):
        for name, asset in self.assets.items():
            family = catalog.FAMILIES[asset["kind"]]
            posture = self.site.posture[name]
            gates = list(posture["holds"])
            if asset["stage"] != "in-service":
                gates.append(asset["stage"])
            if asset.get("patch", "unknown") != "current" and family["role"] != "passive":
                gates.append("patch-" + asset.get("patch", "unknown"))
            if "support_end" not in asset and family["role"] != "passive":
                gates.append("support-unknown")
            if asset.get("support_end", self.site.now + 1) <= self.site.now:
                gates.append("support-ended")
            if name in self.changed:
                gates.append("baseline-changed")
            if name in self.fleet.holds:
                gates.append("unresolved-mission")
            ports = []
            for port in asset.get("ports", []):
                matches = [p for p in self.site.points.values()
                           if p["via"] == name and p["port"] == port["id"]]
                # A protocol name alone cannot identify a grouped layout. Keep older reports stable.
                bound = {p["codec"] for p in matches}
                candidates = sorted(k for k, c in CODECS.items()
                                    if (c.protocol, c.version) == (port["protocol"], port["version"])
                                    and (not c.explicit_layout or k in bound))
                ports.append(dict(id=port["id"], candidates=candidates, bound=[p["id"] for p in matches],
                                  fragments=[CODECS[p["codec"]].fragment for p in matches],
                                  support="file-only" if matches else "inventory-only"))
            points = [k for k, p in self.site.points.items() if name in (p["asset"], p["via"])]
            problems = [k for k in points if not self.signals[k]["usable"]]
            alarms = [k for k in points if self.signals[k]["alarm_seq"] is not None]
            advisory_sources = [k for k in self.site.prerequisites(name)
                                if "advisory-open" in self.site.posture[k]["holds"]]
            if advisory_sources and advisory_sources != [name]:
                gates.append("dependency-review")
            health = ("attention" if alarms or advisory_sources else "unknown" if problems else
                      "current" if points else "unmonitored")
            yield dict(id=name, stage=asset["stage"], **family, ports=ports, binding=posture["binding"],
                       holds=sorted(set(gates)),
                       requires=list(self.site.needs[name]), required_by=list(self.site.dependents[name]),
                       advisory_sources=advisory_sources,
                       health=health, alarm_points=alarms, unavailable=problems, points=points)

    def view(self):
        inventory = list(self.inventory())
        proposals = [self.proposal(k) for k, r in self.signals.items() if r["alarm_seq"] is not None]
        result = dict(engine=ENGINE, site_sha256=self.site.hash, head=self.head, lane=self.site.lane,
                      operational_authority=False, authenticated_source=False, hardware_tested=False,
                      conformance=False, signals=list(self.signals.values()), inventory=inventory,
                      receipts=self.receipts, timeline=self.timeline, audit=list(self.audit),
                      review=assurance.review(self.site, self.head, inventory),
                      jobs=list(self.jobs.values()),
                      acknowledged=sorted(self.ack), plans=self.plans, proposals=proposals,
                      held_resources=sorted(self.fleet.holds), spent_milli=self.fleet.spent)
        if self.site.disturbance:
            result["disturbance"] = self.site.disturbance
        return dict(record=self.record(), report=deepcopy(result), report_sha256=digest(result))


def restore(document):
    """Treat all supplied history, including names of prior reviewers, as untrusted assertions."""
    require(type(document) is dict, "expected-object")
    if document.get("revision") != RECORD:
        return Trial(document)
    fields(document, "revision site steps head", "record-fields")
    trial = Trial(document["site"])
    for step in items(document["steps"], MAX_ACTIONS, "step-count"):
        fields(step, "key before action actor role", "step-fields")
        require(code(step["key"]) not in trial.by_key, "duplicate-operation")
        trial.append(**step)
    require(trial.head == document["head"], "record-mismatch")
    return trial
