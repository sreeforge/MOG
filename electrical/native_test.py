"""Opt-in dependency test. Missing or incompatible libraries are test failures."""
import unittest

from .native import PINS, qualify


class NativeAC(unittest.TestCase):
    def test_power_grid_model(self):
        result = qualify()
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
