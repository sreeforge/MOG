import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from package import build


class LocalRunTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = Path(directory.name) / "mog.pyz"
        build(self.app)

    def invoke(self, *args, code=0):
        result = subprocess.run([sys.executable, "-I", str(self.app), "--json", *args],
                                cwd=self.app.parent, text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def test_reference(self):
        report = json.loads(self.invoke("--trace").stdout)
        off, on = report["schedules"]
        self.assertEqual((off["seconds"], on["seconds"]), (12, 6))
        self.assertEqual(on["completed"], [6, 4, 2])
        self.assertEqual(on["queue_history"][1], [8, 3, 0])
        self.assertEqual(on["modeled_joules"], 120)
        self.assertEqual(report["study"]["sha256"],
                         "ab01e48e28c829ad9d6a9e5b76744499cbf6509a5adc7234e2ce1e30e6523caa")

    def test_package_uses_fixed_zip_timestamps(self):
        with ZipFile(self.app) as archive:
            self.assertEqual({item.date_time for item in archive.infolist()},
                             {(1980, 1, 1, 0, 0, 0)})
        other = self.app.with_name("second.pyz")
        build(other)
        self.assertEqual(self.app.read_bytes(), other.read_bytes())

    def test_stranded(self):
        report = json.loads(self.invoke("--reserve", "200", "50", "50", code=2).stdout)
        for run in report["schedules"]:
            self.assertEqual(run["status"], "stalled")
            self.assertEqual(run["completed"][0], 0)
            self.assertEqual(sum(run["completed"]) + sum(run["queued"]), 12)

    def test_limit(self):
        run = json.loads(self.invoke("--ticks", "1", code=2).stdout)["schedules"][1]
        self.assertEqual(run["status"], "tick limit")
        self.assertEqual(run["queued"], [8, 3, 0])

    def test_invalid(self):
        for args in (["--jobs", "-1"], ["--ticks", "1001"], ["--watts", "1"],
                     ["--modes", "shared", "invalid", "offline"],
                     ["--disconnect", "0", "1001", "0"]):
            self.assertIn("error:", self.invoke(*args, code=2).stderr)

    def test_empty(self):
        run = json.loads(self.invoke("--jobs", "0").stdout)["schedules"][0]
        self.assertEqual(run["seconds"], 0)
        self.assertEqual(run["modeled_joules"], 0)
