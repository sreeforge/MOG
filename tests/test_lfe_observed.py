"""Invented API responses exercise the offline run reviewer. These tests never use a cluster."""
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lfe import catalog, kubernetes, observed, study
from lfe.__main__ import arguments, run
from tests.lfe_fixtures import fixed, observations

NAMES = ["cds-customer-data", "cds-power-systems-data"]
REGISTRY = "registry.invalid/mog"


def capture(doc=None, *, names=None, parallelism=1):
    plan = kubernetes.render(NAMES if names is None else names, REGISTRY, study=doc, parallelism=parallelism)
    items = []
    for job in plan["items"]:
        if job["kind"] != "Job":
            continue
        name = job["metadata"]["name"]
        uid = "test-uid-" + name
        job["metadata"].update(uid=uid, generation=2)
        job["spec"]["suspend"] = False
        job["status"] = dict(succeeded=1, conditions=[dict(type="Complete", status="True")])
        meta = dict(name=name + "-12345", namespace=job["metadata"]["namespace"], uid="pod-" + uid,
                    ownerReferences=[dict(kind="Job", apiVersion="batch/v1", uid=uid, name=name, controller=True)],
                    labels={**job["metadata"]["labels"], "batch.kubernetes.io/controller-uid": uid,
                            "batch.kubernetes.io/job-name": name})
        spec = deepcopy(job["spec"]["template"]["spec"])
        spec.update(nodeName="private-name", priority=0, serviceAccount="mog-worker",
                    schedulerName="default-scheduler", dnsPolicy="ClusterFirst",
                    tolerations=[dict(key="node.kubernetes.io/not-ready", operator="Exists",
                                      effect="NoExecute", tolerationSeconds=300)])
        container, = spec["containers"]
        container.update(terminationMessagePath="/dev/termination-log", terminationMessagePolicy="File")
        for row in container["resources"].values():
            if row["memory"] == "1024Mi":
                row["memory"] = "1Gi"
        status = dict(name=container["name"], restartCount=0, imageID=container["image"],
                      user=dict(linux=dict(uid=65532, gid=65532, supplementalGroups=[65532])),
                      state=dict(terminated=dict(exitCode=0, reason="Completed")))
        pod = dict(kind="Pod", apiVersion="v1", metadata=meta, spec=spec,
                   status=dict(phase="Succeeded", containerStatuses=[status]))
        items.extend([job, pod])
    return dict(kind="List", apiVersion="v1", metadata={}, items=items)


