"""Offline build and suspended job checks, independent of a registry and cluster."""
from copy import deepcopy
import io
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from energy import deploy, entry, examples, model
from lfe.catalog import decode, encode, sha

IMAGE = "registry.example.invalid/grid/worker@sha256:" + "a" * 64


class Delivery(unittest.TestCase):
    def test_independent_variant_locks(self):
        for arch in ("arm64", "amd64"):
            self.assertEqual(deploy.wheels(arch, "planner"), {})
            self.assertEqual(set(deploy.wheels(arch, "highs")), {"highspy-1.15.1", "numpy-2.4.6"})
            self.assertEqual(set(deploy.wheels(arch, "pgm")), {"power-grid-model-1.13.262", "numpy-2.3.5"})
            self.assertEqual(len(dict(deploy.application(arch, "planner"))), len(deploy.FILES) + 1)

    def test_airgapped_image_allowlist_and_rebuild(self):
        with TemporaryDirectory() as tmp, patch.object(deploy.bases, "cached_base",
                return_value=(dict(architecture="arm64", os="linux"), [], [])):
            cache = Path(tmp).resolve()
            target = cache / "worker.tar"
            result = deploy.build(cache, target, "arm64", "planner")
            self.assertEqual(result["wheels"], {})
            self.assertEqual(sha(target.read_bytes()), result["tar"][7:])
            with tarfile.open(target) as archive:
                def blob(digest):
                    return archive.extractfile("blobs/sha256/" + digest[7:]).read()

                config = decode(blob(result["config"]))["config"]
                self.assertEqual(config["Entrypoint"], deploy.ENTRY)
                self.assertEqual(config["Cmd"], ["run", "--example", "home", "--output", "json"])
                self.assertIn("OPENBLAS_NUM_THREADS=1", config["Env"])
                self.assertEqual(config["User"], "65532:65532")
                with tarfile.open(fileobj=io.BytesIO(blob(result["layers"][-1]))) as contents:
                    self.assertEqual(set(contents.getnames()),
                                     {"opt/mog/" + key for key in (*deploy.FILES, "engine.json")})
                    for item in contents:
                        self.assertTrue(item.isfile())
                        self.assertEqual(item.mode, 0o444)
                        self.assertFalse(item.name.endswith(("deploy.py", "api.py", ".db", ".html")))
            image = IMAGE.partition("@")[0] + "@" + result["manifest"]
            check = deploy.check_image(cache, target, "arm64", "planner", image)
            self.assertTrue(check["byte_match"])
            self.assertFalse(check["authenticated"])
            with self.assertRaises(ValueError):
                deploy.build(cache, target, "arm64", "planner")
            target.write_bytes(b"altered")
            with self.assertRaises(ValueError):
                deploy.check_image(cache, target, "arm64", "planner")

    def test_suspended_least_privilege_and_read_only_input(self):
        unique = set()
        for arch in ("arm64", "amd64"):
            for engine in entry.ENGINES:
                request = None if engine == "pgm" else examples.example()
                doc = deploy.render(IMAGE, arch, engine, request)
                receipt = deploy.check_job(encode(doc), IMAGE, arch, engine, request)
                self.assertFalse(receipt["authenticated"] or receipt["operational_authority"])
                unique.add(receipt["namespace"])
                items = {x["kind"]: x for x in doc["items"]}
                self.assertFalse(items["ServiceAccount"]["automountServiceAccountToken"])
                policy = items["NetworkPolicy"]["spec"]
                self.assertEqual(policy["ingress"], [])
                self.assertEqual(policy["egress"], [])
                spec = items["Job"]["spec"]
                self.assertTrue(spec["suspend"])
                self.assertEqual([spec[k] for k in ("parallelism", "completions", "backoffLimit",
                                  "activeDeadlineSeconds")], [1, 1, 0, 60])
                pod = spec["template"]["spec"]
                self.assertFalse(pod["automountServiceAccountToken"] or pod["enableServiceLinks"])
                worker, = pod["containers"]
                self.assertEqual(worker["imagePullPolicy"], "Never")
                self.assertEqual(worker["resources"]["limits"]["memory"], "256Mi")
                self.assertEqual(worker["resources"]["limits"]["cpu"], "1")
                sec = worker["securityContext"]
                self.assertTrue(sec["readOnlyRootFilesystem"])
                self.assertEqual(sec["capabilities"], {"drop": ["ALL"]})
                self.assertFalse(sec["allowPrivilegeEscalation"] or sec["privileged"])
                if request is None:
                    self.assertNotIn("volumes", pod)
                    self.assertNotIn("ConfigMap", items)
                    self.assertEqual(entry.cluster_input(worker["args"], arch, engine),
                                     (["loop", "--pgm"], None))
                else:
                    self.assertTrue(items["ConfigMap"]["immutable"])
                    self.assertTrue(worker["volumeMounts"][0]["readOnly"])
                    payload = items["ConfigMap"]["data"]["request.json"].encode()
                    self.assertEqual(payload, encode(request))
                    self.assertEqual(receipt["request_sha256"], sha(payload))
                    with patch("builtins.open", return_value=io.BytesIO(payload)):
                        cmd, r = entry.cluster_input(worker["args"], arch, engine)
                        self.assertEqual(r, request)
                        self.assertEqual(cmd[0], entry.COMMAND[engine])
                    with patch("builtins.open", return_value=io.BytesIO(payload + b" ")):
                        with self.assertRaises(ValueError):
                            entry.cluster_input(worker["args"], arch, engine)
        self.assertEqual(len(unique), 6)

    def test_refuse_drift_privilege_and_invalid_job_inputs(self):
        request = examples.example()
        good = deploy.render(IMAGE, "arm64", "planner", request)
        for key in ("token", "input", "command", "extra"):
            doc = deepcopy(good)
            pod = doc["items"][-1]["spec"]["template"]["spec"]
            if key == "token":
                pod["automountServiceAccountToken"] = True
            if key == "input":
                doc["items"][-2]["data"]["request.json"] += " "
            if key == "command":
                pod["containers"][0]["args"] = ["different"]
            if key == "extra":
                doc["items"].append({"kind":"Service"})
            with self.assertRaises(ValueError):
                deploy.check_job(encode(doc), IMAGE, "arm64", "planner", request)
        for args in ((IMAGE, "arm64", "pgm", request), ("local:latest", "amd64", "planner", request),
                     (IMAGE, "other", "planner", request), (IMAGE, "amd64", "highs", None),
                     (IMAGE, "arm64", "planner", dict(request, mode="live"))):
            with self.assertRaises(ValueError):
                deploy.render(*args)
        with self.assertRaises(ValueError):
            entry.cluster_input(["--cluster-study", "amd64", "pgm", "b" * 64], "arm64", "pgm")

    def test_worker_boundary_precedes_solver_import(self):
        with patch("lfe.worker.preflight", side_effect=ValueError("fixture")), \
                patch("energy.optimization.solve") as solve, \
                patch.object(entry, "sys") as opts:
            opts.flags.isolated = opts.flags.no_site = opts.dont_write_bytecode = True
            self.assertEqual(entry.start(["optimize"]), 3)
            solve.assert_not_called()
