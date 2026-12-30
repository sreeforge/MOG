"""Fixed emulator steps carry interval energy only with complete time and unit coverage."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
import unittest

from capacity import study
from exchange import convert, hyphae

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = (ROOT / "examples/hyphae-series.json").read_bytes()


def series(data):
    return json.loads(convert("hyphae-series", study.encoded(data)))


class EmulatorSeries(unittest.TestCase):
    def setUp(self):
        self.run_data = json.loads(EXAMPLE)
        self.samples = self.run_data["samples"]

    def test_complete_series_and_fingerprint(self):
        report = series(self.run_data)
        self.assertEqual(report["revision"], "mog.emulator-series/v1")
        self.assertEqual(report["freshness"], "unknown")
        self.assertEqual(report["mode"], "synthetic")
        for key in ("telemetry", "operational_authority", "native_import_verified"):
            self.assertIs(report[key], False)
        result = report["series"]
        self.assertIsNone(result["utc_offset"])
        self.assertEqual((result["unit_count"], result["sample_count"]), (2, 2))
        self.assertEqual((result["demand_wh"], result["pv_wh"]), (293.875, 325))
        self.assertEqual(result["units"], [
            {"id": "A", "demand_wh": 200, "pv_wh": 112.5, "final_rsoc_percent": 75},
            {"id": "B", "demand_wh": 93.875, "pv_wh": 212.5, "final_rsoc_percent": 37.5}])
        snapshots = [hyphae.emulator(row)["snapshot"] for row in self.samples]
        self.assertEqual(result["snapshots_sha256"], study.digest(snapshots))
        self.assertEqual(report["series_sha256"], study.digest(result))
        self.samples[0]["A"]["oesunit"]["sn"] = "ignored"
        self.samples[1] = dict(reversed(list(self.samples[1].items())))
        self.assertEqual(series(self.run_data), report)
        self.samples[0]["A"]["emu"]["rsoc"] += 1
        changed = series(self.run_data)
        self.assertEqual(changed["series"]["demand_wh"], result["demand_wh"])
        self.assertNotEqual(changed["series_sha256"], report["series_sha256"])

    def test_missing_reordered_and_duplicate_steps(self):
        a, b = self.samples
        for samples in ([a], [b, a], [b, b], [a, a], [], None, [a, None], [a, b, b]):
            with self.subTest(samples=samples), self.assertRaises(study.Invalid):
                series(dict(self.run_data, samples=samples))
        for unit in b.values():
            unit["time"] = "2030/01/15-17:00:01"
        with self.assertRaisesRegex(study.Invalid, "nonconsecutive-step"):
            series(self.run_data)

    def test_unit_identity_is_stable_across_steps(self):
        row = self.samples[1]
        moved = row.pop("B")
        with self.assertRaisesRegex(study.Invalid, "changed-unit-set"):
            series(self.run_data)
        moved["oesunit"]["id"] = "C"
        row["C"] = moved
        with self.assertRaisesRegex(study.Invalid, "changed-unit-set"):
            series(self.run_data)

    def test_step_bounds_and_invalid_fields(self):
        for value in (0, True, 900.0, -1, 3601, "900", {}):
            with self.subTest(value=value), self.assertRaisesRegex(study.Invalid, "invalid-step"):
                series(dict(self.run_data, step_seconds=value))
        for bad in (dict(self.run_data, extra=True), dict(self.run_data, start_local=None),
                    dict(self.run_data, end_local="2030/01/15-17:01:00"),
                    dict(self.run_data, samples=self.samples * 145), [], {}):
            with self.assertRaises(study.Invalid):
                series(bad)

    def test_midnight_and_leap_day(self):
        start = datetime(2032, 2, 28, 23, 59, 59)
        label = "%Y/%m/%d-%H:%M:%S"
        for step, row in enumerate(self.samples, 1):
            for unit in row.values():
                unit["time"] = (start + timedelta(seconds=step)).strftime(label)
        report = series(dict(self.run_data, step_seconds=1, start_local=start.strftime(label),
                             end_local="2032/02/29-00:00:01"))
        self.assertAlmostEqual(report["series"]["pv_wh"], 1300 / 3600)

    def test_cli_success_and_withheld_output(self):
        cmd = [sys.executable, "-B", "-S", "-m", "exchange", "hyphae-series"]
        good = subprocess.run(cmd, input=EXAMPLE, cwd=ROOT, capture_output=True, check=True)
        self.assertEqual(json.loads(good.stdout), series(self.run_data))
        del self.samples[1]["B"]["emu"]["rsoc"]
        bad = subprocess.run(cmd, input=study.encoded(self.run_data), cwd=ROOT, capture_output=True)
        self.assertEqual((bad.returncode, bad.stdout, bad.stderr),
                         (2, b"", b"Withheld invalid-reading\n"))
