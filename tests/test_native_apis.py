"""Exercise the roster and Java acceptance criteria without launching services."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from capacity.study import Invalid, digest, encoded
from exchange import convert, native_apis as lab

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = (ROOT / "examples/hyphae-inventory.json").read_bytes()


def inventory(data):
    return json.loads(convert("hyphae-inventory", encoded(data)))


class Roster(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(EXAMPLE)

    def test_roster_only_adds_coverage(self):
        direct = json.loads(convert("hyphae-web", encoded(self.data["records"])))
        self.data["unit_ids"].reverse()
        self.assertEqual(inventory(self.data), dict(direct, roster_matched=True))
        result = subprocess.run([sys.executable, "-B", "-S", "-m", "exchange", "hyphae-inventory"],
                                cwd=ROOT, input=EXAMPLE, capture_output=True, timeout=10)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(json.loads(result.stdout), inventory(self.data))
        self.assertEqual(direct["freshness"], "unknown")
        self.assertFalse(direct["operational_authority"])

    def test_invalid_roster(self):
        for ids in ([], None, "AB", ["A", "B", "A"], ["A", "NA"], ["A", True],
                    ["A"], ["A", "B", "C"], ["A", "a"], [str(i) for i in range(257)]):
            with self.subTest(ids=ids), self.assertRaises(Invalid):
                inventory(dict(self.data, unit_ids=ids))

    def test_missing_and_extra_records(self):
        for records in ({}, None, {"A": self.data["records"]["A"]},
                        dict(self.data["records"], C={})):
            with self.assertRaisesRegex(Invalid, "roster-mismatch"):
                inventory(dict(self.data, records=records))
        for doc in ([], {"records": {}}, dict(self.data, unexpected=1)):
            with self.assertRaisesRegex(Invalid, "invalid-inventory-fields"):
                inventory(doc)

    def test_scope_and_identity_must_match(self):
        for key in ("community_id", "cluster_id"):
            with self.assertRaisesRegex(Invalid, "unexpected-scope"):
                inventory(dict(self.data, **{key: "adjacent"}))
        self.data["records"]["B"]["oesunit"]["id"] = "A"
        with self.assertRaisesRegex(Invalid, "unit-mismatch"):
            inventory(self.data)


class JavaServices(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(EXAMPLE)
        complete = self.fixture["records"]
        self.events = dict(java=lab.JAVA_VERSION, members=["A", "B"], cold={},
                           complete=deepcopy(complete), replayed=deepcopy(complete),
                           partial={"A": complete["A"]}, incomplete=deepcopy(complete),
                           recovered=deepcopy(complete))
        self.events["incomplete"]["B"]["apis"].clear()
        self.events["recovered"]["B"]["apis"]["remaining_capacity_wh"] = 500
        self.events["recovered"]["B"]["battery"]["rsoc"] = 50

    def test_complete_replayed_and_recovered_have_unknown_freshness(self):
        result = lab.inspect_result(self.events, self.fixture)
        self.assertEqual(result["freshness"], "unknown")
        self.assertEqual([result[k] for k in ("complete_wh", "cache_replay_wh", "recovered_wh")],
                         [1125, 1125, 1250])
        self.assertEqual(result["rejected_inventories"], 3)

    def test_invalid_observations(self):
        for key, value in (("java", "other"), ("members", ["A"]), ("cold", self.events["complete"]),
                           ("partial", {}), ("replayed", {}), ("incomplete", self.events["complete"]),
                           ("recovered", self.events["replayed"])):
            with self.subTest(key=key), self.assertRaises(lab.Withheld):
                lab.inspect_result(dict(self.events, **{key: value}), self.fixture)

    def test_recomputed_digest_does_not_hide_bad_extrema(self):
        def altered(name, raw):
            result = json.loads(convert(name, raw))
            result["snapshot"]["max_rsoc_percent"] = 99
            result["snapshot_sha256"] = digest(result["snapshot"])
            return encoded(result)

        with patch.object(lab, "convert", side_effect=altered), self.assertRaisesRegex(
                lab.Withheld, "reading-mismatch"):
            lab.inspect_result(self.events, self.fixture)

    def test_missing_or_changed_input_prevents_execution(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(lab.subprocess, "run") as run:
            root = Path(directory).resolve()
            with patch.object(lab, "INPUTS", root), self.assertRaisesRegex(
                    lab.Withheld, "incomplete-input"):
                lab.run_java(root, {})
            (root / "lib").mkdir()
            for i in range(lab.GROUPS["lib"][0]):
                (root / "lib" / f"{i}.jar").write_bytes(b"changed")
            with self.assertRaisesRegex(lab.Withheld, "input-mismatch"):
                lab.checked_files(root, "lib")
            run.assert_not_called()

    def test_require_isolated_guest(self):
        for flags, interfaces in ((0, ["lo"]), (lab.os.ST_RDONLY, ["lo", "eth0"])):
            with patch.object(sys, "platform", "linux"), patch.object(lab.os, "geteuid",
                    return_value=65532), patch.object(lab.os, "statvfs") as fs, patch.object(
                    lab.os, "listdir", return_value=interfaces), patch.object(lab, "run_java") as run:
                fs.return_value.f_flag = flags
                with self.assertRaisesRegex(lab.Withheld, "disconnected-read-only"):
                    lab.qualify()
                run.assert_not_called()

    def test_require_full_flag_and_withhold_errors(self):
        for args in ([], ["--run"]):
            command = [sys.executable, "-B", "-S", "-m", lab.__name__, *args]
            proc = subprocess.run(command, capture_output=True, cwd=ROOT, timeout=10)
            self.assertEqual((proc.returncode, proc.stdout), (2, b""))
            self.assertIn(b"usage:", proc.stderr)
        with patch.object(sys, "argv", ["lab", "--run-disposable-lab"]), redirect_stdout(
                io.StringIO()) as out, patch.object(lab, "qualify", side_effect=RuntimeError("details")):
            self.assertEqual(lab.main(), 2)
        self.assertEqual(json.loads(out.getvalue()), {"status": "withheld",
                                                     "native_services_tested": False,
                                                     "reason": "RuntimeError"})
