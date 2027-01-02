"""Immutable facility studies with replayable, human-confirmed exercise records."""
from copy import deepcopy

from lfe.catalog import encode, require
from .. import workflow
from ..values import (MAX_ACTIONS, RECORD as HARDWARE_RECORD, REVISION as HARDWARE, choice,
                      code, digest, fields, flag, hash_value, interchange, items, label)
from . import ENGINE, MAX_BYTES, RECORD, REVISION, examples, imagery, inspection, missions, spatial, supply

ACTIONS = {"index-image": inspection.INDEX, "assess-image": inspection.ASSESS,
           "simulate": "profile proposal fault confirmed", "review": "job evidence decision confirmed",
           "handover": "job evidence reference confirmed",
           "maintenance": "job evidence confirmed", "control": "asset", "configure": "asset"}
LIMIT = MAX_BYTES - 2048


def from_hardware(data):
    """Preserve prior steps and scope. A record cannot be promoted to a dispatchable fleet."""
    return dict(revision=REVISION, facility="Hardware inventory", site=data, operations=None,
                power=None, case="normal", host=None,
                survey=dict(reference="Unplaced inventory", uncertainty_mm=0, origin=None, positions={}))


def intent(action):
    require(type(action) is dict, "exercise")
    kind = choice(action.get("kind"), ACTIONS, "exercise-kind")
    fields(action, "kind " + ACTIONS[kind], "exercise-fields",
           "marker" if kind in ("review", "assess-image") else "capture" if kind == "index-image" else "")
    if "marker" in action:
        inspection.validate_marker(action["marker"])
    for k in ("profile", "job", "fault", "asset"):
        if k in action:
            code(action[k])
    for k in ("proposal", "evidence"):
        if k in action:
            hash_value(action[k])
    if kind in ("index-image", "assess-image"):
        inspection.validate(action)
    if kind == "handover":
        code(action["reference"], "review-reference")
    if "decision" in action:
        choice(action["decision"], ("refer", "inconclusive", "acknowledge"), "review-decision")
    if "confirmed" in action:
        flag(action["confirmed"])
    return kind