class ObservedTests(unittest.TestCase):
    def test_review_fixed_and_custom_without_disclosing_status_or_metadata(self):
        for doc in (None, study.template(NAMES, alternate=True)):
            rows = observations(doc) if doc else fixed(NAMES)
            snapshot = capture(doc)
            original = deepcopy(snapshot)
            with patch("socket.socket", side_effect=AssertionError("network")):
                result = observed.verify(NAMES, REGISTRY, snapshot, rows, study=doc)
            self.assertEqual(original, snapshot)
            self.assertEqual(result["jobs"], 2)
            self.assertIs(result["authenticated"], False)
            self.assertIs(result["operational_authority"], False)
            self.assertEqual(result["snapshot_sha256"], catalog.sha(catalog.encode(snapshot)))
            self.assertNotIn(b"private-", catalog.encode(result))
            self.assertNotIn(b"test-uid", catalog.encode(result))
            snapshot["items"].reverse()
            again = observed.verify(NAMES, REGISTRY, snapshot, rows[::-1], study=doc)
            self.assertEqual(again["comparison_sha256"], result["comparison_sha256"])

    def test_cli_and_file_size_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cluster.json"
            args = arguments().parse_args(["verify-run", "--registry", REGISTRY, "--snapshot", str(path), *NAMES])
            snapshot = capture()
            path.write_bytes(catalog.encode(snapshot))
            rows = fixed(NAMES)
            stream = io.BytesIO(b"\n".join(catalog.encode(r) for r in rows))
            self.assertEqual(run(args, stream), observed.verify(NAMES, REGISTRY, snapshot, rows))
            path.write_bytes(b" " * observed.MAX_CAPTURE + b"{}")
            with self.assertRaises(ValueError):
                observed.read(path)

    def test_incomplete_duplicate_names_wrong_study_and_extra_resources(self):
        snapshot = capture()
        records = fixed(NAMES)
        items = snapshot["items"]
        for bad in (None, {}, dict(snapshot, metadata={"continue": "next"}),
                    dict(snapshot, metadata={"remainingItemCount": 1}), dict(snapshot, items=[]), dict(snapshot, items=items[:-1]),
                    dict(snapshot, items=items + items), dict(snapshot, items=items[:2] * 2),
                    dict(snapshot, items=[None] * len(items))):
            with self.assertRaises(ValueError):
                observed.verify(NAMES, REGISTRY, bad, records)
        for change in ({"parallelism": 2}, {"pull": "IfNotPresent"},
                       {"study": study.template(NAMES)}, {"arch": "other"}):
            with self.assertRaises(ValueError):
                observed.verify(NAMES, REGISTRY, snapshot, records, **change)
        for bad in (records[:1], records * 2, observations(study.template(NAMES)),
                    [dict(records[0], architecture="amd64"), records[1]]):
            with self.assertRaises(ValueError):
                observed.verify(NAMES, REGISTRY, snapshot, bad)

    def test_reject_runtime_drift_wrong_image_and_unrelated_owners(self):
        source = capture()
        records = fixed(NAMES)
        for path, value in [
            ("0.metadata.generation", 3), ("1.metadata.labels.extra", "unexpected"),
            ("0.metadata.annotations", {"test": "unapproved"}), ("1.metadata.annotations", {"test": "other"}),
            ("0.metadata.ownerReferences", [{}]), ("0.status.terminating", 1),
            ("1.status.containerStatuses.0.user", {}), ("1.status.containerStatuses.0.user.linux.supplementalGroups", {}),
            ("0.metadata.namespace", "different"), ("0.metadata.deletionTimestamp", "later"),
            ("0.status.failed", 1), ("0.status.succeeded", True), ("0.status.conditions", []),
            ("0.spec.backoffLimit", 1), ("0.spec.suspend", True), ("0.spec.managedBy", "other"),
            ("0.spec.template.spec.hostPID", True), ("1.spec.serviceAccountName", "default"),
            ("1.metadata.ownerReferences.0.uid", "different"), ("1.metadata.uid", "test-uid-mog-cds-customer-data"),
            ("1.status.phase", "Running"), ("1.status.containerStatuses.0.imageID", "unrelated"),
            ("1.status.containerStatuses.0.restartCount", 1), ("1.status.containerStatuses.0.user.linux.uid", 0),
            ("1.status.containerStatuses.0.user.linux.supplementalGroups", [0]),
            ("1.status.containerStatuses.0.state.terminated.exitCode", False),
            ("1.spec.nodeName", ""), ("1.spec.tolerations.0.key", "other"),
            ("1.spec.hostNetwork", True), ("1.spec.automountServiceAccountToken", True),
            ("1.spec.containers.0.resources.limits.memory", "1024Gi"), ("1.spec.containers.0.args", []),
            ("1.spec.containers.0.securityContext.allowPrivilegeEscalation", True),
            ("1.spec.volumes.0.emptyDir.medium", ""), ("1.spec.containers.0.env", []),
            ("1.spec.volumes.0.emptyDir.sizeLimit", "512GB"), ("1.spec.containers", []),
            ("1.spec.nodeSelector", {}), ("1.spec.dnsPolicy", "None"),
        ]:
            snap = deepcopy(source)
            obj = snap["items"]
            *keys, last = path.split(".")
            for key in keys:
                obj = obj[int(key) if key.isdigit() else key]
            obj[last] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                observed.verify(NAMES, REGISTRY, snap, records)


if __name__ == "__main__":
    unittest.main()
