"""On-demand self-checks, program inventory and detached offline Kubernetes verification."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from gridcore import deploy, http, image, inventory, kubernetes as k, selfcheck
from gridcore.topology import Plan
from hardware.twin import renderer
from hardware.values import digest
from lfe.catalog import ROOT, decode, encode
from tests.test_gridcore_deploy import API, doc, kind


def command(name, *args, data=b"", held=False):
    p = subprocess.run([sys.executable, "-B", "-S", "-m", name, *args], input=data,
                       capture_output=True, timeout=25)
    if held:
        if p.returncode != 2 or p.stdout:
            raise AssertionError("Expected a closed refusal without partial output")
        return p.stderr
    if p.returncode or p.stderr:
        raise AssertionError(p.stderr[:500])
    return decode(p.stdout)


class Program(unittest.TestCase):
    def test_inventory_and_diagnostic_match_real_bytes(self):
        for directory, pattern in (("hardware/twin", "*.py"), ("energy", "twin*")):
            found = {str(p.relative_to(ROOT)) for p in (ROOT/directory).glob(pattern) if p.is_file()}
            self.assertTrue(found and found <= set(inventory.FILES))
        pin = inventory.fingerprint()
        report = selfcheck.verify(pin)
        self.assertEqual(report["receipt"], digest({k: v for k, v in report.items() if k != "receipt"}))
        self.assertEqual(report, command("gridcore", "self-check", "--expect", pin))
        self.assertFalse(report["changes_applied"] or report["operational_authority"])
        self.assertEqual(sum(r["files"] for r in report["groups"].values()), len(inventory.FILES))
        self.assertEqual(report["groups"]["renderer"]["files"], 4)
        self.assertEqual(report["next"], "retain-receipt")
        self.assertEqual(report["holds"], [])
        self.assertIsNone(report["process"])
        self.assertIsNone(report["startup_match"])
        self.assertEqual(selfcheck.inspect()["next"], "compare-baseline")
        for args in (("x",), ("f"*64,), (pin, "--expect", pin)):
            command("gridcore", "self-check", "--expect", *args, held=True)

    def test_group_reconciliation_uses_only_the_independently_pinned_inventory(self):
        pin = inventory.fingerprint()
        index = selfcheck.file_index(pin)
        self.assertEqual(index, command("gridcore", "self-check", "--expect", pin, "--file-index"))
        command("gridcore", "self-check", "--expect", "f"*64, "--file-index", held=True)
        snapshot = selfcheck.inspect(pin, reference=encode(index).decode())
        self.assertEqual(snapshot["holds"], [])
        groups = snapshot["comparison"]["groups"]
        self.assertFalse(snapshot["comparison"]["authenticated"])
        self.assertEqual(sum(g["matched"] for g in groups.values()), len(inventory.FILES))
        self.assertNotIn("twin.js", str(snapshot))
        old = deepcopy(index)
        old["files"]["energy/twin.js"] = "c"*64
        del old["files"]["hardware/twin/imagery.py"]
        old["files"]["gridcore/retired.py"] = "d"*64
        with self.assertRaisesRegex(ValueError, "baseline-binding"):
            selfcheck.inspect(pin, reference=encode(old).decode())
        previous = old["code_sha256"] = digest(old["files"])
        drift = selfcheck.inspect(previous, startup=pin, reference=encode(old).decode())
        self.assertEqual(drift["holds"], ["baseline-mismatch"])
        self.assertEqual(drift["next"], "isolate-and-review")
        self.assertTrue(drift["startup_match"])
        counts = drift["comparison"]["groups"]
        self.assertEqual(counts["facilities"]["changed"], 1)
        self.assertEqual(counts["facilities"]["added"], 1)
        self.assertEqual(counts["workspace"]["missing"], 1)
        self.assertNotIn("retired", str(drift))
        self.assertEqual(drift["receipt"], digest({k:v for k,v in drift.items() if k!="receipt"}))
        for bad in [dict(index,revision="v2"), dict(index, operational_authority=0),
                    dict(index, extra="unknown"), dict(index, files=[]), dict(index, files={"../z":pin}),
                    dict(index, files={"/dev/null":pin}), dict(index, files={"ok":False})]:
            with self.assertRaises(ValueError):
                selfcheck.inspect(pin, reference=encode(bad).decode())
        with self.assertRaisesRegex(ValueError, "baseline-required"):
            selfcheck.inspect(reference=encode(index).decode())
        with self.assertRaisesRegex(ValueError, "baseline-file"):
            selfcheck.inspect(pin, reference="x"*(selfcheck.INDEX_BYTES+1))
        with patch.object(inventory, "application", return_value=[("gridcore/http.py",b"changed")]):
            with self.assertRaisesRegex(ValueError, "baseline-binding"):
                selfcheck.file_index(pin)

    def test_missing_drift_and_recovery(self):
        expected = inventory.fingerprint()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root/"energy/twin.js"
            path.parent.mkdir()
            path.symlink_to(ROOT/"energy/twin.js")
            with patch.object(selfcheck, "ROOT", root):
                failures = selfcheck.inspect(expected, startup=expected)
                self.assertIsNone(failures["code_sha256"])
                self.assertIn("unreadable-facilities", failures["holds"])
                self.assertIn("changed-since-start", failures["holds"])
                self.assertIn("baseline-mismatch", failures["holds"])
                self.assertEqual(failures["groups"]["facilities"]["files"], 0)
                self.assertNotIn(str(root), str(failures))
                with self.assertRaises(ValueError):
                    selfcheck.verify(expected)
        with patch.object(renderer, "module", side_effect=ValueError("must-not-surface")), \
                patch.object(selfcheck, "exercise", side_effect=KeyError("must-not-surface")):
            report = selfcheck.inspect(expected, service=dict(ready=False, draining=True, check_age_s=2))
            self.assertEqual(report["holds"], ["renderer-check", "replay-check", "workspace-unready"])
            self.assertNotIn("must-not-surface", str(report))
            self.assertEqual(report["next"], "isolate-and-review")
        self.assertEqual(selfcheck.verify(expected)["holds"], [])

    def test_untrusted_headers_never_supply_platform_health(self):
        headers = [(b"mog.startup", b"a"*64), (b"mog.service", b"ready"),
                   (b"x-mog-service", b"ready"), (b"content-length", b"2")]
        env = http.environment(b"POST", b"/v1/energy/twin/platform", b"1.1", headers, "operator")
        self.assertFalse(set(env) & {"mog.service", "mog.startup", "HTTP_X_MOG_SERVICE"})

    def test_offline_commands_reproduce_and_fail_closed(self):
        name = "hardware.twin"
        doc0 = command(name, "example", "ridge")
        state = command(name, "replay", data=encode(doc0))
        record = state["record"]
        p = state["report"]["proposals"][0]
        step = dict(record=record, before=record["head"], key="a1",
                    action=dict(kind="simulate", proposal=p["sha256"], profile=p["profile"],
                                fault="none", confirmed=True))
        after = command(name, "act", data=encode(step))
        self.assertTrue(after["report"]["jobs"][0]["photo"]["synthetic"])
        self.assertEqual(after, command(name, "replay", data=encode(after["record"])))
        command(name, "act", data=encode(dict(step, before="c"*64)), held=True)
        command(name, "map", data=encode(record), held=True)
        command(name, "points", data=encode(record), held=True)
        doc0["survey"]["origin"] = [10, 35, 100]
        full = command(name, "map", data=encode(doc0))
        points = command(name, "points", data=encode(doc0))
        self.assertLess(len(points["features"]), len(full["features"]))
        self.assertEqual(points, dict(full, features=[f for f in full["features"]
                                                     if f["geometry"]["type"] == "Point"]))
        command(name, "mapping", data=b'{"ref":"private","ref":2}', held=True)
        self.assertFalse(command(name, "readers")["operational_authority"])


class DetachedJob(unittest.TestCase):
    def test_disconnected_suspended_and_restricted_for_each_target(self):
        for shared in (False, True):
            for arch in ("arm64", "amd64"):
                p = Plan.infrastructure(doc(shared), arch)
                code = inventory.fingerprint()
                package = k.self_check(p, API, code)
                self.assertEqual([o["kind"] for o in package["items"]],
                                 ["Namespace", "ServiceAccount", "NetworkPolicy", "Job"])
                ns = kind(package, "Namespace")["metadata"]
                self.assertFalse(ns["name"].startswith("mog-"))
                self.assertEqual(ns["labels"]["pod-security.kubernetes.io/enforce"], "restricted")
                self.assertEqual(ns["labels"]["istio-injection"], "disabled")
                self.assertFalse(kind(package, "ServiceAccount")["automountServiceAccountToken"])
                for item in package["items"][1:]:
                    self.assertEqual(item["metadata"]["namespace"], ns["name"])
                policy = kind(package, "NetworkPolicy")["spec"]
                self.assertEqual(policy, dict(ingress=[], egress=[], podSelector={}, policyTypes=["Ingress","Egress"]))
                job = kind(package, "Job")
                other = k.self_check(p, API[:-1]+"b", code)
                self.assertNotEqual(job["metadata"]["name"], kind(other, "Job")["metadata"]["name"])
                spec = job["spec"]
                self.assertTrue(spec["suspend"])
                self.assertEqual((spec["backoffLimit"], spec["parallelism"], spec["activeDeadlineSeconds"]),
                                 (0, 1, 120))
                pod = spec["template"]["spec"]
                self.assertFalse(pod["automountServiceAccountToken"] or pod["enableServiceLinks"])
                self.assertFalse(pod.keys() & {"volumes", "hostNetwork", "hostPID", "hostIPC", "initContainers"})
                self.assertEqual(pod["nodeSelector"]["kubernetes.io/arch"], arch)
                self.assertEqual(pod["restartPolicy"], "Never")
                self.assertEqual(pod["securityContext"]["supplementalGroupsPolicy"], "Strict")
                app, = pod["containers"]
                self.assertFalse({"env", "envFrom", "volumeMounts", "ports"} & app.keys())
                self.assertEqual((app["command"],app["args"]), (image.ENTRY, ["self-check","--expect",code]))
                self.assertEqual(app["imagePullPolicy"], "Never")
                self.assertEqual(app["resources"]["limits"]["memory"], "192Mi")
                self.assertNotIn("engineer", str(package))
                security = app["securityContext"]
                self.assertTrue(security["runAsNonRoot"] and security["readOnlyRootFilesystem"])
                self.assertFalse(security["privileged"] or security["allowPrivilegeEscalation"])
                self.assertEqual(security["capabilities"], {"drop":["ALL"]})
                self.assertTrue(deploy.check(package, encode(package))["matches"])
                altered = deepcopy(package)
                kind(altered, "Job")["spec"]["suspend"] = False
                with self.assertRaisesRegex(ValueError, "different-plan"):
                    deploy.check(package, encode(altered))
                for invalid in [("image:tag",code), (API,"bad")]:
                    with self.assertRaises(ValueError):
                        k.self_check(p, *invalid)

    def test_cli_plan_roundtrip_and_wrong_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp).resolve()
            path = d/"settings.json"
            path.write_bytes(encode(doc(False)))
            path.chmod(0o600)
            cmd = ("gridcore.deploy","self-check","--arch","arm64","--bundle",str(d),"--image",API,"--code")
            pin = inventory.fingerprint()
            value = command(*cmd, pin)
            result = command(*cmd, pin, "--check", data=encode(value))
            self.assertTrue(result["matches"])
            self.assertFalse(result["image_checked"] or result["cluster_checked"] or result["authenticated"])
            command(*cmd, "f"*64, "--check", data=encode(value), held=True)
            command(*cmd, pin, "--check", "--cache", str(d), data=encode(value), held=True)