class Facility:
    """No mutable source of truth outside the supplied document. One attempt per exercise ID."""

    def __init__(self, document):
        doc = self.doc = deepcopy(document)
        fields(doc, "revision site facility survey operations power case host", "facility-fields")
        require(doc["revision"] == REVISION, "facility-version")
        label(doc["facility"])
        require(len(encode(doc)) <= LIMIT, "facility-size")
        self.hardware = workflow.restore(doc["site"])
        self.site = site = self.hardware.site
        spatial.validate(site, doc["survey"])
        host = doc["host"]
        if host is not None:
            require(code(host) in site.assets and site.assets[host]["kind"] == "software-service",
                    "platform-asset")
        policy = doc["operations"]
        if policy is not None:
            require(doc["site"]["revision"] == HARDWARE and "inspection" not in site.doc,
                    "conflicting-fleet")
            missions.validate(site, policy)
        self.power = None
        if doc["power"] is not None:
            require(doc["site"]["revision"] == HARDWARE, "prior-steps")
            self.power = supply.run(site, doc["power"], doc["case"])
        else:
            require(doc["case"] == "normal", "power-case")
        self.host_loads = sorted(set(site.prerequisites(host)).intersection(
            a["asset"] for a in doc["power"]["loads"])) if host and self.power else []
        self.ops = missions.Operations(self.hardware, policy, self.power, host, self.host_loads)
        self.start = self.head = digest([ENGINE, interchange(doc), self.hardware.head])
        self.audit, self.steps, self.notes = [], {}, {}

    def _maintenance(self, action, key, actor, role):
        # Only a lifecycle flag on the specific simulated accessory after review.
        job = self.ops.jobs.get(action["job"])
        if not job or job["task"] != "maintain" or job["state"] != "reviewed":
            return "service-review-required"
        if action["evidence"] != job["evidence"]:
            return "evidence-mismatch"
        order = self.ops.work[job["work"]]
        if order["state"] != "independent-check-required":
            return "already-flagged"
        hardware = self.hardware
        change = dict(kind="lifecycle", asset=job["target"], stage="maintenance",
                      evidence=job["evidence"], confirmed=True)
        hardware.append(hardware.head, key, change, actor, role)
        outcome = hardware.audit[-1]["outcome"]
        if outcome == "recorded":
            order.update(state="maintenance-flagged", hardware_head=hardware.head)
        return outcome

    def decide(self, key, action, actor, role):
        kind = intent(action)
        if kind in ("control", "configure"):
            return "no-device-channel"
        if role != "analyst":
            return "operator-required"
        if kind in ("index-image", "assess-image"):
            if not action["confirmed"]:
                return "confirmation-required"
            return inspection.update(self.site, self.notes, key, action, actor)
        if self.site.lane != "simulated":
            return "read-only-lane"
        if not action["confirmed"]:
            return "confirmation-required"
        if kind == "handover":
            return self.ops.handover(action, actor)
        if kind == "review":
            return self.ops.review(action, actor)
        if kind == "maintenance":
            return self._maintenance(action, key, actor, role)
        return self.ops.attempt(action, key, self.head)

    def append(self, before, key, action, actor=workflow.OFFLINE_ACTOR, role="analyst"):
        hash_value(before)
        code(key, "operation-key")
        hash_value(actor)
        choice(role, ("analyst", "reader", "advisor"), "role")
        step = dict(before=before, key=key, action=deepcopy(action), actor=actor, role=role)
        if key in self.steps:
            require(encode(step) == encode(self.steps[key]), "operation-key-conflict")
            return
        require(self.head == before, "stale-record")
        require(len(self.steps) < MAX_ACTIONS, "record-full")
        require(len(encode(step)) <= 1024 and len(encode(self.record())) + len(encode(step)) + 1
                <= LIMIT, "record-size")
        outcome = self.decide(key, deepcopy(step["action"]), actor, role)
        self.head = digest([ENGINE, step, outcome, self.hardware.head, self.ops.jobs, self.ops.work,
                            self.notes, sorted(self.ops.held), self.ops.spent, self.ops.elapsed_s])
        self.steps[key] = step
        self.audit.append(dict(key=key, actor=actor, role=role, before=before, head=self.head,
                               kind=action["kind"], outcome=outcome, accepted=outcome in ("recorded", "held")))

    def record(self):
        return interchange(dict(revision=RECORD, facility=self.doc, steps=list(self.steps.values()),
                                head=self.head))

    def view(self):
        ops, h = self.ops, self.hardware
        site, doc = self.site, self.doc
        host = doc["host"]
        affected = self.power["first_interruption"] if self.power else {}
        jobs = list(ops.jobs.values())
        report = dict(engine=ENGINE, basis=self.start, head=self.head, site_sha256=site.hash, lane=site.lane,
                      authorized_for_control=False, hardware_tested=False, operational_authority=False,
                      verified_integration=False, regulatory_clearance=False, authenticated_history=False,
                      spatial=spatial.describe(site, doc["survey"]), power=self.power,
                      illustration=examples.illustration(site, doc["survey"]),
                      cases=supply.cases(doc["power"], site) if self.power else [],
                      host=dict(asset=host, requires=site.needs[host], panel_loads=self.host_loads,
                                covered=bool(self.host_loads), interrupted_at=affected.get(host))
                      if host else None, hardware_head=h.head, inventory=list(h.inventory()),
                      signals=list(h.signals.values()), inspections=list(self.notes.values()),
                      jobs=jobs, orders=list(ops.work.values()),
                      held=sorted(ops.held), elapsed_s=ops.elapsed_s, audit=self.audit,
                      proposals=[ops.proposal(p, self.head) for p in ops.profiles.values()])
        return dict(record=self.record(), report=deepcopy(report), report_sha256=digest(report))

    def image(self, key, expected):
        job = self.ops.jobs.get(code(key))
        require(job and job["photo"] and job["photo"]["sha256"] == hash_value(expected),
                "frame-mismatch")
        return imagery.attachment(job["photo"])

    def reframe(self, data):
        require(not self.steps, "save-before-reframing")
        doc = dict(self.doc, survey=spatial.import_map(self.site, data))
        return Facility(doc)


def restore(data):
    require(type(data) is dict, "expected-object")
    if data.get("revision") in (HARDWARE, HARDWARE_RECORD):
        return Facility(from_hardware(data))
    if data.get("revision") != RECORD:
        return Facility(data)
    fields(data, "revision facility steps head", "record-fields")
    facility = Facility(data["facility"])
    for step in items(data["steps"], MAX_ACTIONS, "step-count"):
        fields(step, "key before action actor role", "step-fields")
        require(code(step["key"]) not in facility.steps, "duplicate-operation")
        facility.append(**step)
    require(facility.head == data["head"], "record-mismatch")
    return facility
