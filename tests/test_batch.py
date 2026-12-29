import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from batch import profile, worker

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "registry.example.invalid/mog/screen@sha256:" + "a" * 64


def call(module, *args, stdin=b"", status=0):
    result = subprocess.run([sys.executable, "-I", "-B", "-S", str(ROOT / "batch" / module), *args],
                            input=stdin, capture_output=True, timeout=5)
    if result.returncode != status or result.stderr:
        raise AssertionError((result.returncode, result.stderr, result.stdout[:200]))
    return result.stdout


class Screening(unittest.TestCase):
    def test_balances(self):
        # Each pair is expected shortfall and demand lacking an external path, in kW.
        for case, expected in {
            "day": {None: (0, 0), "inlet": (26, 40), "east": (18, 18),
                    "west": (10, 10), "spur": (8, 22)},
            "dusk": {None: (8, 0), "inlet": (44, 50), "east": (22, 22),
                     "west": (12, 12), "spur": (22, 28)},
        }.items():
            report = worker.screen(worker.inputs(case))
            rows = [report["baseline"], *report["trials"]]
            self.assertEqual(len(rows), len(expected))
            self.assertEqual({r["omitted"]: (r["shortfall_kw"], r["demand_without_external_path_kw"])
                              for r in rows}, expected)
            for row in rows:
                self.assertEqual(row["served_kw"] + row["shortfall_kw"], row["demand_kw"])
            for trial in rows[1:]:
                self.assertEqual(trial["added_shortfall_kw"], trial["shortfall_kw"] - expected[None][0])
            self.assertFalse(report["operational_authority"] or report["telemetry"] or report["solver_run"])

    def test_run_and_replay(self):
        day = call("worker.py", "day")
        first, second, result = [json.loads(row) for row in day.splitlines()]
        self.assertEqual((first["outcome"], second["outcome"]), ("accepted", "computed"))
        self.assertEqual(first["run_id"], result["run_id"])
        self.assertEqual(second["previous_sha256"], worker.digest(first))
        self.assertEqual(second["result_sha256"], worker.digest(result["result"]))
        self.assertEqual(json.loads(call("worker.py", "verify", "day", stdin=day))["outcome"], "matched")
        self.assertEqual(json.loads(call("worker.py", "verify", "dusk", stdin=day, status=2))["outcome"],
                         "withheld")
        self.assertTrue(worker.verify("dusk", call("worker.py", "dusk")))

    def test_refusal_does_not_reflect_input(self):
        for args in [(), ("other\nprivate-marker",), ("day", "private-marker")]:
            raw = call("worker.py", *args, status=2)
            self.assertNotIn(b"private-marker", raw)
            self.assertEqual(raw.count(b"\n"), 1)
            self.assertEqual(json.loads(raw)["outcome"], "denied")

    def test_no_result_after_calculation_failure(self):
        rows = []
        with patch.object(worker, "screen", side_effect=ValueError("private-marker")):
            self.assertEqual(worker.execute(["day"], rows.append), 3)
        self.assertEqual([r["outcome"] for r in rows], ["accepted", "failed"])
        self.assertNotIn("private-marker", str(rows))

    def test_write_failure_blocks_release(self):
        events = []

        def sink(row):
            if row.get("outcome") == "computed":
                raise OSError("log unavailable")
            events.append(row)

        with self.assertRaises(OSError):
            worker.execute(["day"], sink)
        self.assertEqual([e["outcome"] for e in events], ["accepted"])

    def test_incomplete_mixed_or_altered_stream(self):
        raw = call("worker.py", "day")
        first, end, report = raw.splitlines(keepends=True)
        other = call("worker.py", "day").splitlines(keepends=True)
        for data in (raw[:-1], first + report, end + first + report, raw + first,
                     first + other[1] + other[2], raw.replace(b'"accepted"', b'"failed"'),
                     raw.replace(b'{"case"', b'{"case":"day","case"', 1),
                     b"\xff\n{}\n{}\n", b"[]\n{}\n{}\n", b"x" * 16385):
            self.assertFalse(worker.verify("day", data))
        # Even a consistent result digest cannot substitute for recalculation.
        result, terminal = json.loads(report), json.loads(end)
        result["result"]["trials"][0]["shortfall_kw"] = 0
        terminal["result_sha256"] = worker.digest(result["result"])
        altered = first + worker.encode(terminal) + b"\n" + worker.encode(result) + b"\n"
        self.assertFalse(worker.verify("day", altered))


