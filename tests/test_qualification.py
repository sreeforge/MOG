"""All observed-resource records in this suite are invented fixtures."""
import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from batch import offline_image as image, profile, qualification as q, worker
from test_offline_image import base_fixture

JOB = "d102ebb8-e246-4a2b-ad70-d8f09a07b491"
POD = "0049e3f4-4502-4f79-8c41-d8a97ee7eb34"
ID = "containerd://" + "6" * 64


def snapshot(meta, case):
    job = profile.plan(case, q.ref(meta), "arm64")["items"][-1]
    template = job["spec"]["template"]
    owner = dict(kind="Job", apiVersion="batch/v1", name=job["metadata"]["name"],
                 uid=JOB, controller=True)
    info = dict(namespace=profile.NAMESPACE, labels=template["metadata"]["labels"], uid=POD,
                ownerReferences=[owner])
    now = datetime.now(timezone.utc)
    end = dict(containerID=ID, exitCode=0, reason="Completed",
               startedAt=(now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
               finishedAt=(now + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    entry = dict(state={"terminated": end}, imageID=meta["manifest"], image=q.ref(meta),
                 containerID=ID, restartCount=0, name="screen")
    return dict(kind="Pod", apiVersion="v1", metadata=info, spec=template["spec"],
                status=dict(phase="Succeeded", containerStatuses=[entry]))


def output(case):
    rows = []
    if worker.execute([case], rows.append) != 0:
        raise RuntimeError("fixture failed")
    return b"".join(worker.encode(x) + b"\n" for x in rows)


class RuntimeChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root / "base.tar"
        self.archive = self.root / "screen.tar"
        self.directory = self.root / "plans"
        files, self.pin, _ = base_fixture()
        self.base.write_bytes(image.archive(files))
        data, self.meta = image.build(self.base, self.pin)
        self.archive.write_bytes(data)
        q.stage(self.directory, self.meta)

    def cli(self, code, operation, *args):
        run = subprocess.run([sys.executable, "-B", "-S", "-m", "batch.qualification", operation,
                              self.base, self.pin, self.archive, self.directory, *args],
                             cwd=image.ROOT, capture_output=True)
        self.assertEqual(run.returncode, code, run.stderr)
        result = json.loads(run.stdout)
        self.assertIs(result["runtime_qualified"], False)
        self.assertIs(result["cluster_contacted"], False)
        if code:
            self.assertEqual(result["status"], "withheld")
        return result

    def test_bound_plans_and_no_overwrite(self):
        result = self.cli(0, "check")
        self.assertEqual(result["pod_evidence"], "absent")
        self.assertEqual(set(result["plans_sha256"]), {"day", "dusk"})
        for case in worker.CASES:
            job = json.loads((self.directory / (case + ".json")).read_bytes())["items"][-1]
            spec = job["spec"]["template"]["spec"]
            self.assertIs(job["spec"]["suspend"], True)
            self.assertEqual(spec["nodeSelector"]["kubernetes.io/arch"], "arm64")
            self.assertEqual(spec["containers"][0]["image"],
                             "localhost/mog-screen@" + self.meta["manifest"])
            self.assertEqual(spec["containers"][0]["imagePullPolicy"], "Never")
        self.cli(2, "stage")
        self.assertEqual(self.cli(0, "check"), result)
        self.archive.write_bytes(b"bad")
        self.assertEqual(self.cli(2, "check")["failed_step"], "image")

    def test_drift_or_missing(self):
        path = self.directory / "day.json"
        original = path.read_bytes()
        for data in (original.replace(b"arm64", b"amd64"),
                     original.replace(self.meta["manifest"].encode(), self.meta["index"].encode()),
                     original.replace(b'"suspend":true', b'"suspend":false'),
                     (self.directory / "dusk.json").read_bytes()):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                q.check_stage(self.directory, self.meta)
        path.unlink()
        self.cli(2, "check")
        path.symlink_to(self.directory / "dusk.json")
        self.cli(2, "check")

    def test_saved_fixture_does_not_attest_execution(self):
        for case in worker.CASES:
            pod, log = self.root / "pod", self.root / "stream"
            pod.write_bytes(worker.encode(snapshot(self.meta, case)))
            log.write_bytes(output(case))
            args = ["compare-pod", "--case", case, "--job-uid", JOB, "--pod-uid", POD,
                    "--pod", pod, "--stream", log]
            record = self.cli(0, *args)["comparison"]
            self.assertIs(record["stream_origin_verified"], False)
            self.assertEqual(record["run_id"], json.loads(log.read_bytes().splitlines()[0])["run_id"])
            self.cli(2, *args[:-2])
            log.write_bytes(output("dusk" if case == "day" else "day"))
            self.cli(2, *args)
            log.write_bytes(output(case))
            pod.write_bytes(b'{"apiVersion":"v1",' + pod.read_bytes()[1:])
            self.cli(2, *args)

    def test_same_case_outside_execution_window(self):
        stream = output("day")
        pod = snapshot(self.meta, "day")
        end = pod["status"]["containerStatuses"][0]["state"]["terminated"]
        for value in ("2001-01-01T00:00:00Z", "2099-01-01T00:00:00Z", "bad"):
            end["startedAt"] = end["finishedAt"] = value
            with self.assertRaises(ValueError):
                q.check_pod(self.meta, "day", pod, JOB, POD, stream)

    def test_reject_changed_pod_or_run(self):
        original, stream = snapshot(self.meta, "day"), output("day")
        for keys, value in [
            (("metadata", "namespace"), "other"),
            (("metadata", "ownerReferences", 0, "controller"), 1),
            (("metadata", "uid"), JOB),
            (("metadata", "ownerReferences", 0, "uid"), POD),
            (("spec", "automountServiceAccountToken"), True),
            (("spec", "securityContext", "runAsUser"), 0),
            (("spec", "containers", 0, "securityContext", "readOnlyRootFilesystem"), False),
            (("spec", "volumes"), [{"name": "host"}]),
            (("spec", "containers", 0, "env"), [{"name": "INJECTED"}]),
            (("spec", "containers", 0, "args"), ["dusk"]),
            (("spec", "containers", 0, "command"), ["other"]),
            (("spec", "initContainers"), [{}]),
            (("spec", "containers"), original["spec"]["containers"] * 2),
            (("status", "phase"), "Running"),
            (("status", "containerStatuses", 0, "imageID"), self.meta["config"]),
            (("status", "containerStatuses", 0, "restartCount"), 1),
            (("status", "containerStatuses", 0, "state", "terminated", "exitCode"), False),
            (("status", "containerStatuses", 0, "state", "terminated", "containerID"), "other"),
        ]:
            pod = copy.deepcopy(original)
            part = pod
            for key in keys[:-1]:
                part = part[key]
            part[keys[-1]] = value
            with self.subTest(path=keys), self.assertRaises(ValueError):
                q.check_pod(self.meta, "day", pod, JOB, POD, stream)
        for bad in (b"", stream[:-1], stream.replace(b'"computed"', b'"failed"')):
            with self.assertRaises(ValueError):
                q.check_pod(self.meta, "day", original, JOB, POD, bad)
