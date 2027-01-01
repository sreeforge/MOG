"""Offline consistency checks for a settled, three-instance CloudNativePG capture."""
from datetime import datetime
from ipaddress import IPv4Address
import re

from lfe.catalog import encode, require, sha
from . import observed
from .topology import DATABASE, label, storage_class

PG = "postgresql.cnpg.io/v1"
CSI = "snapshot.storage.k8s.io/v1"
CLUSTER = "cnpg.io/cluster"
ROLE = "cnpg.io/instanceRole"


def instant(value):
    require(isinstance(value, str) and re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value), "utc-capture-time")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def contains(actual, wanted):
    """Allow defaulted map keys, never missing values or reordered/extra array elements."""
    if isinstance(wanted, dict):
        require(isinstance(actual, dict), "database-fields")
        for k, v in wanted.items():
            contains(actual[k], v)
    elif isinstance(wanted, list):
        require(isinstance(actual, list) and len(actual) == len(wanted), "database-list")
        for a, b in zip(actual, wanted):
            contains(a, b)
    else:
        observed.same(actual, wanted, "database-drift")


def cluster_state(obj, goal):
    spec, status = obj["spec"], obj["status"]
    contains(spec, goal)
    require(not any(spec.get(k) for k in ("replica", "externalClusters", "walStorage", "tablespaces",
                                           "plugins", "imageCatalogRef", "enableAlterSystem")),
            "unsupported-database-shape")
    require(not any(status.get(k) for k in ("danglingPVC", "initializingPVC", "resizingPVC",
                                            "unusablePVC", "divergedInstances")),
            "database-repair")
    for field in ("instances", "readyInstances", "pvcCount"):
        observed.same(status[field], goal["instances"], "instance-count")
    ready, = [c for c in status["conditions"] if c["type"] == "Ready"]
    require(ready["status"] == "True" and
            ready.get("observedGeneration", obj["metadata"]["generation"]) == obj["metadata"]["generation"],
            "database-unready")
    writer = status["currentPrimary"]
    names = set(status["instanceNames"])
    require(len(names) == len(status["instanceNames"]) == goal["instances"]
            and all(re.fullmatch(DATABASE + r"-[1-9][0-9]*", n) for n in names)
            and status["targetPrimary"] == writer and writer in names
            and status["writeService"] == DATABASE + "-rw"
            and len(status["healthyPVC"]) == len(names) and set(status["healthyPVC"]) == names
            and set(status["instancesReportedState"]) == names, "database-membership")
    return names, writer


def instance(pod, cluster, primary, image):
    observed.owner(pod, cluster)
    meta, spec, status = pod["metadata"], pod["spec"], pod["status"]
    name = meta["name"]
    reported = cluster["status"]["instancesReportedState"][name]
    role = "primary" if primary else "replica"
    labels = meta["labels"]
    require(labels[CLUSTER] == DATABASE and labels[ROLE] == role
            and labels.get("role", role) == role and reported["isPrimary"] is primary
            and reported.get("ip", status["podIP"]) == status["podIP"], "inconsistent-role")
    if "timeLineID" in reported:
        observed.same(reported["timeLineID"], cluster["status"]["timelineID"], "timeline")
    ready, = [c for c in status["conditions"] if c["type"] == "Ready"]
    require(status["phase"] == "Running" and ready["status"] == "True"
            and not any(spec.get(k) for k in ("hostNetwork", "hostPID", "hostIPC", "ephemeralContainers")),
            "database-pod")
    db, = spec["containers"]
    running, = status["containerStatuses"]
    require(db["name"] == running["name"] == "postgres" and db["image"] == image
            and running["ready"] is True and "running" in running["state"]
            and running["imageID"].split("@")[-1] == image.split("@")[-1], "operand-image")
    mount, = [v for v in spec["volumes"] if "persistentVolumeClaim" in v]
    source = mount["persistentVolumeClaim"]
    actual, = [m for m in db["volumeMounts"] if m["name"] == mount["name"]]
    require(source["claimName"] == name and not source.get("readOnly") and not actual.get("readOnly")
            and actual["mountPath"] == "/var/lib/postgresql/data", "database-claim")
    require(isinstance(spec["nodeName"], str) and spec["nodeName"], "database-node")
    return spec["nodeName"], str(IPv4Address(status["podIP"]))


def writer_path(records, cluster, pod, now):
    ns, name = pod["metadata"]["namespace"], pod["metadata"]["name"]
    lease = records.pop(("coordination.k8s.io/v1", "Lease", ns, DATABASE))
    spec = lease["spec"]
    params = cluster["spec"]["primaryLease"]
    age = (now - instant(spec["renewTime"])).total_seconds()
    require(spec["holderIdentity"] == name and spec["leaseDurationSeconds"] == params["leaseDurationSeconds"]
            and 0 <= age < params["renewDeadlineSeconds"], "lease-observation")
    service = records.pop(("v1", "Service", ns, DATABASE + "-rw"))
    spec = service["spec"]
    selector = spec["selector"]
    port, = spec["ports"]
    require(spec["type"] == "ClusterIP" and not spec.get("externalIPs")
            and not spec.get("publishNotReadyAddresses")
            and selector[CLUSTER] == DATABASE
            and (selector.get(ROLE) == "primary" or selector.get("role") == "primary")
            and all(pod["metadata"]["labels"].get(k) == v for k, v in selector.items())
            and port["protocol"] == "TCP" and port["port"] == 5432
            and (port["targetPort"] == 5432 or any(
                p.get("name") == port["targetPort"] and p["containerPort"] == 5432
                for p in pod["spec"]["containers"][0].get("ports", []))), "writer-service")
    observed.endpoints(records, service, [pod])
    return int(age * 1000)


