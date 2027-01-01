"""Time, quality, identity, incident gates, immutable review and fleet contention."""
from copy import deepcopy
import unittest

from hardware import catalog, examples as ex, values
from hardware.site import Site
from hardware.telemetry import replay
from hardware.workflow import Trial, restore
from lfe.catalog import decode, encode


def inspect(trial, robot="DR-07", fault="none", confirmed=True):
    p = trial.proposal("oil")
    return dict(kind="inspect", point="oil", robot=robot, fault=fault,
                confirmed=confirmed, proposal=p["sha256"])


def apply(trial, action, key=None, role="analyst"):
    trial.append(trial.head, key or "k" + str(len(trial.steps)), action, role=role)
    return trial.audit[-1]["outcome"]


def transition(stage, name="DR-07"):
    return dict(kind="lifecycle", asset=name, stage=stage, evidence="1"*64, confirmed=True)


def review(trial, change=0, key="k0"):
    return dict(kind="review", job=key, confirmed=True, photo=trial.jobs[key]["photo"]["sha256"],
                decision="model-cooling" if change else "refer", drop_milli=change)


class SiteTests(unittest.TestCase):
    def test_inventory_is_not_discovery(self):
        self.assertEqual(len(catalog.FAMILIES), sum(len(row[2].split()) for row in catalog.GROUPS))
        doc = ex.station()
        doc["assets"][1]["ports"].append(dict(ex.port("asdu/v1", key="new"),
                                                 protocol="future", version="A", security="unknown"))
        t = Trial(doc)
        inventory = t.view()["report"]["inventory"]
        self.assertEqual(inventory[0]["ports"], [])
        self.assertEqual(inventory[0]["alarm_points"], ["oil"])
        self.assertEqual(inventory[1]["ports"][1]["support"], "inventory-only")
        self.assertIn("untrusted-interface", inventory[1]["holds"])
        self.assertFalse(t.view()["report"]["operational_authority"])

    def test_invalid_graph_declarations(self):
        for mutate in (lambda d: d["assets"].append(d["assets"][0]),
                       lambda d: d["assets"][0].update(parent="OIL-01"),
                       lambda d: d["assets"][1].update(parent="unknown"),
                       lambda d: d["assets"][0].update(ports=[ex.port("loop/v1")]),
                       lambda d: d["assets"][0].update(kind="nuclear-grid-boundary"),
                       lambda d: d["assets"][0].update(password="secret"),
                       lambda d: d["assets"][1]["ports"][0].update(url="network"),
                       lambda d: d["links"].append(ex.link("GRID", "GRID")),
                       lambda d: d["links"].append(d["links"][0]),
                       lambda d: d["points"][0].update(asset="BUS"),
                       lambda d: d["points"][0].update(codec="loop/v2"),
                       lambda d: d["points"].append(d["points"][0]),
                       lambda d: d["points"][0]["alarm"].update(reset_milli=80000),
                       lambda d: d["inspection"]["fleet"][0].update(charge="ground"),
                       lambda d: d.update(lane="live"),
                       lambda d: d.update(revision="mog.hardware/v9")):
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                site = ex.station()
                mutate(site)
                Trial(site)

    def test_mesh_supported_nuclear_only_at_boundary(self):
        doc = ex.station()
        doc["assets"].append(ex.asset("border", "Grid handoff", "nuclear-grid-boundary"))
        doc["links"] += [ex.link("BUS", "PV-04"), ex.link("border", "BUS")]
        self.assertIn("border", Site(doc).assets)
        doc["links"].append(ex.link("RY-02", "border", "protects"))
        with self.assertRaisesRegex(ValueError, "inventory-only"):
            Site(doc)

    def test_station_hysteresis_and_ack(self):
        doc = ex.station()
        trial = Trial(doc)
        value = trial.signals["oil"]
        self.assertEqual(value["transitions"][0]["seq"], 7)
        self.assertEqual(value["latest"]["milli"], 86000)
        ack = dict(kind="acknowledge", point="oil")
        self.assertEqual(apply(trial, ack), "recorded")
        self.assertEqual(apply(trial, ack), "already-acknowledged")
        self.assertEqual(value["alarm_seq"], 7)
        doc["samples"].append(ex.sample("oil", 16000, 9))  # 75 C
        self.assertEqual(Trial(doc).signals["oil"]["alarm_seq"], 7)
        doc["samples"].append(ex.sample("oil", 15680, 10, quality="bad"))
        self.assertEqual(Trial(doc).signals["oil"]["alarm_seq"], 7)
        doc["samples"].append(ex.sample("oil", 15680, 11))
        signal = Trial(doc).signals["oil"]
        self.assertIsNone(signal["alarm_seq"])
        self.assertEqual(signal["transitions"][-1]["state"], "cleared")

    def test_ttl_at_boundary_and_uncertainty(self):
        doc = ex.station()
        doc["now"] += 179999
        self.assertTrue(Trial(doc).signals["oil"]["usable"])
        doc["assets"][8]["ports"][0]["uncertainty_ms"] = 1
        self.assertEqual(Trial(doc).signals["oil"]["state"], "stale")
        doc["assets"][8]["ports"][0].update(clock="unsynced")
        self.assertEqual(Trial(doc).signals["oil"]["state"], "clock-unverified")

    def test_unbounded_clock_never_assumed_exact(self):
        doc = ex.station()
        del doc["assets"][8]["ports"][0]["uncertainty_ms"]
        t = Trial(doc)
        self.assertEqual(t.signals["oil"]["state"], "clock-unverified")
        self.assertIsNone(t.signals["oil"]["alarm_seq"])

    def test_fresh_receipt_cannot_refresh_old_sample(self):
        doc = ex.station()
        repeat = dict(doc["samples"][7], received=ex.NOW + 200000)
        doc.update(now=repeat["received"])
        doc["samples"].append(repeat)
        data, receipts, _ = replay(Site(doc))
        self.assertEqual((receipts[-1]["status"], len(data["oil"]["history"])), ("duplicate", 8))
        self.assertEqual(data["oil"]["state"], "stale")

    def test_timeline_boundaries_expiry_ties_and_only_then_known_state(self):
        doc = ex.station()
        doc["now"] += 180000
        doc["assets"][8]["ports"][0]["uncertainty_ms"] = 1000
        doc["samples"].append(dict(doc["samples"][7], received=doc["now"]))
        trial = Trial(doc)
        trace = trial.view()["report"]["timeline"]
        self.assertEqual(len(trace), len(doc["samples"])+2)
        self.assertEqual(trace[0]["changes"], [dict(point="oil", alarm_seq=None, transition=None,
                         state="fresh", milli=55000, source_at=ex.NOW-420000)])
        self.assertEqual(trace[6]["changes"][0]["transition"], "raised")
        self.assertEqual([e["status"] for e in trace[-3:]], ["stale", "stale", "duplicate"])
        self.assertEqual([e["when"] for e in trace[-3:]], [ex.NOW+179000, doc["now"], doc["now"]])
        self.assertEqual(len(trace[-2]["changes"]), 7)
        self.assertIsNone(trace[-2]["index"])
        for item in (trace[-3], trace[-1]):
            row, = item["changes"]
            self.assertEqual(row["alarm_seq"], 7)
            self.assertEqual(row["state"], "stale")
            self.assertIsNone(row["milli"])
        # The trace is independent of later acknowledgements.
        apply(trial, dict(kind="acknowledge", point="oil"))
        self.assertEqual(trial.timeline, trace)

    def test_timeline_disconnect_reconnect_requires_good_sample(self):
        doc = ex.station()
        event = dict(point="oil", seq=9, op="down", at=ex.NOW, received=ex.NOW)
        doc["samples"].extend([event, ex.sample("oil", 12000, 10), dict(event, op="up", seq=11),
                               ex.sample("oil", 12000, 12, quality="uncertain"),
                               ex.sample("oil", 12000, 13)])
        tail = Trial(doc).timeline[-5:]
        self.assertEqual(tail[1]["status"], "offline-sample")
        rows = [e["changes"][0] for e in tail]
        self.assertEqual([r["state"] for r in rows], [
            "disconnected", "disconnected", "awaiting-sample", "uncertain", "fresh"])
        self.assertEqual([r["milli"] for r in rows], [None]*4+[50000])
        self.assertEqual([r["transition"] for r in rows], [None]*4+["cleared"])

    def test_link_cycle_and_bad_quality(self):
        doc = ex.station()
        down = dict(op="down", point="oil", at=ex.NOW, received=ex.NOW, seq=9)
        for event, status in ((down, "disconnected"), (ex.sample("oil", 12000, 10), "disconnected"),
                              (dict(down, seq=11, op="up"), "awaiting-sample"),
                              (ex.sample("oil", 17760, 12, quality="uncertain"), "uncertain"),
                              (ex.sample("oil", 23300, 13), "bad"),
                              (ex.sample("oil", 17760, 14), "fresh")):
            doc["samples"].append(event)
            t = Trial(doc)
            self.assertEqual(t.signals["oil"]["state"], status)
            self.assertEqual(t.signals["oil"]["alarm_seq"], 7)
            self.assertEqual(t.proposal("oil")["recommended"] is None, status != "fresh")

    def test_contradictions_quarantine_remaining_window(self):
        for seq, offset, status in ((8, 0, "conflict"), (9, -1, "out-of-order"),
                                    (9, 1, "clock-ahead"), (10, 0, "sequence-gap")):
            doc = ex.station()
            doc["samples"] += [dict(ex.sample("oil", 4000, seq), at=ex.NOW+offset),
                               ex.sample("oil", 17760, 9)]
            trial = Trial(doc)
            self.assertEqual(trial.signals["oil"]["state"], status)
            self.assertIsNone(trial.proposal("oil")["recommended"])

    def test_browser_json_integral_float_round_trip(self):
        doc = ex.station()
        doc["samples"][-3]["raw"]["Reading"] = 28.0
        trial = Trial(doc)
        fresh = trial.record()
        self.assertIs(type(fresh["site"]["samples"][-3]["raw"]["Reading"]), int)
        self.assertEqual(restore(fresh).view(), trial.view())
        doc["samples"][0]["seq"] = 1.0
        with self.assertRaisesRegex(ValueError, "source-sequence"):
            Trial(doc)

    def test_unsupported_or_misordered_events(self):
        for extra in (dict(received=ex.NOW+1), dict(received=ex.NOW-1), dict(op="down"),
                      dict(point="missing"), dict(seq=True), dict(quality="estimated"),
                      dict(op="write"), dict(raw=None)):
            doc = ex.station()
            doc["samples"].append(dict(ex.sample("oil", 4000, 9), **extra))
            with self.assertRaises(ValueError):
                Trial(doc)

    def test_documents_bounded_and_identity_pinned(self):
        for value in (True, -1, [], "0"):
            doc = ex.station()
            doc["points"][0]["ttl_ms"] = value
            with self.assertRaises(ValueError):
                Trial(doc)
        doc = ex.station()
        doc["samples"] *= 20
        with self.assertRaises(ValueError):
            Trial(doc)
        doc = ex.station()
        a = Trial(doc).head
        doc["reference"] += " updated"
        self.assertNotEqual(Trial(doc).head, a)


