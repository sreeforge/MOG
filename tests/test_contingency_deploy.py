"""Offline packaging and comparison of proposed manifests. No cluster or image downloads."""
from copy import deepcopy
import io
from pathlib import Path
import tarfile
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from contingency import deploy, entry, model
from lfe.catalog import ROOT, decode, encode, sha

IMAGE = "registry.example.org/lab/compare@sha256:" + "1" * 64


class Workload(unittest.TestCase):
    def test_suspended_bounded_linux_worker(self):
        names = set()
        for arch in ("arm64", "amd64"):
            for method in model.METHODS:
                request = model.parameters(900, 100, method)
                value = deploy.render(IMAGE, arch, request)
                reviewed = deploy.check_job(encode(value), IMAGE, arch, request)
                self.assertFalse(reviewed["authenticated"])
                names.add(reviewed["namespace"])
                items = {i["kind"]: i for i in value["items"]}
                self.assertEqual(len(items), 7)
                ns = items["Namespace"]["metadata"]
                self.assertEqual(ns["labels"]["pod-security.kubernetes.io/enforce"], "restricted")
                policy = items["NetworkPolicy"]["spec"]
                self.assertEqual(policy, dict(podSelector={}, ingress=[], egress=[],
                                              policyTypes=["Ingress", "Egress"]))
                self.assertFalse(items["ServiceAccount"]["automountServiceAccountToken"])
                for rule in items["Role"]["rules"]:
                    self.assertLessEqual(set(rule["verbs"]), {"get", "list", "watch"})
                spec = items["Job"]["spec"]
                self.assertTrue(spec["suspend"])
                self.assertEqual((spec["parallelism"], spec["backoffLimit"],
                                  spec["completions"], spec["activeDeadlineSeconds"]), (1, 0, 1, 60))
                pod = spec["template"]["spec"]
                self.assertEqual(pod["nodeSelector"]["kubernetes.io/arch"], arch)
                self.assertEqual(pod["restartPolicy"], "Never")
                self.assertFalse(pod["automountServiceAccountToken"])
                self.assertFalse(pod["enableServiceLinks"])
                self.assertNotIn("volumes", pod)
                worker, = pod["containers"]
                self.assertEqual(worker["imagePullPolicy"], "Never")
                self.assertEqual(worker["command"], deploy.ENTRY)
                self.assertEqual(worker["args"], [
                    "--cluster-study", arch, "run", "--format", "events",
                    "--expect-study", reviewed["study_sha256"],
                    "--compute-kw", "900", "--spread-kw", "100", "--method", method])
                self.assertNotIn("env", worker)
                self.assertNotIn("volumeMounts", worker)
                security = worker["securityContext"]
                self.assertEqual(security["capabilities"], {"drop": ["ALL"]})
                self.assertEqual(security["runAsUser"], 65532)
                self.assertTrue(security["readOnlyRootFilesystem"])
                self.assertFalse(security["privileged"])
                self.assertFalse(security["allowPrivilegeEscalation"])
                self.assertEqual(security["seccompProfile"]["type"], "RuntimeDefault")
                for values in worker["resources"].values():
                    self.assertEqual(values, {"cpu": "1", "memory": "256Mi",
                                               "ephemeral-storage": "256Mi"})
        self.assertEqual(len(names), 4)

    def test_regenerate_from_separately_trusted_inputs(self):
        request = model.parameters()
        value = deploy.render(IMAGE, "arm64", request)
        for field, change in (("hostNetwork", True), ("automountServiceAccountToken", True),
                              ("volumes", []), ("containers", [])):
            altered = deepcopy(value)
            altered["items"][-1]["spec"]["template"]["spec"][field] = change
            with self.assertRaises(ValueError):
                deploy.check_job(encode(altered), IMAGE, "arm64", request)
        for edit in (dict(suspend=1), dict(suspend=False), dict(backoffLimit=1)):
            altered = deepcopy(value)
            altered["items"][-1]["spec"].update(edit)
            with self.assertRaises(ValueError):
                deploy.check_job(encode(altered), IMAGE, "arm64", request)
        for raw in (encode(value).replace(b'"spec":', b'"spec":null,"spec":', 1),
                    encode(value).replace(b"Never", b"Always"), b" " * 65537,
                    encode(value).replace(b'"drop":["ALL"]', b'"drop":[]')):
            with self.assertRaises(ValueError):
                deploy.check_job(raw, IMAGE, "arm64", request)
        for image, arch, other in ((IMAGE, "amd64", request), (IMAGE[:-1] + "2", "arm64", request),
                                   (IMAGE, "arm64", model.parameters(1000))):
            with self.assertRaises(ValueError):
                deploy.check_job(encode(value), image, arch, other)

    def test_reject_tags_invalid_names_and_unknown_parameters(self):
        for image in ("test", "registry.example.org/lab:latest", IMAGE + " extra",
                      IMAGE[:-64] + "0" * 64, IMAGE.replace("compare", "../compare")):
            with self.assertRaises(ValueError):
                deploy.render(image, "amd64", model.parameters())
        with self.assertRaises(ValueError):
            deploy.render(IMAGE, "other", model.parameters())
        with self.assertRaises(ValueError):
            deploy.render(IMAGE, "amd64", dict(model.parameters(), command="custom"))


    def test_entrypoint_withholds_on_failed_isolation_or_wrong_architecture(self):
        call = ["--cluster-study", "arm64", "run", "--format", "events", "--expect-study", "1" * 64]
        fake = SimpleNamespace(flags=SimpleNamespace(isolated=1, no_site=1),
                               dont_write_bytecode=True, path=[], stderr=io.StringIO())
        with (patch.object(entry, "sys", fake), patch("lfe.worker.preflight") as check,
              patch("lfe.worker.architecture", return_value="arm64"),
              patch("contingency.__main__.main", return_value=0) as main):
            check.side_effect = ValueError("internal detail")
            self.assertEqual(entry.start(call), 3)
            check.assert_called_once_with(cluster=True)
            self.assertNotIn("internal detail", fake.stderr.getvalue())
            check.side_effect = None
            self.assertEqual(entry.start(["--cluster-study", "amd64", *call[2:]]), 3)
            self.assertEqual(entry.start(["--cluster-study", "arm64", "review"]), 3)
            fake.flags.isolated = 0
            self.assertEqual(entry.start([]), 3)
            main.assert_not_called()
            fake.flags.isolated = 1
            self.assertEqual(entry.start(call), 0)
            self.assertEqual(main.call_args.args, (call[2:],))
            self.assertTrue(callable(main.call_args.kwargs["solver"]))
            self.assertEqual(entry.start([]), 0)
            check.assert_called_with(cluster=False)


