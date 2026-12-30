"""Offline interchange examples use only invented data."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from capacity import study
from electrical.radial import CASES, pgm_input
from exchange import MAX_BYTES, catalog, convert, hyphae

ROOT = Path(__file__).resolve().parents[1]
WEB = "hyphae-web"
EMU = "hyphae-emulator"


def example(name):
    return (ROOT / "examples" / (name + ".json")).read_bytes()


def cli(*args, raw=b""):
    return subprocess.run([sys.executable, "-B", "-S", "-m", "exchange", *args],
                          cwd=ROOT, input=raw, capture_output=True, timeout=10)


class Hyphae(unittest.TestCase):
    def read(self, name):
        result = cli(name, raw=example(name))
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(result.stdout, convert(name, example(name)))
        report = json.loads(result.stdout)
        self.assertEqual(report["revision"], "mog.storage-snapshot/v1")
        self.assertEqual(report["mode"], "synthetic")
        self.assertEqual(report["freshness"], "unknown")
        for flag in ("operational_authority", "telemetry", "native_import_verified"):
            self.assertIs(report[flag], False)
        snapshot = report["snapshot"]
        self.assertEqual(report["snapshot_sha256"], study.digest(snapshot))
        self.assertEqual(snapshot["unit_count"], 2)
        self.assertEqual([row["id"] for row in snapshot["units"]], ["A", "B"])
        self.assertEqual((snapshot["min_rsoc_percent"], snapshot["max_rsoc_percent"]), (37.5, 75))
        return snapshot

    def test_web_energy_only(self):
        data = self.read(WEB)
        self.assertEqual(data["profile"], "hyphae.apis-web/v1")
        self.assertEqual((data["community_id"], data["cluster_id"]), ("harbor", "demo"))
        self.assertEqual(data["remaining_wh"], 1125)
        self.assertEqual(data["units"][1], {"id": "B", "rsoc_percent": 37.5, "remaining_wh": 375})
        self.assertNotIn("demand_w", data)

    def test_emulator_power_only(self):
        data = self.read(EMU)
        self.assertEqual(data["profile"], "hyphae.apis-emulator/v1")
        self.assertEqual(data["local_time"], "2030/01/15-17:00:00")
        self.assertIsNone(data["utc_offset"])
        self.assertEqual((data["demand_w"], data["pv_w"], data["demand_minus_pv_w"]),
                         (575.5, 700, -124.5))
        self.assertNotIn("remaining_wh", data)

    def test_projection_ignores_metadata_and_order(self):
        for name in (EMU, WEB):
            raw = example(name)
            doc = dict(reversed(list(json.loads(raw).items())))
            doc["A"]["oesunit"].update(sn="ignored", display="ignored", ip="ignored")
            doc["A"]["dcdc"] = {"status": "ignored"}
            if name == WEB:
                doc["A"]["apis"]["operation_mode"] = {"effective": "ignored"}
            self.assertEqual(convert(name, json.dumps(doc).encode()), convert(name, raw))

    def test_legacy_emu_fields_on_web_data_do_not_bypass_scope(self):
        doc = json.loads(example(WEB))
        for key, sample in json.loads(example(EMU)).items():
            doc[key].update(emu=sample["emu"], time=sample["time"])
        self.assertEqual(convert(WEB, study.encoded(doc)), convert(WEB, example(WEB)))
        doc["B"]["oesunit"]["clusterId"] = "elsewhere"
        for name in (WEB, EMU):
            with self.assertRaises(study.Invalid):
                convert(name, study.encoded(doc))

    def test_empty_or_incomplete_file_withholds_every_unit(self):
        for name in (EMU, WEB):
            doc = json.loads(example(name))
            for value in ([], {}, None, {"A": doc["A"], "B": None}, {"A": True},
                          {"A": doc["B"]}, {"A": {"oesunit": {"id": "A"}}}):
                with self.subTest(name=name, value=value), self.assertRaises(study.Invalid):
                    convert(name, study.encoded(value))
        for name, wrong in ((WEB, EMU), (EMU, WEB)):
            with self.assertRaises(study.Invalid):
                convert(name, example(wrong))

    def test_invalid_readings(self):
        for name, group, field, bad in (
                (WEB, "apis", "remaining_capacity_wh", (1.5, -1, True, "1", 2**31, None)),
                (WEB, "battery", "rsoc", (-1, 0, 100.1, False, "0")),
                (EMU, "emu", "rsoc", (-1, 101, [], True)),
                (EMU, "emu", "ups_output_power", (-1, -0.1, None, True, "200")),
                (EMU, "emu", "pvc_charge_power", (-1, 2**31, {}, False))):
            doc = json.loads(example(name))
            for value in bad:
                doc["B"][group][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(study.Invalid):
                    convert(name, study.encoded(doc))

    def test_zero_and_full_charge(self):
        doc = json.loads(example(WEB))
        doc["A"]["battery"]["rsoc"] = 100
        doc["B"]["battery"]["rsoc"] = doc["B"]["apis"]["remaining_capacity_wh"] = 0
        result = json.loads(convert(WEB, study.encoded(doc)))["snapshot"]
        self.assertEqual((result["min_rsoc_percent"], result["max_rsoc_percent"]), (0, 100))
        self.assertEqual(result["remaining_wh"], 750)

    def test_identity_and_scope(self):
        doc = json.loads(example(WEB))
        for field, value in (("id", "A"), ("id", 1), ("clusterId", "elsewhere"),
                             ("communityId", "NA"), ("clusterId", None), ("communityId", "")):
            changed = deepcopy(doc)
            changed["B"]["oesunit"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(study.Invalid):
                convert(WEB, study.encoded(changed))
        for uid in ("", "a b", "a" * 65, "x\ny", "NA"):
            doc["A"]["oesunit"]["id"] = uid
            with self.assertRaises(study.Invalid):
                convert(WEB, study.encoded({uid: doc["A"]}))

    def test_ambiguous_or_bad_time(self):
        doc = json.loads(example(EMU))
        for value in ("2030/01/15-17:00:01", "2030/02/29-12:00:00", "2030-01-15", None):
            doc["B"]["time"] = value
            with self.subTest(time=value), self.assertRaises(study.Invalid):
                convert(EMU, study.encoded(doc))

    def test_input_limits(self):
        row = json.loads(example(EMU))["A"]
        doc = {}
        for i in range(hyphae.MAX_UNITS):
            doc[str(i)] = dict(row, oesunit={"id": str(i)})
        self.assertEqual(json.loads(convert(EMU, study.encoded(doc)))["snapshot"]["unit_count"],
                         hyphae.MAX_UNITS)
        doc["A"] = row
        with self.assertRaisesRegex(study.Invalid, "unit-count"):
            convert(EMU, study.encoded(doc))
        for value in (b"", b"\xff", b"{}{}", b"[" * 3000, b'{"x":0,"x":1}', b" " * (MAX_BYTES + 1)):
            with self.assertRaises(study.Invalid):
                convert(WEB, value)
        for token in (b"NaN", b"Infinity", b"-Infinity", b"1e1000"):
            with self.assertRaisesRegex(study.Invalid, "nonfinite"):
                convert(WEB, example(WEB).replace(b"375", token))
        with self.assertRaisesRegex(study.Invalid, "duplicate-field"):
            convert(WEB, example(WEB).replace(b'"rsoc": 75', b'"rsoc": 10, "rsoc": 75'))

    def test_cli_failure_no_partial_snapshot_or_raw_record(self):
        doc = json.loads(example(WEB))
        doc["B"]["battery"]["rsoc"] = "do-not-echo"
        result = cli(WEB, raw=study.encoded(doc))
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2, b"", b"Withheld invalid-reading\n"))


class Catalog(unittest.TestCase):
    def test_list_and_selection(self):
        result = cli("list")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), catalog())
        self.assertEqual(catalog()[EMU]["project"], "Hyphae")
        self.assertEqual(catalog()["power-grid-model"]["direction"], "export")
        for args in (("unknown",), (WEB, example(WEB), "extra"),
                     ("power-grid-model", None, "other"), ("power-grid-model", b"{}", "idle")):
            with self.assertRaises(study.Invalid):
                convert(*args)

    def test_pgm_cases_match_worker(self):
        for case in CASES:
            result = cli("power-grid-model", case)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout, study.encoded(pgm_input(case)) + b"\n")

    def test_csv_replays_each_metric(self):
        for scenario in study.SCENARIOS:
            report = study.calculate(study.defaults(scenario))
            for metric in catalog()["flexmeasures"]["choices"]:
                data = convert("flexmeasures", study.encoded(report), metric)
                self.assertEqual(data, study.flex_csv(report, metric))
        raw = study.encoded(report)
        result = cli("flexmeasures", "demand_kw", raw=raw)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, study.flex_csv(report, "demand_kw"))
        report["result"]["demand_kw"] += 1
        for invalid in (study.encoded(report), b"{}", b"[]", example(WEB)):
            with self.assertRaises(study.Invalid):
                convert("flexmeasures", invalid, "demand_kw")
