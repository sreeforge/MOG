"""Exercise a real site replay, mission evidence, service handoff and fail-closed gates."""
import base64
from copy import deepcopy
import unittest

from hardware import examples as bench, workflow
from hardware.twin import examples, missions, model
from hardware.values import digest
from lfe.catalog import decode, encode, sha

A, B = "a"*64, "b"*64


def fixture(key="ridge"):
    return model.Facility(examples.example(key))


def proposal(f, profile="aerial"):
    return f.ops.proposal(f.ops.profiles[profile], f.head)


def intent(f, profile="aerial", fault="none", **kw):
    action = dict(kind="simulate", profile=profile, proposal=proposal(f, profile)["sha256"],
                  fault=fault, confirmed=True)
    return {**action, **kw}


def step(f, action, key=None, actor=A, role="analyst"):
    f.append(f.head, key or "Op" + str(len(f.steps)), action, actor, role)
    return f.audit[-1]["outcome"]


def decision(f, job, option="refer"):
    return dict(kind="review", job=job, evidence=f.ops.jobs[job]["evidence"],
                decision=option, confirmed=True)


class Rehearsals(unittest.TestCase):
    def test_all_facilities_replay_without_implied_infrastructure(self):
        for key in examples.SITES:
            f = fixture(key)
            view = f.view()
            self.assertFalse(view["report"]["authorized_for_control"])
            self.assertFalse(view["report"]["verified_integration"])
            self.assertFalse(view["report"]["regulatory_clearance"])
            self.assertEqual(view["report_sha256"], digest(view["report"]))
            restored = model.restore(decode(encode(f.record()))).view()
            self.assertEqual(view, restored)
            kinds = {a["kind"] for a in f.site.assets.values()}
            self.assertEqual("heliport" in kinds, key == "aviation")
            self.assertEqual("drone-pad" in kinds, key == "ridge")
            self.assertEqual("warehouse" in kinds, key == "warehouse")
            self.assertEqual("generator-set" in kinds, key in ("ridge", "warehouse", "compute", "aviation"))
            self.assertEqual(bool(f.power), "generator-set" in kinds)

    def test_authorization_chain_preserves_original_history_and_alarm(self):
        f = fixture()
        self.assertIn("reviewed-finding-required", proposal(f, "use-TRUCK")["holds"])
        self.assertEqual(step(f, intent(f), "Sky"), "recorded")
        j = f.ops.jobs["Sky"]
        self.assertEqual(j["steps"], ["automatic-takeoff", "inspect-site", "photograph",
                                     "return-and-land", "review-required"])
        frame = f.image("Sky", j["photo"]["sha256"])
        pixels = base64.b64decode(frame["pixels"], validate=True)
        self.assertEqual(len(pixels), frame["width"] * frame["height"])
        self.assertEqual(sha(pixels), frame["pixels_sha256"])
        self.assertGreater(len(set(pixels)), 100)
        self.assertEqual(frame["sample_sha256"], f.hardware.signals["oil"]["latest"]["sample_sha256"])
        self.assertTrue(frame["synthetic"])
        self.assertEqual(frame["target"], "TX-01")
        with self.assertRaisesRegex(ValueError, "frame-mismatch"):
            f.image("Sky", B)
        review = decision(f, "Sky")
        self.assertEqual(step(f, dict(review, evidence=A)), "evidence-mismatch")
        self.assertEqual(step(f, dict(review, confirmed=False)), "confirmation-required")
        self.assertEqual(step(f, review, actor=B), "recorded")
        self.assertEqual(step(f, review), "not-reviewable")
        self.assertEqual(f.ops.work["Sky"]["reviewer"], B)
        self.assertEqual(step(f, intent(f, "use-TRUCK"), "Visit"), "recorded")
        job = f.ops.jobs["Visit"]
        self.assertIn("travel-to-work-site", job["steps"])
        self.assertLess(job["steps"].index("verify-bench-isolation"),
                        job["steps"].index("replace-isolated-filter"))
        self.assertEqual(job["work"], "Sky")
        mark = dict(kind="maintenance", job="Visit", evidence=job["evidence"], confirmed=True)
        self.assertEqual(step(f, mark), "service-review-required")
        self.assertEqual(step(f, decision(f, "Visit", "acknowledge")), "recorded")
        self.assertEqual(step(f, dict(mark, evidence=B)), "evidence-mismatch")
        self.assertEqual(step(f, mark), "recorded")
        self.assertEqual(step(f, mark), "already-flagged")
        original = f.site.assets["FILTER"]["stage"]
        self.assertEqual(original, "in-service")
        hardware = workflow.restore(f.hardware.record())
        self.assertEqual(hardware.assets["FILTER"]["stage"], "maintenance")
        self.assertEqual(hardware.assets["TX-01"]["stage"], "in-service")
        self.assertIsNotNone(hardware.signals["oil"]["alarm_seq"])
        self.assertFalse(job["physical_change"])
        self.assertEqual(f.view(), model.restore(decode(encode(f.record()))).view())

    def test_every_review_must_be_applicable(self):
        f = fixture()
        step(f, intent(f), "Sky")
        self.assertEqual(step(f, decision(f, "Sky", "acknowledge")), "review-decision")
        self.assertEqual(step(f, decision(f, "Sky", "inconclusive")), "recorded")
        self.assertEqual(step(f, intent(f, "use-TRUCK")), "reviewed-finding-required")
        self.assertEqual(step(f, intent(f, "patrol")), "finding-already-open")

    def test_warehouse_handoff_ugv_and_agv(self):
        f = fixture("warehouse")
        self.assertEqual(step(f, intent(f, "use-UGV"), "Rover"), "recorded")
        self.assertEqual(f.ops.jobs["Rover"]["photo"]["example"], "reference-transformer")
        self.assertEqual(step(f, decision(f, "Rover")), "recorded")
        self.assertIn("reviewed-handoff-required", proposal(f, "use-TRUCK")["holds"])
        self.assertEqual(step(f, intent(f, "use-AGV"), "Cart"), "recorded")
        self.assertIn("follow-guide-path", f.ops.jobs["Cart"]["steps"])
        self.assertEqual(step(f, decision(f, "Cart", "acknowledge")), "recorded")
        self.assertEqual(step(f, intent(f, "use-AGV")), "part-already-allocated")
        self.assertEqual(step(f, intent(f, "use-AMR"), "Pickup"), "recorded")
        self.assertIn("aisle-transit", f.ops.jobs["Pickup"]["steps"])
        self.assertEqual(step(f, intent(f, "use-TRUCK")), "reviewed-handoff-required")
        step(f, decision(f, "Pickup", "acknowledge"))
        self.assertEqual(step(f, intent(f, "use-TRUCK", "tool-loss"), "Visit"), "held")
        self.assertNotIn("replace-isolated-filter", f.ops.jobs["Visit"]["steps"])
        self.assertIn("FILTER", f.ops.held)
        self.assertEqual(f.ops.work["Rover"]["state"], "held")
        self.assertNotEqual(step(f, intent(f, "use-TRUCK")), "recorded")

    def test_only_warehouse_transfer_is_interrupted(self):
        doc = examples.example("warehouse")
        # Without usable UPS energy 26 kW can supply all loads except
        # the final 1 kW conveyor. Its outage holds the storage handoff.
        doc["power"]["grid_w"] = 26000
        doc["power"]["ups"]["initial_wh"] = doc["power"]["ups"]["reserve_wh"]
        f = model.Facility(doc)
        self.assertEqual(f.power["first_interruption"], {"BELT": 0, "STORE": 0})
        self.assertEqual(f.power["unserved_wh"], 250)
        self.assertEqual(f.power["rows"][0]["deficits_w"], {"BELT": 1000})
        for key in ("use-AMR", "use-AGV"):
            plan = proposal(f, key)
            self.assertIn("BELT", plan["resources"])
            self.assertEqual(plan["holds"], ["supply-interrupted"])
            self.assertEqual(step(f, intent(f, key)), "supply-interrupted")
        self.assertFalse(f.ops.jobs)
        self.assertEqual(step(f, intent(f, "patrol")), "recorded")

    def test_assignment_identity_follows_the_evidence(self):
        f = fixture("warehouse")
        plan = proposal(f, "use-AMR")
        self.assertEqual([plan[k] for k in ("base", "target", "part")], ["STORE", "BAY", "SPARE"])
        self.assertNotEqual(plan["part"], proposal(f, "use-AGV")["part"])
        other = intent(f, "use-AGV")
        other["proposal"] = plan["sha256"]
        self.assertEqual(step(f, other), "stale-proposal")
        self.assertFalse(f.ops.jobs)
        self.assertEqual(step(f, intent(f, "use-AMR"), "Pick"), "recorded")
        job = model.restore(f.record()).ops.jobs["Pick"]
        for k in ("base", "vehicle", "target", "payload", "part", "point", "spare"):
            self.assertEqual(job[k], plan[k])

    def test_aircraft_release_and_uncertain_landing(self):
        f = fixture("aviation")
        for profile in f.ops.profiles:
            p = proposal(f, profile)
            self.assertEqual((p["before"], p["after"], p["unit"]), (6600, 6000, "s"))
            self.assertIn("pilot-release", p["steps"])
            self.assertNotIn("automatic-takeoff", p["steps"])
            self.assertTrue({"pilot", "preflight", "landing_clear", "airspace"} <= set(p["checks"]))
        self.assertEqual(step(f, intent(f, "use-HELI", "landing-uncertain"), "Flight"), "held")
        self.assertNotIn("landing", f.ops.jobs["Flight"]["steps"])
        self.assertTrue({"HELI", "HELI0", "HELI1"} <= f.ops.held)
        self.assertNotEqual(step(f, intent(f, "use-HELI")), "recorded")
        self.assertEqual(step(f, intent(f, "use-PLANE"), "Trip"), "recorded")
        self.assertIn("landing", f.ops.jobs["Trip"]["steps"])
        self.assertEqual(step(f, intent(f, "use-PLANE")), "aircraft-at-destination")

    def test_airfield_lighting_interruption_holds_piloted_rehearsals(self):
        d = examples.example("aviation")
        loss = model.Facility(dict(d, case="grid-loss"))
        self.assertFalse(loss.power["first_interruption"])
        self.assertNotIn("cooling-loss", loss.view()["report"]["cases"])
        off = model.Facility(dict(d, case="start-failed"))
        for name in ("HELI", "PLANE"):
            checks = proposal(off, "use-"+name)
            self.assertIn("L-"+name, checks["resources"])
            self.assertIn("supply-interrupted", checks["holds"])
            self.assertIn(name+"1", off.power["first_interruption"])
            self.assertEqual(step(off, intent(off, "use-"+name), name), "supply-interrupted")
        self.assertFalse(off.ops.jobs)

    def test_holds_and_spent_survive_uncertainty(self):
        for fault in missions.options("inspect")[1:]:
            f = fixture()
            self.assertEqual(step(f, intent(f, fault=fault), "Test"), "held")
            self.assertEqual(f.ops.spent, {"DR-07": 19000})
            if fault == "camera-loss":
                self.assertIsNone(f.ops.jobs["Test"]["photo"])
            self.assertIn("unresolved-mission", proposal(f, "patrol")["holds"])
            self.assertEqual(step(f, decision(f, "Test")), "not-reviewable")
            self.assertFalse(f.ops.work)
            self.assertNotEqual(step(f, intent(f)), "recorded")
            self.assertEqual(f.ops.jobs["Test"]["attempts"], 1)
            self.assertEqual(model.restore(f.record()).view(), f.view())

    def test_review_marker_refers_to_the_actual_replayed_frame(self):
        f = fixture()
        step(f, intent(f), "Flight")
        review = decision(f, "Flight")
        pin = f.ops.jobs["Flight"]["photo"]["pixels_sha256"]
        marker = dict(width=256, height=154, x=116, y=53, cue="intensity-change", frame_sha256=pin)
        for patch in (dict(x=True), dict(x=-1), dict(x=256), dict(y=154), dict(height=0),
                      dict(frame_sha256="invalid"), dict(cue="verified-damage"), dict(altitude=1)):
            with self.assertRaises(ValueError):
                step(f, dict(review, marker=dict(marker, **patch)))
        for patch in (dict(width=255), dict(frame_sha256="f"*64)):
            self.assertEqual(step(f, dict(review, marker=dict(marker, **patch))), "marker-frame-mismatch")
        self.assertFalse(f.ops.work)
        self.assertEqual(step(f, dict(review, marker=marker)), "recorded")
        marker.update(x=1)
        self.assertEqual(f.ops.work["Flight"]["marker"]["x"], 116)
        changed = f.record()
        changed["steps"][-1]["action"]["marker"]["x"] = 117
        with self.assertRaisesRegex(ValueError, "record-mismatch"):
            model.restore(changed)
        self.assertEqual(model.restore(f.record()).view(), f.view())

    def test_local_handover_preserves_the_hold_and_rejects_a_retry(self):
        f = fixture("aviation")
        profile = "use-HELI"
        self.assertEqual(step(f, intent(f, profile, "landing-uncertain"), "Arrival"), "held")
        job = f.ops.jobs["Arrival"]
        resources = set(job["held_resources"])
        self.assertEqual(resources, f.ops.held)
        state = (dict(f.ops.spent), f.ops.elapsed_s, f.hardware.head)
        handover = dict(kind="handover", job="Arrival", reference="Review-1", evidence=job["evidence"],
                        confirmed=True)
        self.assertEqual(step(f, dict(handover, job="Missing")), "held-job-required")
        self.assertEqual(step(f, dict(handover, evidence="f"*64)), "evidence-mismatch")
        self.assertEqual(step(f, dict(handover, confirmed=False)), "confirmation-required")
        self.assertEqual(step(f, handover, role="advisor"), "operator-required")
        for bad in (dict(handover, reference="label with spaces"), dict(handover, release=True)):
            with self.assertRaises(ValueError):
                step(f, bad)
        self.assertNotIn("handover", job)
        self.assertEqual(step(f, handover, actor=B), "recorded")
        self.assertEqual(job["handover"], dict(reference="Review-1", actor=B, evidence=job["evidence"],
                                               dispatched=False, released=False))
        self.assertEqual(step(f, handover), "already-referred")
        self.assertEqual(step(f, decision(f, "Arrival", "acknowledge")), "not-reviewable")
        self.assertIn("unresolved-mission", proposal(f, profile)["holds"])
        self.assertNotEqual(step(f, intent(f, profile)), "recorded")
        self.assertEqual(job["attempts"], 1)
        self.assertEqual(job["state"], "held")
        self.assertEqual(resources, f.ops.held)
        self.assertEqual(state, (f.ops.spent, f.ops.elapsed_s, f.hardware.head))
        self.assertEqual(model.restore(f.record()).view(), f.view())

    def test_policy_refusals_and_conflicting_head(self):
        f = fixture()
        before = f.head
        action = intent(f)
        self.assertEqual(step(f, action, "First", role="reader"), "operator-required")
        f.append(before, "First", action, A, "reader")
        self.assertEqual(len(f.steps), 1)
        with self.assertRaisesRegex(ValueError, "operation-key-conflict"):
            f.append(before, "First", action, B, "reader")
        with self.assertRaisesRegex(ValueError, "stale-record"):
            f.append(before, "Retry", action, A)
        self.assertEqual(step(f, action), "stale-proposal")
        self.assertEqual(step(f, intent(f, fault="tool-loss")), "inapplicable-fault")
        self.assertEqual(step(f, intent(f, confirmed=False)), "confirmation-required")
        self.assertEqual(step(f, intent(f), role="advisor"), "operator-required")
        for k in ("control", "configure"):
            for a in ("HELI", "TX-01", "DR-07", "TRUCK", "RY-02", "MOG"):
                self.assertEqual(step(f, dict(kind=k, asset=a)), "no-device-channel")
        self.assertFalse(f.ops.jobs)
        with self.assertRaisesRegex(ValueError, "exercise-fields"):
            step(f, intent(f, override=True))
        data = deepcopy(f.record())
        data["steps"][0]["actor"] = B
        with self.assertRaises(ValueError):
            model.restore(data)

    def test_policy_gates_apply_through_completion(self):
        for condition in proposal(fixture())["checks"]:
            doc = examples.example()
            doc["operations"]["conditions"][condition] = False
            f = model.Facility(doc)
            self.assertIn("condition-" + condition.replace("_", "-"), proposal(f)["holds"])
            self.assertFalse(step(f, intent(f)) == "recorded")
        d = examples.example()
        d["operations"]["ttl_ms"] = 180000
        self.assertIn("expired-conditions", proposal(model.Facility(d))["holds"])
        d = examples.example()
        d["operations"]["profiles"][0]["cost_milli"] = 80000
        self.assertIn("reserve", proposal(model.Facility(d))["holds"])
        d = examples.example()
        next(p for p in d["site"]["points"] if p["id"] == "air")["ttl_ms"] = 180000
        holds = proposal(model.Facility(d))["holds"]
        self.assertTrue({"charge-expires", "mapping-changed"} <= set(holds))
        d = examples.example()
        a = next(a for a in d["site"]["assets"] if a["id"] == "CAM-07")
        a["assurance"]["review_due"] = examples.NOW+179999
        self.assertIn("review-window", proposal(model.Facility(d))["holds"])
        a["interlock"] = False
        self.assertIn("interlock-unconfirmed", proposal(model.Facility(d))["holds"])

    def test_read_only_and_invalid_bindings(self):
        d = examples.example()
        d["site"]["lane"] = "observed-export"
        f = model.Facility(d)
        self.assertEqual(step(f, intent(f)), "read-only-lane")
        self.assertIn("read-only-lane", proposal(f)["holds"])
        for patch in (dict(vehicle="QD-08"), dict(payload="CAM-08"), dict(base="BAY"),
                      dict(charge="ground"), dict(target="RY-02"), dict(duration_s=True),
                      dict(point=[]), dict(task="launch"), dict(route="absent")):
            d = examples.example()
            d["operations"]["profiles"][0].update(patch)
            with self.assertRaises(ValueError):
                model.Facility(d)
        trial = workflow.Trial(bench.station())
        trial.append(trial.head, "Test", dict(kind="control", asset="DR-07"))
        shown = model.restore(trial.record())
        self.assertEqual(shown.hardware.head, trial.head)
        self.assertFalse(shown.ops.profiles)
        self.assertFalse(shown.power)
        self.assertIsNone(shown.doc["host"])
        with self.assertRaisesRegex(ValueError, "conflicting-fleet"):
            model.Facility(dict(shown.doc, operations=examples.example()["operations"]))


