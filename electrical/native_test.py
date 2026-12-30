"""Opt-in dependency test. Missing or incompatible libraries are test failures."""
from copy import deepcopy
import unittest

from .native import PINS, compare, qualify
from .radial import Withheld, fingerprint


class NativeAC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = qualify()

    def test_power_grid_model(self):
        result = self.result
        self.assertEqual(result["status"], "matched")
        self.assertTrue(result["native_import_verified"])
        self.assertTrue(result["negative_control"]["rejected"])
        self.assertEqual(result["packages"], PINS)
        self.assertEqual(set(result["cases"]), {"idle", "loaded"})
        idle = result["cases"]["idle"]["comparison"]["values"]
        loaded = result["cases"]["loaded"]["comparison"]["values"]
        self.assertLess(loaded["receiving_v"], idle["receiving_v"])
        self.assertGreater(loaded["line_loss_w"], idle["line_loss_w"])
        self.assertAlmostEqual(loaded["line_loss_w"], 15023.807918992, delta=0.02)
        self.assertFalse(result["telemetry"] or result["operational_authority"])

    def test_report_fingerprints(self):
        for case, row in self.result["cases"].items():
            for field in ("input", "native_output"):
                with self.subTest(case=case, field=field):
                    self.assertEqual(row[field + "_sha256"], fingerprint(row[field]))

    def test_reject_changed_receiving_voltage(self):
        output = deepcopy(self.result["cases"]["loaded"]["native_output"])
        receiving = next(node for node in output["data"]["node"] if node["id"] == 12)
        receiving["u"] += 1
        with self.assertRaisesRegex(Withheld, "^reference-mismatch$"):
            compare("loaded", output)

    def test_reject_changed_terminals_with_unchanged_loss(self):
        output = deepcopy(self.result["cases"]["loaded"]["native_output"])
        line, = output["data"]["line"]
        line["p_from"] += 100
        line["p_to"] -= 100
        with self.assertRaisesRegex(Withheld, "^terminal-mismatch$"):
            compare("loaded", output)
