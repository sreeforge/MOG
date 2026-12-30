"""Offline checks for the finite worker and the separate radial benchmark image."""
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from batch import offline_image as image
from capacity import delivery, restricted
from electrical import delivery as radial
from electrical.radial import benchmark
from test_offline_image import base_fixture


class DeliveryVariants(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name) / "base.tar"
        data, self.pin, _ = base_fixture()
        self.base.write_bytes(image.archive(data))

    def application(self, archive, meta, path):
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            config = json.load(tar.extractfile(image.blob(meta["config"])))["config"]
            self.assertEqual(config["User"], "65532:65532")
            self.assertEqual(config["Entrypoint"][-1], "/" + path)
            packed = tar.extractfile(image.blob(meta["application_layer"])).read()
        with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as layer:
            self.assertEqual(layer.getnames(), ["opt/mog", path])
            return layer.extractfile(path).read(), config

    def test_only_finite_worker_in_restricted_image(self):
        files, report = delivery.bundle(self.base, self.pin, True)
        app, config = self.application(files["transfer.tar"], report["image"], "opt/mog/transfer.pyz")
        self.assertEqual(config["Cmd"], ["study", "constrained"])
        self.assertNotEqual(app, files["transfer.pyz"])
        with ZipFile(io.BytesIO(app)) as code:
            self.assertEqual(set(code.namelist()), {"__main__.py", "LICENSE", "capacity/__init__.py",
                            "capacity/__main__.py", "capacity/restricted.py", "capacity/study.py"})
            self.assertIn(b"capacity.restricted", code.read("__main__.py"))
        data, pin, _ = base_fixture("amd64")
        self.base.write_bytes(image.archive(data))
        with self.assertRaises(ValueError):
            delivery.bundle(self.base, pin, True)

    def test_restricted_failure_blocks_calculation(self):
        for argv in (["app", "web"], ["app", "study", "constrained"], ["app", "controls"]):
            with patch.object(sys, "argv", argv), patch.object(restricted, "enforce",
                     side_effect=OSError("private")) as enforce, patch.object(
                     restricted, "study_main") as compute, redirect_stderr(io.StringIO()) as err:
                self.assertEqual(restricted.main(), 3)
                self.assertEqual(err.getvalue(), "Withheld restricted-worker\n")
                self.assertEqual(enforce.call_count, int(argv[1] != "web"))
                compute.assert_not_called()

    def test_radial_has_separate_entrypoint(self):
        files, report = radial.bundle(self.base, self.pin)
        app, config = self.application(files["electrical.tar"], report["image"],
                                       "opt/mog/electrical.pyz")
        self.assertEqual(config["Cmd"], ["native"])
        self.assertFalse(report["native_import_verified"])
        self.assertEqual(files["electrical.pyz"], app)
        with ZipFile(io.BytesIO(app)) as code:
            self.assertEqual(set(code.namelist()), {*radial.FILES, "__main__.py"})
        path = self.base.with_name("radial.pyz")
        path.write_bytes(app)
        run = subprocess.run([sys.executable, "-I", "-B", "-S", path, "reference"],
                             capture_output=True, check=True, cwd=path.parent)
        self.assertEqual(json.loads(run.stdout), benchmark())

    def test_radial_bundle_rejects_changes(self):
        folder = self.base.with_name("output")
        def invoke(op):
            return subprocess.run([sys.executable, "-B", "-S", "-m", "electrical.delivery", op,
                                   self.base, self.pin, folder], cwd=image.ROOT, capture_output=True)
        self.assertEqual(invoke("build").returncode, 0)
        self.assertEqual(invoke("verify").returncode, 0)
        self.assertEqual(invoke("build").returncode, 2)
        (folder / "electrical.pyz").write_bytes(b"changed")
        self.assertEqual(invoke("verify").returncode, 2)