class WorkflowTests(unittest.TestCase):
    def test_offline_flight_and_frame(self):
        doc = ex.station()
        original = deepcopy(doc)
        trial = Trial(doc)
        p = trial.proposal("oil")
        self.assertEqual(p["recommended"], "DR-07")
        self.assertEqual([r["margin_milli"] for r in p["options"]], [40000, 36000])
        self.assertEqual(apply(trial, inspect(trial)), "recorded")
        job = trial.jobs["k0"]
        self.assertEqual(job["steps"], ["reserved", "automatic-takeoff", "photograph",
                                       "return-to-dock", "review-required"])
        photo = job["photo"].copy()
        expected = photo.pop("sha256")
        self.assertEqual(values.digest(photo), expected)
        self.assertEqual(len(bytes.fromhex(photo["data"])), 640)
        self.assertTrue(photo["synthetic"])
        self.assertEqual(apply(trial, inspect(trial)), "review-open")
        self.assertEqual(apply(trial, dict(review(trial), photo="1"*64)), "photo-mismatch")
        self.assertEqual(apply(trial, review(trial, 12000)), "recorded")
        self.assertEqual((job["remediation"]["next"], job["remediation"]["projected_milli"]),
                         ("escalate", 74000))
        self.assertEqual(trial.signals["oil"]["latest"]["milli"], 86000)
        self.assertEqual(trial.signals["oil"]["alarm_seq"], 7)
        self.assertEqual(trial.proposal("oil")["recommended"], "QD-08")
        self.assertEqual(doc, original)
        self.assertEqual(restore(decode(encode(trial.record()))).view(), trial.view())

    def test_walk_and_counterfactual_reset_never_overrides(self):
        t = Trial(ex.station())
        apply(t, inspect(t, "QD-08"))
        job = t.jobs["k0"]
        self.assertIn("walk-out", job["steps"])
        self.assertNotIn("automatic-takeoff", job["steps"])
        apply(t, review(t, 13000))
        self.assertEqual(job["remediation"]["next"], "independent-verification")
        self.assertFalse(job["remediation"]["physical_change"])
        self.assertIsNotNone(t.signals["oil"]["alarm_seq"])
        self.assertEqual(apply(t, review(t, 13000)), "not-reviewable")

    def test_weather_and_reserve_fallback(self):
        doc = ex.station()
        doc["inspection"]["conditions"]["weather"] = False
        t = Trial(doc)
        self.assertEqual(t.proposal("oil")["recommended"], "QD-08")
        self.assertEqual(apply(t, inspect(t)), "condition-weather")
        doc["inspection"]["fleet"][1]["reserve_milli"] = 61001
        t = Trial(doc)
        self.assertIsNone(t.proposal("oil")["recommended"])
        self.assertEqual(apply(t, inspect(t, "QD-08")), "reserve")
        self.assertFalse(t.jobs)

    def test_all_faults_hold_the_robot_and_shared_dock(self):
        for fault in ("link-loss", "sensor-loss", "dock-busy", "image-failure", "unknown-outcome"):
            t = Trial(ex.station())
            self.assertEqual(apply(t, inspect(t, fault=fault)), "held")
            self.assertEqual(t.jobs["k0"]["attempts"], 1)
            self.assertNotIn("return-to-dock", t.jobs["k0"]["steps"])
            self.assertIn("DOCK", t.fleet.holds)
            self.assertTrue(all("unresolved-mission" in o["reasons"]
                                for o in t.proposal("oil")["options"]))
            self.assertEqual(apply(t, inspect(t)), "review-open")
            self.assertEqual(apply(t, transition("maintenance")), "unresolved-mission")
            self.assertEqual(len(t.jobs), 1)

    def test_independent_policy_holds(self):
        for index, patch, reason in (
                (0, dict(interlock=False), "interlock-unconfirmed"),
                (8, dict(commissioned=False), "commissioning-unconfirmed"),
                (0, dict(owner="other"), "outside-owner"),
                (6, dict(stage="quarantined"), "not-in-service"),
                (12, dict(patch="review"), "support-unconfirmed"),
                (14, dict(support_end=ex.NOW), "support-unconfirmed"),
                (0, dict(zone="protected"), "local-authority")):
            doc = ex.station()
            doc["assets"][index].update(patch)
            t = Trial(doc)
            self.assertEqual(apply(t, inspect(t)), reason)
            self.assertFalse(t.jobs)
        doc = ex.station()
        doc["now"] += doc["inspection"]["ttl_ms"]
        t = Trial(doc)
        self.assertEqual(apply(t, inspect(t)), "expired-conditions")

    def test_role_confirmation_ownership_and_no_live_lane(self):
        t = Trial(ex.station())
        for role in ("reader", "advisor"):
            self.assertEqual(apply(t, inspect(t), role=role), "operator-required")
        self.assertEqual(apply(t, inspect(t, confirmed=False)), "confirmation-required")
        for kind in ("control", "configure"):
            self.assertEqual(apply(t, dict(kind=kind, asset="TX-01")), "no-device-channel")
        self.assertTrue(all(not event["accepted"] for event in t.audit))
        self.assertFalse(t.jobs)
        for lane in ("modeled", "observed-export"):
            doc = ex.station()
            doc["lane"] = lane
            t = Trial(doc)
            self.assertEqual(apply(t, inspect(t)), "read-only-lane")
            self.assertEqual(apply(t, transition("maintenance")), "read-only-lane")
            self.assertFalse(t.jobs)

    def test_optimistic_record_idempotency_and_stale_proposal(self):
        t = Trial(ex.station())
        op = inspect(t)
        old = t.head
        t.append(old, "once", op)
        t.append(old, "once", op)
        self.assertEqual((len(t.audit), len(t.jobs)), (1, 1))
        with self.assertRaisesRegex(ValueError, "stale-record"):
            t.append(old, "other", op)
        with self.assertRaisesRegex(ValueError, "key-conflict"):
            t.append(old, "once", dict(op, confirmed=False))
        self.assertEqual(apply(t, op), "stale-proposal")
        altered = deepcopy(t.record())
        altered["steps"][0]["role"] = "advisor"
        with self.assertRaises(ValueError):
            restore(altered)

    def test_transitive_dependencies_and_maintenance_impact(self):
        t = Trial(ex.station())
        self.assertEqual(t.site.needs["CAM-07"], ("DOCK", "DR-07"))
        self.assertEqual(t.site.needs["BUS"], ())  # A feed is not proof of loss on failure.
        self.assertEqual(t.site.dependents["DOCK"], ("CAM-07", "CAM-08", "DR-07", "QD-08"))
        self.assertEqual(apply(t, transition("retired", "DOCK")), "dependent-components")
        self.assertEqual(apply(t, transition("maintenance", "DOCK")), "recorded")
        self.assertIsNone(t.proposal("oil")["recommended"])
        self.assertIn("not-in-service", t.proposal("oil")["options"][0]["reasons"])
        self.assertEqual(restore(t.record()).view(), t.view())

    def test_dependencies_bind_to_review_and_cannot_cycle(self):
        doc = ex.station()
        doc["links"].append(ex.link("DOCK", "CAM-07", "depends-on"))
        with self.assertRaisesRegex(ValueError, "dependency-cycle"):
            Trial(doc)
        doc["links"].pop()
        doc["links"].append(ex.link("DOCK", "INV-04", "depends-on"))
        t = Trial(doc)
        self.assertIn("mapping-changed", t.site.posture["DOCK"]["holds"])
        for option in t.proposal("oil")["options"]:
            self.assertIn("identity-unreviewed", option["reasons"])
            self.assertIn("support-unconfirmed", option["reasons"])
        self.assertIsNone(t.proposal("oil")["recommended"])

    def test_missing_support_window_withholds_simulation(self):
        doc = ex.station()
        del doc["assets"][6]["support_end"]
        t = Trial(doc)
        self.assertEqual(apply(t, inspect(t)), "support-unconfirmed")
        self.assertEqual(t.proposal("oil")["recommended"], "QD-08")
        self.assertIn("support-unknown", t.view()["report"]["inventory"][6]["holds"])

    def test_maintenance_and_patch_plan_change_no_firmware(self):
        t = Trial(ex.station())
        patch = dict(kind="patch-plan", asset="DR-07", firmware="training-3", package="2"*64,
                     evidence="1"*64, confirmed=True)
        self.assertEqual(apply(t, patch), "maintenance-required")
        self.assertEqual(apply(t, transition("maintenance")), "recorded")
        self.assertEqual(apply(t, patch), "recorded")
        self.assertFalse(t.plans["DR-07"]["installed"])
        self.assertNotIn("firmware", t.assets["DR-07"])
        self.assertEqual(apply(t, transition("installed")), "recorded")
        self.assertEqual(apply(t, transition("in-service")), "recommissioning-required")
        self.assertEqual(apply(t, transition("retired", "DR-07")), "dependent-components")
        self.assertEqual(apply(t, transition("maintenance", "RY-02")), "local-authority")
        self.assertEqual(apply(t, transition("disposed", "DR-07")), "invalid-transition")
        self.assertEqual(t.proposal("oil")["recommended"], "QD-08")

    def test_identity_expiration_configuration_drift_and_exposure(self):
        for key, value, expected in (
            ("review_due", ex.NOW, "review-required"),
            ("credential_until", ex.NOW, "expired-identity"),
            ("reported_config", "0"*64, "configuration-drift"),
            ("binding", "a"*64, "mapping-changed"),
            ("exposure", "open", "exposure-open"),
        ):
            doc = ex.station()
            robot = doc["assets"][6]
            robot["assurance"][key] = value
            t = Trial(doc)
            self.assertEqual(apply(t, inspect(t)), expected)
            self.assertIn(expected, t.view()["report"]["inventory"][6]["holds"])
            self.assertEqual(t.proposal("oil")["recommended"], "QD-08")

    def test_alias_uniqueness_and_missing_provisioning(self):
        doc = ex.station()
        doc["assets"][7]["assurance"]["alias"] = doc["assets"][6]["assurance"]["alias"]
        with self.assertRaisesRegex(ValueError, "duplicate-identity"):
            Trial(doc)
        doc = ex.station()
        del doc["assets"][6]["assurance"]
        t = Trial(doc)
        self.assertEqual(apply(t, inspect(t)), "identity-unreviewed")

    def test_new_threshold_requires_independent_mapping_review(self):
        doc = ex.station()
        doc["points"][0]["alarm"]["high_milli"] += 500
        t = Trial(doc)
        self.assertIsNone(t.proposal("oil")["recommended"])
        self.assertEqual(apply(t, inspect(t)), "mapping-changed")
        self.assertEqual(apply(t, inspect(t, "QD-08")), "mapping-changed")

    def test_declared_legacy_link_never_clears_with_happy_reading(self):
        doc = ex.station()
        doc["assets"][8]["ports"][0].update(security="none")
        t = Trial(doc)
        self.assertTrue(t.signals["oil"]["usable"])
        for option in t.proposal("oil")["options"]:
            self.assertIn("untrusted-interface", option["reasons"])
            self.assertIn("mapping-changed", option["reasons"])
        self.assertFalse(t.jobs)


