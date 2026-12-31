"""A power match and a message acknowledgement cannot establish delivery."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lfe import flexibility, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import observations

NAMES = ["shapeshifter", "geisa", "openleadr", "hyphae", "operatorfabric", "urpx", "everest", "citrineos"]


class FlexibilityTests(unittest.TestCase):
    def test_window_uses_verified_power_and_does_not_prorate_shorter_or_longer_series(self):
        doc = study.template(NAMES)
        report = flexibility.compare(doc, observations(doc)[::-1])
        self.assertEqual(report["constant_power_energy_wh"], 900)
        self.assertEqual(report["measured_power_w"], dict(citrineos=1800, geisa=1800, everest=1800))
        self.assertTrue(report["magnitude_in_range"])
        self.assertNotIn("demand_plus_charge_minus_pv_wh", report["emulator"])
        self.assertFalse(report["emulator"]["equal_duration"])
        self.assertTrue(report["reminder"]["covers_duration"])
        self.assertTrue(report["independent_event"]["acknowledged"])
        self.assertEqual(report["independent_event"]["qualifying_events"], 0)
        self.assertFalse(report["delivery_verified"] or report["transaction_matched"] or report["operational_authority"])
        digest = report.pop("report_sha256")
        self.assertEqual(digest, sha(encode(report)))

    def test_matching_duration_cli_and_cancellation(self):
        doc = study.template(NAMES, alternate=True)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "case"
            path.write_bytes(encode(doc))
            args = arguments().parse_args(["flexibility", "--study", str(path)])
            data = io.BytesIO(b"".join(encode(r) + b"\n" for r in observations(doc)))
            result = run(args, data)
        self.assertEqual(result["constant_power_energy_wh"], 2250)
        self.assertEqual(result["flat_price"]["modeled_eur"], 0.28125)
        self.assertEqual(result["emulator"]["demand_plus_charge_minus_pv_wh"], 1875)
        self.assertFalse(result["reminder"]["covers_duration"])
        self.assertEqual(result["independent_event"]["status"], "cancelled")
        self.assertEqual(result["independent_event"]["opt_type"], "optOut")

    def test_one_meter_minimum_and_last_possible_period(self):
        for meter in ("geisa", "everest", "citrineos"):
            doc = study.template([meter, "shapeshifter"])
            doc["parameters"].update(charge_ma=375, first_isp=96, isp_count=1)
            result = flexibility.compare(doc, observations(doc))
            self.assertEqual(result["first_isp"], result["last_isp"])
            self.assertEqual(result["constant_power_energy_wh"], 22.5)
            self.assertFalse(result["magnitude_in_range"])
            self.assertNotIn("independent_event", result)

    def test_missing_and_inconsistent_evidence(self):
        for name in ("shapeshifter", "geisa"):
            doc = study.template([name])
            with self.assertRaises(ValueError):
                flexibility.compare(doc, observations(doc))
        doc = study.template(NAMES)
        rows = observations(doc)
        event = next(item for item in rows if item["project"] == "openleadr")
        event["result"]["status"] = "active"
        del event["record_sha256"]
        event["record_sha256"] = sha(encode(event))
        with self.assertRaises(ValueError):
            flexibility.compare(doc, rows)


if __name__ == "__main__":
    unittest.main()