class InspectionNotes(unittest.TestCase):
    def setUp(self):
        site = examples.example()
        site["site"]["lane"] = "observed-export"
        self.f = model.Facility(site)
        self.note = dict(kind="index-image", asset="TX-01", media="image/jpeg", bytes=22103,
                         width=600, height=400, captured_at=examples.NOW - 1000, uncertainty_ms=1000,
                         reference="Log-12", sha256="b"*64, confirmed=True)

    def test_metadata_only_review_is_separate_from_simulation(self):
        f = self.f
        original = f.hardware.head
        self.assertEqual(step(f, self.note, "Photo"), "recorded")
        self.assertEqual(step(f, self.note), "already-indexed")
        item, = f.view()["report"]["inspections"]
        self.assertFalse(item["source_verified"] or item["content_verified_by_server"])
        assessment = dict(kind="assess-image", job="Photo", sha256=item["sha256"],
                          evidence=item["evidence"], decision="refer", confirmed=True)
        for k in ("sha256", "evidence"):
            self.assertEqual(step(f, {**assessment,k:"0"*64}), "evidence-mismatch")
        self.assertEqual(step(f, assessment, role="reader"), "operator-required")
        self.assertEqual(step(f, dict(assessment, confirmed=False)), "confirmation-required")
        self.assertEqual(step(f, assessment, actor=B), "recorded")
        self.assertEqual(step(f, assessment), "not-reviewable")
        review, = model.restore(f.record()).view()["report"]["inspections"]
        self.assertEqual(review["state"], "assessment-requested")
        self.assertEqual(review["reviewer"], B)
        self.assertEqual(review["submitted_by"], A)
        self.assertFalse(review["physical_change"] or review["dispatched"] or review["operational_authority"])
        self.assertFalse(f.ops.jobs or f.ops.work)
        self.assertEqual(step(f, intent(f)), "read-only-lane")
        self.assertEqual(step(f, dict(kind="control", asset="TX-01")), "no-device-channel")
        self.assertEqual(f.hardware.head, original)
        corrupt = f.record()
        corrupt["steps"][0]["action"]["width"] += 1
        with self.assertRaisesRegex(ValueError, "stale-record|record-mismatch"):
            model.restore(corrupt)

    def test_input_boundaries_and_clock(self):
        self.assertEqual(step(fixture(), self.note), "observed-export-required")
        self.assertEqual(step(self.f, dict(self.note, asset="nowhere")), "ineligible-asset")
        self.assertEqual(step(self.f, dict(self.note, uncertainty_ms=1001)), "capture-after-reference")
        self.assertEqual(step(self.f, self.note, role="advisor"), "operator-required")
        for change in ({"bytes": True}, {"width": -1}, {"height": 9000},
                       {"width": 6000, "height": 2001}, {"bytes": 6*1024*1024+1},
                       {"media":"image/svg+xml"}, {"sha256":"bad"}, {"filename":"private"},
                       {"reference":"file://local"}, {"pixels":"never"}, {"uncertainty_ms":None}):
            with self.assertRaises(ValueError):
                step(self.f, dict(self.note, **change))
        for i in range(8):
            self.assertEqual(step(self.f, dict(self.note, sha256=f"{i:064x}")), "recorded")
        self.assertEqual(step(self.f, self.note), "image-index-full")
        self.assertEqual(len(self.f.notes), 8)
