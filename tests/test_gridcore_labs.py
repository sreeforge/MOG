"""Offline guards for independent serving and qualification artifacts."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from gridcore import image, lab_entry, lab_image
from lfe.catalog import ROOT, decode


class Disposable(unittest.TestCase):
    def test_lab_assets_never_in_serving_profile(self):
        self.assertNotIn("gridcore/lab_entry.py", image.FILES)
        self.assertEqual(set(lab_image.EXTRA), set(lab_entry.LABS))
        for profile, extras in lab_image.EXTRA.items():
            self.assertFalse(extras.intersection(image.FILES))
            self.assertTrue(all((ROOT / p).is_file() for p in extras))
            for arch in ("arm64", "amd64"):
                inputs = lab_image.inputs(arch, profile)
                self.assertEqual("postgres" in inputs["bases"], profile == "postgres")
                self.assertEqual(any("jdk" in n for n in inputs["artifacts"]), profile == "kafka")
                self.assertEqual("confluent-kafka-2.16.2" in inputs["artifacts"], profile == "kafka")
                self.assertEqual("psycopg-3.3.11" in inputs["artifacts"], profile == "postgres")
                self.assertEqual(inputs["tests"], list(lab_entry.LABS[profile]))
        with self.assertRaises(ValueError):
            lab_image.inputs("amd64", "serve")

    def test_explicit_lab_and_guest_boundaries(self):
        stream = io.StringIO()
        with patch.object(lab_entry, "run") as run, patch("lfe.worker.preflight") as gate, \
                contextlib.redirect_stdout(stream):
            gate.side_effect = ValueError("private-path")
            self.assertEqual(lab_entry.main(["transport", "version"]), 0)
            self.assertEqual(decode(stream.getvalue().encode())["status"], "disabled")
            for args in [[], ["kafka", "kafka"], ["postgres", "transport", "--run-disposable-lab"],
                         ["transport", "transport", "--run-disposable-lab", "--extra"]]:
                self.assertEqual(lab_entry.main(args), 2)
            gate.assert_not_called()
            with patch.object(lab_entry.os, "umask"):
                self.assertEqual(lab_entry.main(["postgres", "replication", "--run-disposable-lab"]), 2)
            gate.assert_called_once()
            run.assert_not_called()
            self.assertNotIn("private-path", stream.getvalue())

    def test_commands_do_not_fetch_or_overwrite(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            out = root / "reserved"
            for tool, parameters in [("gridcore.image", ["--backend", "sqlite"]),
                                     ("gridcore.lab_image", ["--profile", "postgres"])]:
                command = [sys.executable, "-B", "-S", "-m", tool]
                base = ["--arch", "arm64", *parameters]
                raw = subprocess.run([*command, "inputs", *base], capture_output=True, check=True)
                self.assertTrue(decode(raw.stdout))
                for new in [True, False]:
                    target = root / "fresh" if new else out
                    if not new:
                        target.write_bytes(b"preserve")
                    args = ["--archive", str(target), "--cache", str(root)]
                    result = subprocess.run([*command, "build", *base, *args], capture_output=True)
                    self.assertEqual((result.returncode, result.stdout), (2, b""))
                    if new:
                        self.assertFalse(target.exists())
                    else:
                        self.assertEqual(target.read_bytes(), b"preserve")
                self.assertEqual(list(root.iterdir()), [out])
