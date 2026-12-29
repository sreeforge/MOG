"""Generated non-executable base layers, offline delivery and packaging tests."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from zipfile import ZipFile

from batch import offline_image as image
from capacity import study, delivery
from test_offline_image import base_fixture


class Packages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "base.tar"
        files, self.pin, _ = base_fixture()
        self.base.write_bytes(image.archive(files))

    def test_standalone_cli(self):
        app = self.root / "transfer.pyz"
        app.write_bytes(delivery.portable())
        with ZipFile(app) as z:
            self.assertEqual(set(z.namelist()), {"__main__.py", "LICENSE"} |
                             {"capacity/" + name for name in delivery.FILES})
        for case in study.SCENARIOS:
            reply = subprocess.run([sys.executable, "-I", "-B", "-S", app, "study", case],
                                   cwd=self.root, check=True, capture_output=True)
            self.assertEqual(reply.stdout, study.encoded(study.calculate(study.defaults(case))) + b"\n")
        bad = subprocess.run([sys.executable, "-I", "-B", "-S", app, "study", "constrained",
                              "--reserve-kwh", "6001"], cwd=self.root, capture_output=True)
        self.assertEqual((bad.returncode, bad.stdout), (2, b""))

    def test_no_overwrite_and_strict_bundle(self):
        dest = self.root / "bundle"
        result = delivery.delivery(self.base, self.pin, dest, True)
        self.assertEqual(result, delivery.delivery(self.base, self.pin, dest, False))
        self.assertFalse(result["cluster_checked"] or result["runtime_verified"])
        with self.assertRaises(FileExistsError):
            delivery.delivery(self.base, self.pin, dest, True)
        changed = dest / "headroom-plan.json"
        changed.write_bytes(changed.read_bytes().replace(b'"suspend":true', b'"suspend":false'))
        with self.assertRaises(ValueError):
            delivery.delivery(self.base, self.pin, dest, False)

    def test_actual_payload_and_runtime(self):
        content, report = delivery.bundle(self.base, self.pin)
        meta = report["image"]
        with tarfile.open(fileobj=io.BytesIO(content["transfer.tar"])) as tar:
            config = json.load(tar.extractfile(image.blob(meta["config"])))["config"]
            self.assertEqual(config["User"], "65532:65532")
            self.assertEqual(config["Cmd"], ["study", "constrained"])
            self.assertEqual(config["Entrypoint"][-1], "/opt/mog/transfer.pyz")
            data = tar.extractfile(image.blob(meta["application_layer"])).read()
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as layer:
                self.assertEqual(layer.getnames(), ["opt/mog", "opt/mog/transfer.pyz"])
                self.assertEqual(layer.extractfile("opt/mog/transfer.pyz").read(),
                                 content["transfer.pyz"])

    def test_profiles_are_bounded(self):
        content, report = delivery.bundle(self.base, self.pin)
        crd = json.loads(content["profile-crd.json"])
        self.assertEqual(crd["spec"]["scope"], "Namespaced")
        for case in study.SCENARIOS:
            ns, deny, account, job = json.loads(content[case + "-plan.json"])["items"]
            pod = job["spec"]["template"]["spec"]
            worker, = pod["containers"]
            self.assertEqual(job["metadata"]["namespace"], ns["metadata"]["name"])
            self.assertEqual(ns["metadata"]["name"], "mog-transfer")
            self.assertTrue(job["spec"]["suspend"])
            self.assertEqual(worker["image"], "localhost/mog-transfer@" + report["image"]["manifest"])
            self.assertEqual(worker["args"], ["study", case])
            self.assertEqual(worker["imagePullPolicy"], "Never")
            self.assertEqual(pod["nodeSelector"]["kubernetes.io/arch"], "arm64")
            self.assertEqual(pod["serviceAccountName"], account["metadata"]["name"])
            self.assertFalse(pod["automountServiceAccountToken"])
            self.assertEqual(deny["spec"]["egress"], [])
            obj = json.loads(content[case + "-profile.json"])
            for change in ({"image": "unapproved"}, {"templateSHA256": "0" * 64},
                           {"scenario": "unknown"}, {"command": ["other"]}):
                altered = dict(obj, spec=dict(obj["spec"], **change))
                with self.assertRaises(ValueError):
                    delivery.compile_plan(altered, report["image"])


class Documentation(unittest.TestCase):
    def test_architecture_self_contained(self):
        from xml.etree import ElementTree
        svg = ElementTree.parse(image.ROOT / "docs/architecture.svg")
        for item in svg.iter():
            self.assertIn(item.tag.split("}")[-1], {"svg", "title", "desc", "defs", "marker",
                                                    "style", "rect", "path", "text"})
            self.assertFalse(any(k.startswith("on") or k.endswith("href") for k in item.attrib))

    def test_contract(self):
        spec = json.loads((image.ROOT / "docs/openapi.json").read_bytes())
        self.assertEqual(set(spec["paths"]), {"/v1/session", "/v1/logout", "/v1/studies",
                         "/v1/studies/{id}", "/v1/studies/{id}/{series}.csv"})
        schemas = spec["components"]["schemas"]
        self.assertEqual(set(schemas["Request"]["required"]), set(study.defaults("headroom")))
        self.assertEqual(set(schemas["Request"]["properties"]["scenario"]["enum"]),
                         set(study.SCENARIOS))
        result = study.calculate(study.defaults("headroom"))["result"]
        self.assertEqual(set(schemas["Result"]["required"]), set(result))
        self.assertEqual(set(schemas["Report"]["required"]), set(study.calculate(study.defaults("headroom"))))