class RemediationTests(unittest.TestCase):
    def decision(self, trial, fault="none"):
        return dict(kind="response", job="k0", fault=fault, confirmed=True,
                    photo=trial.jobs["k0"]["photo"]["sha256"])

    def test_thermal_balance_counterfactual(self):
        trial = Trial(ex.station())
        original = deepcopy(trial.signals)
        self.assertEqual(apply(trial, inspect(trial)), "recorded")
        choice = self.decision(trial)
        self.assertEqual(apply(trial, dict(choice, confirmed=False)), "confirmation-required")
        self.assertEqual(apply(trial, dict(choice, photo="f"*64)), "photo-mismatch")
        self.assertEqual(apply(trial, choice), "recorded")
        result = trial.jobs["k0"]["remediation"]
        # 100 kJ/K, +10 kW -50 kW over 10 s gives -4 K each step.
        self.assertEqual([v["projected_milli"] for v in result["trace"]],
                         [82000, 78000, 74000, 70000, 71000])
        self.assertEqual(result["trace"][-1]["without_response_milli"], 91000)
        self.assertEqual(result["used_ws"], 20*3600)
        self.assertEqual(result["next"], "independent-verification")
        self.assertFalse(result["physical_change"])
        self.assertEqual(trial.signals, original)
        self.assertEqual(apply(trial, choice), "not-reviewable")
        self.assertEqual(restore(trial.record()).view(), trial.view())

    def test_interrupts_and_no_automatic_retries(self):
        for fault in ("sensor-loss", "local-hold", "unknown-outcome", "no-removal"):
            trial = Trial(ex.station())
            apply(trial, inspect(trial, "QD-08"))
            self.assertEqual(apply(trial, self.decision(trial, fault)), "recorded")
            result = trial.jobs["k0"]["remediation"]
            self.assertFalse(result["reaches_reset"])
            self.assertEqual(result["next"], "escalate")
            if fault != "no-removal":
                self.assertEqual(result["outcome"], fault)
                self.assertEqual(len(result["trace"]), 1)
            else:
                self.assertEqual(result["outcome"], "energy-limit")
            self.assertEqual(len(trial.jobs), 1)

    def test_dependencies_limits_and_guards(self):
        doc = ex.station()
        doc["links"] = [e for e in doc["links"] if e["relation"] != "cools"]
        with self.assertRaisesRegex(ValueError, "thermal-dependency"):
            Trial(doc)
        for mutate, reason in (
            (lambda d: d["assets"][5].update(interlock=False), "interlock-unconfirmed"),
            (lambda d: d["assets"][5]["assurance"].update(review_due=ex.NOW+1000), "review-window"),
            (lambda d: d["inspection"].update(ttl_ms=30000), "expired-conditions"),
            (lambda d: d["samples"][-3].update(quality="bad"), "state-window"),
            (lambda d: d["points"][5].update(ttl_ms=80000), "state-window"),
        ):
            doc = ex.station()
            mutate(doc)
            trial = Trial(doc)
            apply(trial, inspect(trial))
            self.assertEqual(apply(trial, self.decision(trial)), reason)
            self.assertIsNone(trial.jobs["k0"]["remediation"])
        for settings, stop in ((dict(budget_wh=4), "energy-limit"),
                               (dict(ceiling_milli=85000), "temperature-limit")):
            doc = ex.station()
            doc["response"].update(settings)
            trial = Trial(doc)
            apply(trial, inspect(trial))
            apply(trial, self.decision(trial))
            result = trial.jobs["k0"]["remediation"]
            self.assertEqual(result["outcome"], stop)
            self.assertEqual(result["used_ws"], 0)


