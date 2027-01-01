"""Selected controller records. Synthetic fixtures never imply running Kubernetes or storage."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from gridcore import kubernetes, storage_records as checks
from lfe.catalog import decode, encode
from lfe.kubernetes import resource
from test_gridcore_deploy import CLASS, PG, doc, kind, plan
from test_gridcore_observed import DRIVER, first, reference

AT = "2027-01-01T00:00:12Z"
RENEW = "2027-01-01T00:00:10.500000Z"
SNAPSHOT = "retained-snapshots"


def fixture(copy=False):
    p = plan(True)
    ns = p.db_namespace
    goal = kubernetes.database(p, CLASS, PG, SNAPSHOT if copy else None)
    records = deepcopy(goal)
    rows = records["items"]
    for i, row in enumerate(rows):
        row["metadata"]["uid"] = "object-" + str(i)

    def add(api, key, name, *, cluster_scope=False, labels=None, parent=None, **data):
        obj = resource(api, key, name, None if cluster_scope else ns, **data)
        meta = obj["metadata"]
        meta["uid"] = "object-" + str(len(rows))
        if parent:
            meta["ownerReferences"] = reference(parent)
        if labels:
            meta["labels"] = labels
        rows.append(obj)
        return obj

    cluster = kind(records, "Cluster")
    cluster["metadata"]["generation"] = 4
    names = ["grid-1", "grid-2", "grid-3"]
    writer = names[0]
    states = {}
    ready = dict(type="Ready", status="True", reason="ClusterIsReady", lastTransitionTime=RENEW,
                 observedGeneration=4, message="Synthetic")
    cluster["status"] = dict(instances=3, readyInstances=3, pvcCount=3, instanceNames=names.copy(),
                             healthyPVC=names.copy(), currentPrimary=writer, targetPrimary=writer,
                             instancesReportedState=states, timelineID=2, writeService="grid-rw",
                             conditions=[ready])
    for i, name in enumerate(names):
        labels = {checks.CLUSTER: "grid", checks.ROLE: "primary" if i == 0 else "replica"}
        ip = "192.0.2." + str(i + 1)
        states[name] = dict(isPrimary=i == 0, ip=ip, timeLineID=2)
        volume = dict(name="pgdata", persistentVolumeClaim=dict(claimName=name))
        container = dict(name="postgres", image=PG, volumeMounts=[dict(
            name="pgdata", mountPath="/var/lib/postgresql/data")])
        result = dict(name="postgres", image=PG, imageID=PG, ready=True,
                      restartCount=0, state=dict(running={}))
        pod = add("v1", "Pod", name, parent=cluster, labels=labels,
                  spec=dict(nodeName="host-" + str(i), volumes=[volume], containers=[container]),
                  status=dict(phase="Running", podIP=ip, containerStatuses=[result],
                              conditions=[dict(type="Ready", status="True")]))
        if i == 0:
            primary = pod
        size = dict(storage="32Gi")
        shape = dict(storageClassName=CLASS, accessModes=["ReadWriteOnce"], volumeMode="Filesystem")
        pv = "volume-" + name
        claim = add("v1", "PersistentVolumeClaim", name, labels={checks.CLUSTER: "grid"},
                    spec=dict(**shape, resources=dict(requests=size.copy()), volumeName=pv),
                    status=dict(phase="Bound", capacity=size.copy()))
        binding = dict(name=name, namespace=ns, uid=claim["metadata"]["uid"])
        add("v1", "PersistentVolume", pv, cluster_scope=True, status=dict(phase="Bound"),
            spec=dict(**shape, capacity=size.copy(), claimRef=binding,
                      persistentVolumeReclaimPolicy="Retain",
                      csi=dict(driver=DRIVER, volumeHandle="disk-" + name)))
    add("coordination.k8s.io/v1", "Lease", "grid",
        spec=dict(holderIdentity=writer, leaseDurationSeconds=15, renewTime=RENEW))
    port = dict(name="postgres", port=5432, protocol="TCP")
    service = add("v1", "Service", "grid-rw", spec=dict(
        type="ClusterIP", clusterIP="192.0.2.70", ports=[dict(**port, targetPort=5432)],
        selector={checks.CLUSTER: "grid", checks.ROLE: "primary"}))
    target = dict(kind="Pod", namespace=ns, name=writer, uid=primary["metadata"]["uid"])
    add("discovery.k8s.io/v1", "EndpointSlice", "grid-rw-example", parent=service, addressType="IPv4",
        labels={"kubernetes.io/service-name": "grid-rw",
                "endpointslice.kubernetes.io/managed-by": "endpointslice-controller.k8s.io"}, ports=[port],
        endpoints=[dict(addresses=[primary["status"]["podIP"]], conditions=dict(ready=True),
                        targetRef=target)])
    if copy:
        add(checks.PG, "Backup", "copy-drill", spec=kubernetes.snapshot(p, "drill")["spec"],
            status=dict(method="volumeSnapshot", phase="completed", online=False, majorVersion=17,
                        startedAt="2026-12-31T23:57:00Z", stoppedAt="2026-12-31T23:58:00Z",
                        instanceID=dict(podName=names[1]), snapshotBackupStatus=dict(
                            elements=[dict(type="PG_DATA", name="retained")])))
        add(checks.CSI, "VolumeSnapshotClass", SNAPSHOT, cluster_scope=True,
            driver=DRIVER, deletionPolicy="Retain")
        snap = add(checks.CSI, "VolumeSnapshot", "retained", labels={"cnpg.io/onlineBackup": "false"},
                   spec=dict(volumeSnapshotClassName=SNAPSHOT, source=dict(persistentVolumeClaimName=names[1])),
                   status=dict(readyToUse=True, restoreSize="32Gi", boundVolumeSnapshotContentName="copy"))
        binding = dict(name="retained", namespace=ns, uid=snap["metadata"]["uid"])
        add(checks.CSI, "VolumeSnapshotContent", "copy", cluster_scope=True,
            spec=dict(deletionPolicy="Retain", driver=DRIVER, volumeSnapshotClassName=SNAPSHOT,
                      volumeSnapshotRef=binding, source=dict(volumeHandle="disk-" + names[1])),
            status=dict(readyToUse=True, snapshotHandle="retained-copy", restoreSize=32 * 1024**3))
    return goal, records, dict(driver=DRIVER, at=AT, copy_id="drill" if copy else None)

class DatabaseCapture(unittest.TestCase):
    def test_consistent_but_unauthenticated(self):
        for copy in (False, True):
            goal, records, opts = fixture(copy)
            raw = encode(records)
            value = checks.verify(goal, records, **opts)
            self.assertEqual((value["nodes"], value["lease_age_ms"], value["retained_volumes"]),
                             (3, 1500, 3))
            self.assertEqual(value["snapshot_copy_id"], opts["copy_id"])
            self.assertFalse(any(value[k] for k in ("cluster_checked", "authenticated",
                                                    "restore_tested", "replication_verified",
                                                    "operational_authority")))
            self.assertEqual(encode(records), raw)
            self.assertEqual(value, checks.verify(goal, decode(raw), **opts))

    def refused(self, kind_name, keys, value):
        goal, snapshot, opts = fixture(True)
        item = first(snapshot, kind_name)
        for key in keys[:-1]:
            item = item[key]
        item[keys[-1]] = value
        with self.subTest(kind=kind_name, path=keys), self.assertRaises((ValueError, KeyError)):
            checks.verify(goal, snapshot, **opts)

    def test_cluster_drift_and_handover(self):
        for path, value in [
            (["spec", "instances"], 1),
            (["spec", "postgresql", "synchronous", "dataDurability"], "preferred"),
            (["spec", "probes", "liveness", "isolationCheck", "enabled"], False),
            (["spec", "managed", "roles", 0, "superuser"], True),
            (["status", "conditions", 0, "observedGeneration"], 2),
            (["status", "conditions", 0, "status"], "Unknown"),
            (["status", "targetPrimary"], "grid-2"),
            (["status", "readyInstances"], 2),
            (["status", "divergedInstances"], {"grid-3": {}}),
            (["status", "instancesReportedState", "grid-3", "isPrimary"], True),
            (["status", "instancesReportedState", "grid-2", "timeLineID"], 1),
        ]:
            self.refused("Cluster", path, value)
        self.refused("Lease", ["spec", "holderIdentity"], "grid-3")
        for changed in ["2027-01-01T00:00:02Z", "2027-01-01T00:01:00Z", "yesterday"]:
            self.refused("Lease", ["spec", "renewTime"], changed)
        self.refused("Service", ["spec", "type"], "LoadBalancer")
        self.refused("Service", ["spec", "ports", 0, "targetPort"], 4444)
        self.refused("Service", ["spec", "selector", checks.ROLE], "replica")
        for path, value in [
            (["targetRef", "uid"], "old-writer"), (["addresses"], ["192.0.2.2"]),
            (["conditions", "terminating"], True), (["conditions", "ready"], False)
        ]:
            self.refused("EndpointSlice", ["endpoints", 0, *path], value)
        self.refused("EndpointSlice", ["metadata", "ownerReferences", 0, "uid"], "other")

    def test_claim_and_instance_identity(self):
        self.refused("Pod", ["status", "containerStatuses", 0, "imageID"], "unverified")
        self.refused("Pod", ["spec", "nodeName"], "host-1")
        self.refused("Pod", ["spec", "volumes", 0, "persistentVolumeClaim", "claimName"], "grid-2")
        self.refused("Pod", ["spec", "hostNetwork"], True)
        self.refused("PersistentVolumeClaim", ["status", "phase"], "Lost")
        self.refused("PersistentVolume", ["spec", "persistentVolumeReclaimPolicy"], "Delete")
        self.refused("PersistentVolume", ["spec", "csi", "volumeHandle"], "disk-grid-2")
        self.refused("PersistentVolume", ["spec", "csi", "readOnly"], True)

    def test_snapshot_custody(self):
        self.refused("Backup", ["status", "phase"], "running")
        self.refused("Backup", ["status", "online"], True)
        self.refused("Backup", ["status", "stoppedAt"], "2028-01-01T00:00:00Z")
        self.refused("Backup", ["status", "instanceID", "podName"], "grid-1")
        self.refused("VolumeSnapshot", ["metadata", "ownerReferences"], [{"name": "grid"}])
        self.refused("VolumeSnapshot", ["status", "restoreSize"], "4Gi")
        self.refused("VolumeSnapshot", ["status", "error"], {"message": "failed"})
        self.refused("VolumeSnapshotClass", ["deletionPolicy"], "Delete")
        self.refused("VolumeSnapshotContent", ["status", "readyToUse"], False)
        self.refused("VolumeSnapshotContent", ["spec", "deletionPolicy"], "Delete")
        self.refused("VolumeSnapshotContent", ["spec", "volumeSnapshotRef", "uid"], "old")
        self.refused("VolumeSnapshotContent", ["spec", "source", "volumeHandle"], "disk-grid-1")

    def test_command_rejects_incomplete_or_extra_evidence(self):
        goal, records, _ = fixture(True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            settings = root / "settings.json"
            settings.write_bytes(encode(doc(True)))
            settings.chmod(0o600)
            base = [sys.executable, "-B", "-S", "-m", "gridcore.deploy", "database", "--bundle",
                    str(root), "--arch", "arm64", "--database-image", PG, "--storage-class", CLASS,
                    "--snapshot-class", SNAPSHOT]
            flags = ["--observe", "--csi-driver", DRIVER, "--observed-at", AT, "--copy-id", "drill"]
            result = subprocess.run([*base, *flags], input=encode(records), capture_output=True, check=True)
            self.assertTrue(decode(result.stdout)["matches"])
            for args, data in [(flags[:-2], records), (flags[:-4], records), (flags[1:], records),
                               (flags, goal), (flags, dict(records, metadata={"continue": "more"})),
                               (flags, dict(records, items=records["items"][:-1]))]:
                reject = subprocess.run([*base, *args], input=encode(data), capture_output=True)
                self.assertEqual((reject.returncode, reject.stdout), (2, b""))
                self.assertNotIn(b"grid-1", reject.stderr)
