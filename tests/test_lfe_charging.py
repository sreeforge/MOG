"""Charging studies use test-only wire records. No equipment or external data."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lfe import charging, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import observations


def stream(doc):
    return BytesIO(b"".join(encode(r) + b"\n" for r in observations(doc)))


class ChargingTests(unittest.TestCase):
    def test_charging_crosses_the_hourly_limit(self):
        doc = study.template(["all"])
        original = deepcopy(doc)
        trial = charging.Charging(doc, observations(doc), 120)
        self.assertEqual(doc, original)
        self.assertEqual(trial.case["projects"], sorted(charging.CONSUMERS))
        self.assertEqual(trial.case["parameters"]["readings_kwh"], [474, 504, 534, 504])
        report = trial.compare(observations(trial.case))
        self.assertEqual(report.pop("charging_sha256"), sha(encode(report)))
        self.assertFalse(report["operational_authority"])
        self.assertFalse(report["authenticated"])
        self.assertEqual(report["charging_sources"], ["citrineos", "everest", "geisa"])
        self.assertEqual(report["added_energy_kwh"], 216)
        self.assertEqual(report["sessions_per_phase"], 40)
        self.assertEqual(report["added_energy_charge_eur"], 27)
        self.assertEqual(report["base"]["current_margin_a"], 8.108)
        self.assertEqual(report["loaded"]["current_margin_a"], -3.99)
        self.assertFalse(report["base_above_limit"])
        self.assertTrue(report["loaded_above_limit"])
        self.assertEqual(report["line_loss_change_w"], 3424.431)

    def test_small_selection_alternate_meter_power_no_rate_or_limit(self):
        doc = study.template(["rtdip", "citrineos", "sogno"], alternate=True)
        trial = charging.Charging(doc, observations(doc), 24)
        report = trial.compare(observations(trial.case))
        self.assertEqual(report["session_power_w"], 1500)
        self.assertEqual(report["loaded_readings_kwh"], [609, 509, 669, 549])
        self.assertEqual(report["added_energy_kwh"], 36)
        self.assertNotIn("current_limit_a", report)
        self.assertNotIn("added_energy_charge_eur", report)
        self.assertNotIn("TROLIE", charging.markdown(report))

    def test_missing_changed_or_out_of_range(self):
        names = ["cds-customer-data", "citrineos", "arras"]
        for key in names:
            doc = study.template([k for k in names if k != key])
            with self.assertRaises(ValueError):
                charging.Charging(doc, observations(doc), 120)
        doc = study.template(names)
        rows = observations(doc)
        for count, reason in ((False, "balanced-session-count"), (-3, "balanced-session-count"),
                              (0, "balanced-session-count"), (100, "balanced-session-count"),
                              (9, "fractional-quarter-kwh"), (1200, "charging-outside-meter-range")):
            with self.assertRaisesRegex(ValueError, reason):
                charging.Charging(doc, rows, count)
        trial = charging.Charging(doc, rows, 120)
        other = charging.Charging(doc, rows, 60)
        for bad in (rows, observations(other.case), observations(trial.case)[:-1]):
            with self.assertRaises(ValueError):
                trial.compare(bad)
        next(r for r in rows if r["project"] == "citrineos")["result"]["constant_hour_kwh"] += 1
        with self.assertRaises(ValueError):
            charging.Charging(doc, rows, 120)

    def test_cli_two_separate_runs(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "base.json"
            output = Path(tmp) / "loaded.jsonl"
            doc = study.template(["cds-customer-data", "power-grid-model", "geisa", "citrineos", "urpx", "trolie"])
            source.write_bytes(encode(doc))

            def review(*args):
                opts = ["charging", "--study", str(source), "--sessions", "120", *args]
                return run(arguments().parse_args(opts), stream(doc))

            case = review("--plan")
            self.assertNotIn("charge_ma", case["parameters"])
            with self.assertRaisesRegex(ValueError, "plan-produces-study-only"):
                review("--plan", "--format", "markdown")
            output.write_bytes(stream(case).getvalue())
            expected = review("--after", str(output))
            self.assertEqual(expected["loaded_study_sha256"], sha(encode(case)))
            text = review("--after", str(output), "--format", "markdown")
            self.assertIn("27.000 EUR", text)
            self.assertIn("123.990", text)
            self.assertNotIn(tmp, text)
            output.write_bytes(stream(doc).getvalue())
            with self.assertRaises(ValueError):
                review("--after", str(output))


if __name__ == "__main__":
    unittest.main()