class SiteReview(unittest.TestCase):
    def test_declared_port_is_never_a_bound_reader(self):
        from hardware import training
        site = training.load("exchange")
        station = site["assets"][-1]
        station["ports"].append(dict(station["ports"][0], id="same", security="isolated"))
        trial = Trial(site)
        evidence = trial.view()["report"]
        p, other, unbound = evidence["inventory"][-1]["ports"]
        self.assertEqual((p["bound"], p["candidates"]), (["Position"], ["serial-asdu/v1"]))
        self.assertFalse(other["candidates"])
        self.assertEqual(unbound["candidates"], p["candidates"])
        self.assertEqual(unbound["support"], "inventory-only")
        summary = evidence["review"]["summary"]
        self.assertEqual((summary["ports"], summary["bound_ports"]), (6, 4))
        self.assertFalse(summary["operational_authority"] or summary["authenticated_source"])
        groups = {g["rule"]:g["findings"] for g in summary["groups"]}
        self.assertEqual(groups["unmapped-port"], [dict(asset="Station", refs=["same", "spare"])])
        self.assertEqual(groups["unavailable-signal"], [dict(asset="Swap", refs=["Net"])])
        self.assertNotIn("TELEMETERED", str(summary))
        self.assertEqual(summary["basis"], trial.head)
        self.assertEqual(values.digest(summary), evidence["review"]["receipt"])

    def test_reconciliation_precedes_other_evidence(self):
        t = Trial(ex.station())
        first = t.view()["report"]["review"]
        apply(t, inspect(t, fault="link-loss"))
        next_review = t.view()["report"]["review"]
        self.assertNotEqual(first["receipt"], next_review["receipt"])
        self.assertEqual(next_review, restore(t.record()).view()["report"]["review"])
        most_urgent = next_review["summary"]["groups"][0]
        self.assertEqual(most_urgent["rule"], "unresolved-mission")
        self.assertEqual([v["asset"] for v in most_urgent["findings"]], ["CAM-07", "DOCK", "DR-07"])

    def test_passive_asset_never_requires_a_fictitious_endpoint(self):
        site = ex.empty()
        site["assets"] = [ex.asset("Tower", "Tower", "tower")]
        summary = Trial(site).view()["report"]["review"]["summary"]
        self.assertEqual(summary["groups"], [])
        self.assertEqual(summary["bound_ports"], 0)
        self.assertEqual(summary["review_assets"], 0)