class WorkloadProfile(unittest.TestCase):
    def test_suspended_batch(self):
        raw = call("profile.py", "render", "dusk", IMAGE)
        ns, policy, account, job = json.loads(raw)["items"]
        self.assertEqual(ns["metadata"]["labels"]["pod-security.kubernetes.io/enforce"], "restricted")
        self.assertEqual(policy["spec"], {"podSelector": {}, "ingress": [], "egress": [],
                                         "policyTypes": ["Ingress", "Egress"]})
        self.assertFalse(account["automountServiceAccountToken"])
        self.assertTrue(job["spec"]["suspend"])
        self.assertEqual(job["spec"]["backoffLimit"], 0)
        pod = job["spec"]["template"]["spec"]
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertEqual(pod["serviceAccountName"], account["metadata"]["name"])
        self.assertTrue(pod["securityContext"]["runAsNonRoot"])
        self.assertEqual(pod["securityContext"]["seccompProfile"]["type"], "RuntimeDefault")
        self.assertNotIn("volumes", pod)
        container, = pod["containers"]
        self.assertEqual(container["args"], ["dusk"])
        self.assertEqual(container["imagePullPolicy"], "Never")
        self.assertEqual(container["securityContext"]["capabilities"]["drop"], ["ALL"])
        self.assertEqual(json.loads(call("profile.py", "check", "dusk", IMAGE, stdin=raw))["cluster_checked"],
                         False)

    def test_modified_workloads_withheld(self):
        for change in ("token", "network", "mount", "sidecar", "user", "unsuspend", "image",
                       "policy", "role", "extra", "entrypoint", "boolean"):
            with self.subTest(change=change):
                data = profile.plan("day", IMAGE)
                ns, net, account, job = data["items"]
                pod = job["spec"]["template"]["spec"]
                container = pod["containers"][0]
                if change == "token":
                    pod["automountServiceAccountToken"] = True
                elif change == "network":
                    pod["hostNetwork"] = True
                elif change == "mount":
                    pod["volumes"] = [{"name": "new"}]
                elif change == "sidecar":
                    pod["containers"].append(container)
                elif change == "user":
                    pod["securityContext"]["runAsUser"] = 0
                elif change == "unsuspend":
                    job["spec"]["suspend"] = False
                elif change == "image":
                    container["image"] = IMAGE[:-1] + "b"
                elif change == "policy":
                    net["spec"]["egress"] = [{}]
                elif change == "role":
                    pod["serviceAccountName"] = "default"
                elif change == "extra":
                    data["items"].append(account)
                elif change == "entrypoint":
                    container["command"] = ["other"]
                else:
                    container["securityContext"]["privileged"] = 0
                with self.assertRaises(ValueError):
                    profile.check("day", IMAGE, worker.encode(data))

    def test_reject_ambiguous_plans(self):
        good = worker.encode(profile.plan("day", IMAGE))
        for raw in (b"\xff", b" " * 33000, b'{"kind":"List",' + good[1:], b"{"):
            with self.assertRaises(ValueError):
                profile.check("day", IMAGE, raw)
        self.assertIn(b"withheld", call("profile.py", "check", "dusk", IMAGE, stdin=good, status=2))

    def test_recipe_requires_safe_reference(self):
        for image in ("base:latest", "repo", IMAGE + "\n", IMAGE[:-1], "user@" + IMAGE,
                      IMAGE + "\nCOPY file /tmp", IMAGE.replace("screen@", "screen:tag@")):
            with self.assertRaises(ValueError):
                profile.recipe(image)
        recipe = call("profile.py", "recipe", IMAGE).decode().splitlines()
        self.assertEqual(recipe[0], "FROM " + IMAGE)
        self.assertEqual(recipe[2:4], ["COPY worker.py LICENSE ./", "USER 65532:65532"])
        self.assertEqual(json.loads(recipe[-1][4:]), ["day"])

    def test_metadata_only_fragment(self):
        rules = json.loads(call("profile.py", "audit-fragment"))["rules"]
        self.assertEqual([r["level"] for r in rules], ["Metadata", "Metadata"])
        self.assertEqual(rules[0]["namespaces"], [profile.NAMESPACE])
        self.assertEqual(rules[1]["resources"][0]["resourceNames"], [profile.NAMESPACE])