def snapshot(records, ns, goal, handles, copy_id, driver, now):
    """Tie one completed, cold, single-PGDATA snapshot back to a retained CSI volume."""
    backup = records.pop((PG, "Backup", ns, label("copy-" + label(copy_id))))
    contains(backup["spec"], dict(cluster=dict(name=DATABASE), method="volumeSnapshot",
                                  target="prefer-standby", online=False))
    state = backup["status"]
    require(state["phase"] == "completed" and state["method"] == "volumeSnapshot"
            and state.get("online", False) is False and not state.get("error")
            and instant(state["startedAt"]) <= instant(state["stoppedAt"]) <= now, "backup")
    data, = state["snapshotBackupStatus"]["elements"]
    require(data["type"] == "PG_DATA", "snapshot-kind")
    snap = records.pop((CSI, "VolumeSnapshot", ns, data["name"]))
    klass = goal["backup"]["volumeSnapshot"]["className"]
    source = state["instanceID"]["podName"]
    rules = records.pop((CSI, "VolumeSnapshotClass", None, klass))
    require(rules["deletionPolicy"] == "Retain" and rules["driver"] == driver
            and not snap["metadata"].get("ownerReferences")
            and snap["metadata"]["labels"]["cnpg.io/onlineBackup"] == "false"
            and snap["spec"]["volumeSnapshotClassName"] == klass
            and snap["spec"]["source"] == dict(persistentVolumeClaimName=source)
            and snap["status"]["restoreSize"] == goal["storage"]["size"], "snapshot-origin")
    content_name = snap["status"]["boundVolumeSnapshotContentName"]
    content = records.pop((CSI, "VolumeSnapshotContent", None, content_name))
    for item in (content, snap):
        require(item["status"]["readyToUse"] is True and not item["status"].get("error"),
                "snapshot-unavailable")
    spec = content["spec"]
    ref = spec["volumeSnapshotRef"]
    require((ref["namespace"], ref["name"], ref["uid"]) ==
            (ns, data["name"], snap["metadata"]["uid"])
            and spec["deletionPolicy"] == "Retain" and spec["driver"] == driver
            and spec["volumeSnapshotClassName"] == klass
            and spec["source"] == dict(volumeHandle=handles[source])
            and content["status"]["snapshotHandle"], "snapshot-binding")


def verify(expected, capture, *, driver, at, copy_id=None):
    """Require the independently reviewed plan, CSI identity and UTC capture time."""
    now = instant(at)
    storage_class(driver)
    records = observed.index(capture)
    namespace, policy, desired = expected["items"]
    ns = namespace["metadata"]["name"]
    labels = records.pop(observed.key(namespace))["metadata"]["labels"]
    contains(labels, namespace["metadata"]["labels"])
    require("istio.io/rev" not in labels, "database-injection")
    observed.same(records.pop(observed.key(policy))["spec"], policy["spec"], "ingress-policy")
    obj = records.pop(observed.key(desired))
    goal = desired["spec"]
    names, writer = cluster_state(obj, goal)
    claims = dict(storageClassName=goal["storage"]["storageClass"], volumeMode="Filesystem",
                  accessModes=["ReadWriteOnce"], resources=dict(requests=dict(storage=goal["storage"]["size"])))
    nodes, addresses, handles = set(), set(), {}
    for name in sorted(names):
        pod = records.pop(("v1", "Pod", ns, name))
        node, ip = instance(pod, obj, name == writer, goal["imageName"])
        nodes.add(node)
        addresses.add(ip)
        claim = records.pop(("v1", "PersistentVolumeClaim", ns, name))
        require(claim["metadata"]["labels"][CLUSTER] == DATABASE, "claim-scope")
        handles[name] = observed.bound(claim, claims, records, driver)
        if name == writer:
            age = writer_path(records, obj, pod, now)
    require(len(nodes) == len(addresses) == len(set(handles.values())) == len(names), "placement")
    if copy_id is not None:
        snapshot(records, ns, goal, handles, copy_id, driver, now)
    require(not records, "unexpected-records")
    return dict(revision="mog.database-observation/v1", plan_sha256=sha(encode(expected)),
                capture_sha256=sha(encode(capture)), observed_at=at, lease_age_ms=age,
                instances=len(names), nodes=len(nodes), retained_volumes=len(handles),
                driver=driver, snapshot_copy_id=copy_id, matches=True, authenticated=False,
                cluster_checked=False, replication_verified=False, restore_tested=False,
                operational_authority=False)