class LifecycleTests(unittest.TestCase):
    def test_all_families_start_without_authority(self):
        for name, profile in catalog.FAMILIES.items():
            with self.subTest(family=name):
                doc = ex.empty()
                a = ex.asset("A", "Inventory only", name)
                doc["assets"] = [a]
                t = Trial(doc)
                row, = t.inventory()
                self.assertEqual(row["health"], "unmonitored")
                self.assertEqual(row["ports"], [])
                for intent in ("configure", "control"):
                    self.assertEqual(apply(t, dict(kind=intent, asset="A")), "no-device-channel")
                report = restore(t.record()).view()["report"]
                self.assertFalse(report["operational_authority"])
                self.assertEqual([e["accepted"] for e in report["audit"]], [False, False])
                if profile["role"] == "local" or name == "nuclear-grid-boundary":
                    self.assertEqual(apply(t, transition("maintenance", "A")), "local-authority")
                if profile["role"] in ("passive", "component"):
                    a["ports"] = [ex.port("contact/v1")]
                    with self.assertRaisesRegex(ValueError, "passive-endpoint"):
                        Site(doc)

    @staticmethod
    def instrument(stage):
        from hardware import assurance
        doc = ex.empty()
        device = ex.asset("A", "Sensor", "sensor", commissioned=True, interlock=True,
                          support_end=ex.NOW+60000, patch="current")
        device["stage"] = stage
        device["assurance"] = dict(
            alias="Reviewed", checked_at=ex.NOW, review_due=ex.NOW+60000, credential_until=None,
            binding=assurance.binding(device, [], []), expected_config="1"*64, reported_config="1"*64,
            exposure="reviewed")
        doc["assets"] = [device]
        return doc

    def test_all_stage_pairs_require_a_permitted_transition(self):
        allowed = {
            "unverified": {"planned", "installed"},
            "planned": {"installed", "retired"},
            "installed": {"in-service", "maintenance", "quarantined", "retired"},
            "in-service": {"maintenance", "quarantined", "retired"},
            "maintenance": {"installed", "quarantined", "retired"},
            "quarantined": {"maintenance", "retired"},
            "retired": {"disposed"},
            "disposed": set(),
        }
        self.assertEqual(set(allowed), set(catalog.STAGES))
        for start, following in allowed.items():
            for end in allowed:
                with self.subTest(start=start, end=end):
                    t = Trial(self.instrument(start))
                    outcome = apply(t, transition(end, "A"))
                    accepted = end in following
                    self.assertEqual(outcome, "recorded" if accepted else "invalid-transition")
                    self.assertEqual(t.site.assets["A"]["stage"], start)
                    recovered = restore(t.record())
                    self.assertEqual(recovered.assets["A"]["stage"], end if accepted else start)
                    self.assertEqual(recovered.audit[-1]["accepted"], accepted)
                    self.assertEqual(recovered.view(), t.view())

    def test_onboarding_requires_evidence_at_the_evaluation_time(self):
        for change in (dict(interlock=False), dict(commissioned=False), dict(patch="deferred"),
                       dict(support_end=ex.NOW), dict(enabled=False)):
            with self.subTest(change=change):
                doc = self.instrument("installed")
                doc["assets"][0].update(change)
                t = Trial(doc)
                self.assertEqual(apply(t, transition("in-service", "A")), "recommissioning-required")
                self.assertEqual(t.assets["A"]["stage"], "installed")
        for lane in ("observed-export", "modeled"):
            t = Trial(dict(self.instrument("installed"), lane=lane))
            self.assertEqual(apply(t, transition("in-service", "A")), "read-only-lane")
        t = Trial(self.instrument("installed"))
        change = transition("in-service", "A")
        self.assertEqual(apply(t, dict(change, confirmed=False)), "confirmation-required")
        self.assertEqual(apply(t, change, role="advisor"), "operator-required")
        self.assertEqual(apply(t, change), "recorded")
        self.assertIn("baseline-changed", next(t.inventory())["holds"])
        self.assertEqual(restore(t.record()).view(), t.view())