class Image(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cache = Path(directory.name).resolve()
        self.output = self.cache / "result.tar"

    def test_allowlist_and_isolated_command_with_fixture_base(self):
        dummy = (dict(os="linux", architecture="arm64"), [], [])
        with patch.object(deploy.bases, "cached_base", return_value=dummy):
            receipt = deploy.build(self.cache, self.output, "arm64", "reference")
            other = deploy.build(self.cache, self.cache / "other", "arm64", "reference")
            self.assertEqual(receipt, other)
        self.assertEqual(receipt["wheels"], {})
        self.assertEqual(receipt["tar"], "sha256:" + sha(self.output.read_bytes()))
        self.assertEqual(receipt["code_sha256"],
                         model.snapshot(model.parameters())["provenance"]["code_sha256"])
        with tarfile.open(self.output) as archive:
            def blob(digest):
                return archive.extractfile("blobs/sha256/" + digest[7:]).read()

            config = decode(blob(receipt["config"]))["config"]
            self.assertEqual(config["User"], "65532:65532")
            self.assertEqual(config["Entrypoint"][1:4], ["-I", "-B", "-S"])
            self.assertEqual(config["Cmd"], ["run", "--method", "reference"])
            self.assertIn("OPENBLAS_NUM_THREADS=1", config["Env"])
            with tarfile.open(fileobj=io.BytesIO(blob(receipt["layers"][-1]))) as payload:
                self.assertEqual(set(payload.getnames()), {"opt/mog/" + s for s in model.FILES})
                self.assertNotIn("opt/mog/contingency/deploy.py", payload.getnames())
                for entry in payload:
                    self.assertTrue(entry.isfile())
                    self.assertEqual(entry.mode, 0o444)

    def test_verify_archive_from_trusted_inputs_without_opening_candidate_as_tar(self):
        dummy = (dict(os="linux", architecture="arm64"), [], [])
        with patch.object(deploy.bases, "cached_base", return_value=dummy):
            receipt = deploy.build(self.cache, self.output, "arm64", "reference")
            ref = IMAGE.split("@")[0] + "@" + receipt["manifest"]
            ok = deploy.check_image(self.cache, self.output, "arm64", "reference", ref)
            self.assertTrue(ok["byte_match"])
            self.assertFalse(ok["authenticated"])
            with self.assertRaises(ValueError):
                deploy.check_image(self.cache, self.output, "arm64", "reference", IMAGE)
            original = self.output.read_bytes()
            self.output.write_bytes(b"x" + original[1:])
            with self.assertRaises(ValueError):
                deploy.check_image(self.cache, self.output, "arm64", "reference")
            self.assertEqual(self.output.read_bytes(), b"x" + original[1:])

    def test_missing_input_and_existing_file_never_replaced(self):
        with self.assertRaises(ValueError):
            deploy.build(self.cache, self.output, "arm64", "reference")
        with patch.object(deploy.bases, "cached_base", return_value=({}, [], [])):
            with self.assertRaises(ValueError):
                deploy.build(self.cache, self.output, "arm64", "pgm")
        self.assertFalse(self.output.exists())
        self.output.write_bytes(b"keep")
        for path in (self.output, ROOT / "never.tar"):
            with self.assertRaises(ValueError):
                deploy.build(self.cache, path, "arm64", "reference")
        self.assertEqual(self.output.read_bytes(), b"keep")
