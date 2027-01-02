"""Synthetic Kubernetes records and local self-checks. No cluster or equipment access."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from gridcore import inventory, kubernetes, selfcheck, verification
from gridcore.topology import Plan
from lfe.catalog import encode
from tests.test_gridcore_deploy import API, doc
from tests.test_hardware_twin_program import command

AT = "2027-01-01T12:01:00Z"
START = "2027-01-01T12:00:00Z"
END = "2027-01-01T12:00:08Z"


def capture(shared=False, arch="arm64"):
    pin = inventory.fingerprint()
    plan = kubernetes.self_check(Plan.infrastructure(doc(shared), arch), API, pin)
    saved = deepcopy(plan)
    ns, sa, net, job = saved["items"]
    for i, item in enumerate(saved["items"]):
        item["metadata"].update(uid="sample-" + str(i), resourceVersion=str(i+1))
    ns["metadata"]["labels"]["kubernetes.io/metadata.name"] = ns["metadata"]["name"]
    ns.update(status=dict(phase="Active"))
    del net["spec"]["egress"]
    job["metadata"].update(generation=2)
    name, uid = job["metadata"]["name"], job["metadata"]["uid"]
    labels = {"batch.kubernetes.io/controller-uid":uid, "batch.kubernetes.io/job-name":name}
    job["spec"].update(suspend=False, selector={"matchLabels":{"batch.kubernetes.io/controller-uid":uid}},
                       completionMode="NonIndexed")
    job["status"] = dict(succeeded=1, startTime=START, completionTime=END, conditions=[
        dict(type="Suspended", status="False"), dict(type="Complete", status="True")])
    template = job["spec"]["template"]
    template["metadata"]["labels"].update(labels)
    owner = dict(apiVersion="batch/v1", kind="Job", name=name, controller=True, uid=uid)
    pod = dict(apiVersion="v1", kind="Pod", metadata=dict(name=name+"-p", uid="sample-execution",
        namespace=ns["metadata"]["name"], ownerReferences=[owner], labels=deepcopy(template["metadata"]["labels"])),
        spec=deepcopy(template["spec"]))
    pod["spec"].update(nodeName="private-node", serviceAccount=sa["metadata"]["name"],
                       schedulerName="default-scheduler", dnsPolicy="ClusterFirst")
    ended = dict(exitCode=0, reason="Completed", startedAt=START, finishedAt=END)
    status = dict(name="verify", image=API, imageID=API, ready=False, restartCount=0, state=dict(terminated=ended),
                  user=dict(linux=dict(uid=65532, gid=65532, supplementalGroups=[65532])))
    pod["status"] = dict(phase="Succeeded", startTime=START, containerStatuses=[status])
    saved["items"].append(pod)
    output = dict(job_uid=uid, pod_uid=pod["metadata"]["uid"], container="verify", record=selfcheck.verify(pin))
    return plan, dict(revision=verification.REVISION, snapshot=saved, output=output)


class Verification(unittest.TestCase):
    def test_scoped_status_and_receipt(self):
        for shared in (True, False):
            for arch in ("arm64", "amd64"):
                plan, run = capture(shared, arch)
                prior = deepcopy(run)
                result = verification.verify(plan, run, at=AT)
                self.assertTrue(result["matches"])
                for field in ("authenticated", "image_checked", "cluster_checked", "network_enforcement_verified",
                              "operational_authority", "changes_applied"):
                    self.assertIs(result[field], False)
                self.assertNotIn("private-node", str(result))
                self.assertNotIn("sample-execution", str(result))
                self.assertEqual(run, prior)
                self.assertEqual(result["program_receipt"], run["output"]["record"]["receipt"])

    def test_fail_closed_on_unsettled_unbound_or_different_evidence(self):
        plan, run = capture()
        for at in ("bad", "2027-01-01T12:00:07Z", "2027-01-01T12:15:09Z", None):
            with self.assertRaises(ValueError):
                verification.verify(plan, run, at=at)
        verification.verify(plan, run, at="2027-01-01T12:15:08Z")
        for path, value in (
            ("revision", "v2"), ("snapshot metadata", {"continue":"next"}),
            ("output job_uid", "elsewhere"), ("output pod_uid", "elsewhere"),
            ("output container", "sidecar"), ("output record changes_applied", True),
            ("output record receipt", "d"*64),
            ("0 status phase", "Terminating"), ("0 metadata labels istio-injection", "enabled"),
            ("1 automountServiceAccountToken", True), ("1 secrets", [{"name":"hidden"}]),
            ("2 spec egress", [{}]), ("2 spec podSelector", {"matchLabels":{"subset":"true"}}),
            ("3 spec template spec containers 0 imagePullPolicy", "Always"),
            ("3 spec template spec volumes", [{"name":"private"}]), ("3 spec suspend", True),
            ("3 status failed", 1), ("3 metadata generation", 3), ("3 status conditions 0 status", "True"),
            ("3 status uncountedTerminatedPods", {"failed":["id"]}),
            ("4 metadata annotations", {"other":"different"}), ("4 metadata ownerReferences 0 controller", False),
            ("4 metadata ownerReferences 0 uid", "other"), ("4 spec hostNetwork", True),
            ("4 spec serviceAccount", "default"), ("4 spec automountServiceAccountToken", True),
            ("4 spec containers 0 args", ["serve"]), ("4 spec volumes", []),
            ("4 spec containers 0 securityContext readOnlyRootFilesystem", False),
            ("4 spec nodeSelector kubernetes.io/arch", "amd64"), ("4 spec initContainers", [{}]),
            ("4 status phase", "Failed"), ("4 status containerStatuses 0 imageID", "different"),
            ("4 status containerStatuses 0 user linux supplementalGroups", [0]),
            ("4 status containerStatuses 0 restartCount", 1),
            ("4 status containerStatuses 0 lastState", {"terminated":{}}),
            ("4 status containerStatuses 0 state terminated signal", 1),
            ("4 status containerStatuses 0 state terminated exitCode", 2),
            ("4 status containerStatuses 0 state terminated finishedAt", AT),
        ):
            with self.subTest(path=path):
                altered = deepcopy(run)
                target = altered["snapshot"]["items"] if path[0].isdigit() else altered
                *parents, key = path.split()
                for k in parents:
                    target = target[int(k) if k.isdigit() else k]
                target[key] = value
                with self.assertRaises(ValueError):
                    verification.verify(plan, altered, at=AT)
        for index in range(5):
            missing = deepcopy(run)
            missing["snapshot"]["items"].pop(index)
            with self.assertRaises((KeyError, ValueError)):
                verification.verify(plan, missing, at=AT)
        for i in (2, 4):
            extra = deepcopy(run)
            item = deepcopy(extra["snapshot"]["items"][i])
            item["metadata"].update(uid="new", name="additional")
            extra["snapshot"]["items"].append(item)
            with self.assertRaises(ValueError):
                verification.verify(plan, extra, at=AT)

    def test_command_is_an_offline_comparison_only(self):
        plan, run = capture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            settings = root/"settings.json"
            settings.write_bytes(encode(doc(False)))
            settings.chmod(0o600)
            args = ("gridcore.deploy","self-check","--arch","arm64","--bundle",str(root),
                    "--image",API,"--code",inventory.fingerprint())
            result = command(*args,"--observe","--observed-at",AT,data=encode(run))
            self.assertEqual(result, verification.verify(plan, run, at=AT))
            command(*args,"--observe",data=encode(run),held=True)
            command(*args,"--observed-at",AT,data=encode(run),held=True)
            command(*args,"--observe","--observed-at",AT,data=encode(plan),held=True)
            command(*args,"--observe","--observed-at",AT,data=encode(dict(run, output=None)),held=True)
