"""Offline checks for the simulator test harness. No external APIS import."""
from datetime import datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from capacity.study import digest, encoded
from exchange import native_hyphae as lab


class HyphaeLab(unittest.TestCase):
    def test_host_and_version_checks_precede_staging(self):
        with patch.object(lab, "workspace") as stage:
            with patch.object(lab.sys, "platform", "darwin"):
                with self.assertRaisesRegex(lab.Withheld, "non-root-linux-required"):
                    lab.qualify(Path("unused"))
            with patch.object(lab.sys, "platform", "linux"), patch.object(
                    lab.os, "geteuid", return_value=65532), patch.object(
                    lab.importlib.metadata, "version", return_value="different"):
                with self.assertRaisesRegex(lab.Withheld, "package-version"):
                    lab.qualify(Path("unused"))
            stage.assert_not_called()

    def test_unreviewed_source_never_staged(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            source = root / "source"
            source.mkdir()
            first = next(iter(lab.FILES))
            (source / first).write_bytes(b"unreviewed")
            with self.assertRaisesRegex(lab.Withheld, "source-mismatch"):
                lab.stage(source, root / "work")
            self.assertFalse((root / "work").exists())

    def test_reference_includes_each_unit_and_time(self):
        # Last interval starts with both batteries at 50%. Two different loads
        # receive the same PV input, so each unit must have its own final charge.
        rows = [{"id": "E001", "demand_w": 550, "pv_w": 1150, "rsoc_percent": 51.94},
                {"id": "E002", "demand_w": 150, "pv_w": 1150, "rsoc_percent": 54.31}]
        data = {"units": rows, "unit_count": 2, "local_time": "2020/01/01-02:00:00",
                "demand_w": 700, "pv_w": 2300, "demand_minus_pv_w": -1600,
                "min_rsoc_percent": 51.94, "max_rsoc_percent": 54.31}

        def compare():
            lab.check_step(data, 7, [Decimal("50"), Decimal("50")])

        compare()
        data["demand_minus_pv_w"] = 1600
        with self.assertRaisesRegex(lab.Withheld, "native-total-mismatch"):
            compare()
        data["demand_minus_pv_w"] = -1600
        rows[0]["demand_w"] += 1
        rows[1]["demand_w"] -= 1
        with self.assertRaisesRegex(lab.Withheld, "native-unit-mismatch"):
            compare()
        data["local_time"] = "2020/01/01-01:45:00"
        with self.assertRaisesRegex(lab.Withheld, "time-or-count"):
            compare()

    def test_rejects_incorrect_series_even_with_a_matching_digest(self):
        samples = []
        for tick in range(1, 9):
            end = datetime(2020, 1, 1) + timedelta(minutes=15 * tick)
            samples.append({uid: {"oesunit": {"id": uid}, "time": end.strftime("%Y/%m/%d-%H:%M:%S"),
                                  "emu": {"rsoc": charge, "ups_output_power": demand,
                                          "pvc_charge_power": 625}}
                            for uid, charge, demand in (("E001", 51, 375), ("E002", 54, 325))})
        snapshots = [lab.snapshot(encoded(sample)) for sample in samples]
        totals = {"demand": 1400, "pv": 2500}
        lab.check_series(samples, snapshots, totals)
        convert = lab.convert

        def altered(name, raw):
            report = json.loads(convert(name, raw))
            series = report["series"]
            target = series["units"][0] if field in ("id", "final_rsoc_percent") else series
            target[field] = value
            report["series_sha256"] = digest(series)
            return encoded(report)

        for field, value, error in (("id", "E003", "final-unit-mismatch"),
                                    ("final_rsoc_percent", 50, "final-unit-mismatch"),
                                    ("step_seconds", 450, "series-mismatch")):
            with self.subTest(field=field), patch.object(lab, "convert", side_effect=altered):
                with self.assertRaisesRegex(lab.Withheld, error):
                    lab.check_series(samples, snapshots, totals)

    def test_control_replays_unmodified_last_step_first(self):
        doc = {key: {"oesunit": {"id": key}, "time": "2020/01/01-02:00:00",
                     "emu": {"rsoc": charge, "ups_output_power": demand,
                             "pvc_charge_power": 1150}}
               for key, charge, demand in (("E001", 51.94, 550), ("E002", 54.31, 150))}
        previous = [Decimal("50"), Decimal("50")]
        lab.negative_controls(encoded(doc), previous)
        self.assertEqual(previous, [Decimal("50"), Decimal("50")])
        with self.assertRaisesRegex(lab.Withheld, "native-unit-mismatch"):
            lab.negative_controls(encoded(doc), [Decimal("49"), Decimal("50")])
