from copy import deepcopy
from dataclasses import replace
from itertools import product
import unittest

from agents import context, decision, evaluate, model, screen
from electrical.radial import reference_for
from lfe import events, study
from lfe.catalog import decode, encode, sha
from lfe.checks.feeder import feeder
from tests.lfe_fixtures import observations


class ShiftTests(unittest.TestCase):
    def setUp(self):
        self.frame = context.fixture()

    def test_two_individually_acceptable_choices_conflict(self):
        rows = screen.compare(self.frame)
        self.assertEqual(len(rows), 16)
        self.assertEqual(len(set((r["east"], r["west"]) for r in rows)), 16)
        for r in rows:
            self.assertEqual(sum(r["readings_kwh"]), 1800)
        margins = {(r["east"], r["west"]): r["min_margin"]["current_ma"] for r in rows}
        self.assertEqual((margins[2, 3], margins[3, 2], margins[2, 2]), (1407, 1407, -3089))
        self.assertEqual(margins[3, 3], -838)
        self.assertEqual(rows.count(screen.best(rows)), 1)
        self.assertEqual(screen.best(rows), screen.best(reversed(rows)))
        self.assertEqual(screen.score(screen.best(rows)), (116353, 1, 1, 3))

    def test_conservative_against_independent_complex_ac_reference(self):
        for kv, r, x, q in product((8, 10, 20), (100, 400, 800), (100, 300, 800), (1, 650, 1800)):
            frame = replace(self.frame, nominal_kv=kv, line_milliohm=r, reactance_milliohm=x,
                            reactive_kvar=q)
            for kw in (4, 1680, 1920, 3600):
                with self.subTest(kw=kw, kv=kv, r=r, x=x, q=q):
                    mv, ma = screen.bounds(frame, kw)
                    value = reference_for(feeder(kw, q, r, x, kv))
                    for gap in (ma - value["current_a"] * 1000, value["receiving_v"] * 1000 - mv):
                        self.assertGreaterEqual(gap, -1e-7)
                        self.assertLess(gap, 1.0000001)

    def test_limits_and_uncertainty_endpoints(self):
        self.assertEqual(screen.interval(self.frame, 480)["reasons"], ["current_ma"])
        self.assertEqual(screen.interval(self.frame, 470)["reasons"], [])
        self.assertEqual(screen.interval(self.frame, 10)["reasons"], ["outside-meter-range"])
        self.assertEqual(screen.interval(self.frame, 11)["reasons"], [])
        self.assertEqual(screen.interval(self.frame, 891)["reasons"], ["outside-meter-range"])
        for key, value, reason in (("active_limit_kw", 1900, "active_kw"),
                                   ("reactive_limit_kvar", 649, "reactive_kvar")):
            self.assertIn(reason, screen.interval(replace(self.frame, **{key: value}), 470)["reasons"])
        low = replace(self.frame, nominal_kv=8, line_milliohm=800, reactance_milliohm=800,
                      reactive_kvar=1800, limit_a=600)
        sample = screen.interval(low, 890)
        self.assertIn("voltage_mv", sample["reasons"])
        self.assertEqual(200000 - sample["max_current_ma"], sample["margin"]["current_ma"])
        self.assertIsNone(screen.bounds(replace(low, nominal_kv=1), 3600))

    def test_inference_has_a_deterministic_training_trace(self):
        self.assertEqual(model.train(), model.TRAINING)
        self.assertEqual(len(model.TRAINING), 64)
        self.assertEqual(model.MANIFEST["table_sha256"],
                         "0d7d6c252f578ad1f2086cd8f22c6f4c7687ccabd7106b60b92e79977cb8a754")
        pair, trace = model.infer(self.frame)
        self.assertEqual(pair, (1, 3))
        self.assertEqual(trace, {"distance_kwh": 20, "neighbor_kwh": [-60, -40, -40]})
        self.assertIsNone(model.infer(context.fixture(alternate=True))[0])

    def test_tree_is_repeatable_and_support_is_bounded(self):
        self.assertEqual(model.fit_tree(tuple(reversed(model.TRAINING))), model.TREE)
        self.assertEqual(sha(encode(model.TREE)), model.TREE_MANIFEST["tree_sha256"])
        self.assertNotEqual(model.TREE_MANIFEST["model"], model.MANIFEST["model"])
        for f in (self.frame, context.fixture(alternate=True), context.fixture(age_s=301)):
            shown = decision.review(f, advisor="tree")
            self.assertEqual(shown, decision.replay(f, decode(encode(shown))))
            self.assertEqual(shown["proposal"]["model"], model.manifest("tree"))
            if f == self.frame:
                trace = shown["proposal"]["trace"]
                self.assertLessEqual(len(trace["path"]), model.MAX_DEPTH)
                self.assertGreaterEqual(trace["support"], model.MIN_LEAF)
                self.assertLessEqual(trace["votes"], trace["support"])
            else:
                self.assertIsNone(shown["proposed"])
        with self.assertRaises(ValueError):
            model.infer(self.frame, "external")

    def test_scenario_holds_and_no_fallback_promotion(self):
        for frame in (context.fixture(age_s=301), context.fixture(profile="withdrawn"),
                      context.fixture(profile="manual"), context.fixture(profile="revoked"),
                      context.fixture(profile="unreconciled"),
                      replace(self.frame, readings_kwh=(400, 400, 50, 400))):
            result = decision.review(frame, advisor="neighbor")
            self.assertEqual(result["outcome"], "hold")
            self.assertTrue(result["reasons"])
            self.assertIsNone(result["reference"])
            self.assertEqual(result["alternatives"], [])
            self.assertFalse(result["operational_authority"])
        self.assertFalse(context.fixture(age_s=300).holds)
        for n in (-1, True, 86401, 1.0):
            with self.assertRaises(ValueError):
                context.fixture(age_s=n)
        unavailable = decision.review(self.frame, advisor="unavailable")
        self.assertEqual(unavailable["outcome"], "hold")
        self.assertIsNone(unavailable["proposed"])
        self.assertIsNotNone(unavailable["reference"])
        self.assertEqual(decision.review(context.fixture(alternate=True), advisor="unchanged")["reasons"],
                         ["no-feasible-pair"])

    def test_roles_and_operator_disposition(self):
        frame = context.fixture(profile="east-only")
        east = decision.nomination(frame, "east", {"east": 3}, via="hermes")
        west = decision.nomination(frame, "west", {"west": 1}, via="openclaw")
        r = decision.review(frame, requests=[east, west])
        self.assertEqual(r["outcome"], "rejected")
        self.assertIn("west-opt-out", r["reasons"])
        self.assertEqual(r["reference"]["west"], 3)
        note = decision.annotate(frame, r, "dismiss", expected=r["review_sha256"])
        self.assertEqual(note["review"], r)
        self.assertFalse(note["operational_authority"])
        with self.assertRaises(ValueError):
            decision.annotate(frame, r, "dismiss", expected="0" * 64)
        with self.assertRaises(ValueError):
            decision.annotate(frame, r, "approve", expected=r["review_sha256"])
        for requests in ([east], [west, east], [west, west], [east, east], [], [None]):
            with self.assertRaises(ValueError):
                decision.review(frame, requests=requests)

    def test_baseline_is_not_a_nomination_from_an_opted_out_site(self):
        frame = context.fixture(profile="east-only")
        east = decision.nomination(frame, "east", {"east": 1}, via="hermes")
        west = decision.nomination(frame, "west", {"west": 3}, via="openclaw")
        result = decision.review(frame, requests=[east, west])
        self.assertEqual(result["proposed"], result["reference"])
        self.assertEqual(result["proposed"]["vetoes"], [])
        self.assertEqual(result["outcome"], "rejected")
        self.assertEqual(result["reasons"], ["west-opt-out"])
        self.assertEqual(decision.replay(frame, result), result)
        planner = decision.nomination(frame, "planner", {"east": 1, "west": 3})
        self.assertEqual(decision.review(frame, requests=[planner])["outcome"], "review")

    def test_all_advisors_and_replay(self):
        expected = {"neighbor": "review", "coincident": "rejected", "unchanged": "rejected",
                    "unavailable": "hold", "retry": "review"}
        for advisor, status in expected.items():
            data = decision.review(self.frame, advisor=advisor)
            self.assertEqual(data["outcome"], status)
            self.assertEqual(encode(decision.replay(self.frame, decode(encode(data)))), encode(data))
            for key in ("operational_authority", "context", "alternatives", "proposal", "outcome"):
                wrong = deepcopy(data)
                wrong[key] = True
                wrong.pop("review_sha256")
                wrong["review_sha256"] = sha(encode(wrong))
                with self.assertRaises(ValueError):
                    decision.replay(self.frame, wrong)
            with self.assertRaises(ValueError):
                decision.replay(context.fixture(age_s=1), data)
        requested = decision.nomination(self.frame, "planner", {"east": 1, "west": 1})
        self.assertEqual(decision.review(self.frame, requests=[requested])["outcome"], "alternative")

    def test_customer_does_not_control_model_or_policy(self):
        data = self.frame.context()
        data["policy"]["sites"].clear()
        self.assertEqual(self.frame.context()["policy"]["sites"], ["east", "west"])
        valid = decision.nomination(self.frame, "planner", {"east": 1, "west": 3})
        for change in (dict(via="other"), dict(authenticated=0), dict(operational_authority=True),
                       dict(grant=True), dict(slots={"east": True, "west": 3}),
                       dict(slots={"east": 1, "west": 3.0}), dict(slots={"east": 5, "west": 1}),
                       dict(context_sha256="a" * 64), dict(inventory_sha256="a" * 64)):
            with self.assertRaises(ValueError):
                decision.review(self.frame, requests=[dict(valid, **change)])
        with self.assertRaises(ValueError):
            decision.review(context.fixture(profile="revoked"), requests=[valid])

    def test_actual_evidence_contract_and_event_key(self):
        for projects in (["rtdip", "sogno", "trolie"],
                         ["cds-customer-data", "power-grid-model", "trolie", "openstef"]):
            doc = study.template(projects)
            records = observations(doc)
            frame = context.freeze(doc, reversed(records))
            self.assertEqual(frame.source, "study-match")
            self.assertNotEqual(frame.context(), self.frame.context())
            key, data = events.pack(projects, records, study=doc)
            self.assertEqual(context.from_event(key, data), frame)
            with self.assertRaises(ValueError):
                context.from_event("0" * 64, data)
            with self.assertRaises(ValueError):
                context.freeze(doc, records[:-1])
            records[0]["result"] = {}
            with self.assertRaises(ValueError):
                context.freeze(doc, records)
        for missing in ("rtdip", "sogno", "trolie"):
            doc = study.template([k for k in ("rtdip", "sogno", "trolie") if k != missing])
            with self.assertRaises(ValueError):
                context.freeze(doc, observations(doc))

    def test_unseen_cases_never_reuse_a_training_shape(self):
        trained = {row[0] for row in model.TRAINING}
        self.assertTrue(all(model.features(f.readings_kwh) not in trained for f in evaluate.trials()))
        data = evaluate.benchmark()
        self.assertEqual(data["held_out"], 384)
        for summary in data["profiles"].values():
            for counts in summary["outcomes"].values():
                self.assertEqual(sum(counts.values()), summary["cases"])
                self.assertLessEqual(counts["matched"] + counts["feasible_other"],
                                     summary["with_feasible_pair"])
            for counts in summary["feasible_cases"].values():
                self.assertEqual(sum(counts.values()), summary["with_feasible_pair"])
            agreement = summary["agreement"]
            self.assertGreater(agreement["same_veto"], 0)
            self.assertLessEqual(agreement["same_veto"], agreement["same_pair"])
            self.assertEqual(agreement["same_abstention"], summary["outcomes"]["neighbor"]["abstained"])
            self.assertTrue(summary["outcomes"]["neighbor"]["abstained"])
            first = summary["outcomes"]["neighbor"]
            second = summary["outcomes"]["retry"]
            self.assertEqual(first["vetoed"], summary["revisions"])
            self.assertEqual(first["abstained"], second["abstained"])
            self.assertLessEqual(second["vetoed"], first["vetoed"])
            self.assertGreaterEqual(second["matched"], first["matched"])
