"""Coupled dispatch and synthetic AC feeder checks. Reference tests do not imply native execution."""
from copy import deepcopy
import io
import unittest
from unittest.mock import patch

from contingency import study as ac
from energy import deploy, entry, examples, feeder, model, report, study
from lfe.catalog import encode
from review.core import digest

IMAGE = "registry.example.invalid/worker@sha256:" + "d" * 64


def observations(base):
    # Feed analytic values into the independent replay boundary in this test.
    # A real numerical run uses the separate PGM worker.
    return feeder.verify(base, solver=lambda grid, plan: ac.reference(grid))


class Feeder(unittest.TestCase):
    def test_frozen_dispatch_and_single_circuit_loss(self):
        r = examples.example("compute")
        full = study.plan(r)
        f = full["feeder"]
        r.pop("feeder")
        plain = study.plan(r)
        self.assertIsNone(plain["feeder"])
        self.assertEqual(plain["selected"], full["selected"])
        self.assertNotEqual(plain["request_sha256"], full["request_sha256"])
        self.assertEqual((f["checked"], f["flagged"]), (18, 3))
        self.assertFalse(f["numerical_cross_check"])
        self.assertEqual(f["unevaluated_connected_indices"], [])
        left = f["rows"][0]
        self.assertEqual((left["meter_w"], left["meter_var"]), (24000000, 7800000))
        intact, first, second = left["cases"]
        self.assertEqual(intact["flags"], [])
        self.assertEqual(first["omitted"], 31)
        self.assertEqual(first["flags"], ["over-current-32"])
        self.assertEqual(first["lines"][0]["margin_ma"], -13735)
        self.assertGreater(first["line_loss_milliwatts"], intact["line_loss_milliwatts"])
        self.assertEqual(second["flags"], [])
        self.assertEqual(f["rows"][4]["status"], "islanded")
        self.assertEqual(f["rows"][4]["cases"], [])
        self.assertIn(["asset/pair.31", "to", "asset/pair.meter"], study.binding(full)["edges"])

    def test_unknown_out_of_domain_and_island_have_no_invented_result(self):
        r = examples.example("compute")
        r["feeder"]["meter_var"][0] = None
        r["feeder"]["pairs"] = 1
        r["feeder"]["meter_var"][4] = None
        a = study.plan(r)
        rows = a["feeder"]["rows"]
        self.assertEqual(rows[0]["status"], "missing-reactive")
        self.assertEqual(rows[1]["status"], "outside-fixture")
        self.assertEqual(rows[4]["status"], "islanded")
        self.assertEqual(a["feeder"]["unevaluated_connected_indices"], [0, 1, 2, 3, 6, 7])
        self.assertEqual(a["feeder"]["checked"], 0)
        with self.assertRaisesRegex(ValueError, "ac-check-window"):
            observations(a)
        for key, x in [("pairs", 0), ("pairs", True), ("pairs", 65), ("meter_var", [0]),
                       ("meter_var", [1.0] * 8), ("template", "unknown")]:
            with self.subTest(key=key, value=x), self.assertRaises(ValueError):
                model.validate(dict(r, feeder={**r["feeder"], key: x}))

    def test_signed_import_export_and_fractional_shares(self):
        r = examples.example("fleet")
        r["feeder"] = dict(template=feeder.TEMPLATE, pairs=3, meter_var=[-25_000] * 8)
        s = study.plan(r)
        value = observations(s)
        self.assertEqual(value, feeder.replay(value, digest(value)))
        directions = set()
        for row in value["measurements"]:
            a = s["selected"]["intervals"][row["index"]]["power_w"]
            w = a["import"] - a["export"]
            measured = row["values"]
            self.assertAlmostEqual(measured["41"]["p"] * 3, w)
            self.assertAlmostEqual(measured["41"]["q"] * 3, -25_000)
            self.assertGreater(measured["21"]["p"], measured["41"]["p"])
            directions.add(w < 0)
        self.assertEqual(directions, {False, True})
        self.assertIn("AC cross-check", report.table(value))
        with self.assertRaises(ValueError):
            report.intervals(value)

    def test_forged_native_records_and_nonconvergence(self):
        s = study.plan(examples.example("compute"))
        value = observations(s)
        with self.assertRaisesRegex(ValueError, "ac-receipt"):
            feeder.replay(value, "a"*64)
        for key, x in [("p_to", 1), ("i_from", None), ("q_from", False), ("loading", 0.99)]:
            changed = deepcopy(value)
            changed["measurements"][0]["values"]["31"][key] = x
            with self.assertRaises(ValueError):
                feeder.replay(changed, digest(changed), base=s)
        for bad in ([None] * 18, [], value["measurements"][::-1]):
            changed = dict(value, measurements=bad)
            with self.assertRaises(ValueError):
                feeder.replay(changed, digest(changed), base=s)

        def failed(grid, plan):
            raise ValueError("nonconvergence")

        with self.assertRaisesRegex(ValueError, "nonconvergence"):
            feeder.verify(s, solver=failed)

    def test_suspended_request_matches_clock_and_worker(self):
        r = examples.example("compute")
        now = examples.RECORDED + 777
        for engine in entry.ENGINES:
            bundle = deploy.render(IMAGE, "arm64", engine, r, now)
            approved = deploy.check_job(encode(bundle), IMAGE, "arm64", engine, r, now)
            self.assertTrue(approved["suspended"])
            self.assertEqual(approved["request_sha256"], digest(r))
            self.assertEqual(approved["as_of"], now)
            with self.assertRaises(ValueError):
                deploy.check_job(encode(bundle), IMAGE, "arm64", engine, r, now + 1)
            spec = bundle["items"][-1]["spec"]["template"]["spec"]
            with patch("builtins.open", return_value=io.BytesIO(encode(r))):
                args, loaded = entry.cluster_input(spec["containers"][0]["args"], "arm64", engine)
            self.assertEqual(r, loaded)
            self.assertEqual(args[0], entry.COMMAND[engine])
            self.assertEqual(args[-2:], ["--as-of", str(now)])
        for engine in ("pgm", "highs"):
            with self.assertRaises(ValueError):
                deploy.render(IMAGE, "arm64", engine, r, examples.EXPIRES)
