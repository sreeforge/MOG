"""Compare selected Kubernetes records offline. A capture cannot authenticate its collector."""
from copy import deepcopy
from ipaddress import IPv4Address

from contingency.deploy import pinned_digest
from lfe.catalog import encode, require, sha
from lfe.observed import UID, complete_list, defaults, same
from .topology import APP, LABEL, storage_class


def key(item):
    meta = item["metadata"]
    return item["apiVersion"], item["kind"], meta.get("namespace"), meta["name"]


def index(capture):
    complete_list(capture)
    records = {}
    seen = set()
    for item in capture["items"]:
        meta = item["metadata"]
        uid = meta["uid"]
        k = key(item)
        require(all(isinstance(x, str) and x for x in (k[0], k[1], k[3], uid))
                and UID.fullmatch(uid) and uid not in seen and k not in records
                and "deletionTimestamp" not in meta, "record-identity")
        seen.add(uid)
        records[k] = item
    return records


def owner(child, parent):
    ref, = child["metadata"]["ownerReferences"]
    require(ref["controller"] is True and ref["uid"] == parent["metadata"]["uid"]
            and (ref["apiVersion"], ref["kind"], ref["name"]) ==
            (parent["apiVersion"], parent["kind"], parent["metadata"]["name"]), "controller")


def bound(claim, expected, records, driver):
    meta, spec = claim["metadata"], claim["spec"]
    pv = records.pop(("v1", "PersistentVolume", None, spec["volumeName"]))
    backing = pv["spec"]
    target = backing["claimRef"]
    require((target["namespace"], target["name"], target["uid"]) ==
            (meta["namespace"], meta["name"], meta["uid"]), "claim-reference")
    require(claim["status"]["phase"] == pv["status"]["phase"] == "Bound"
            and backing["persistentVolumeReclaimPolicy"] == "Retain"
            and backing["csi"]["driver"] == driver and not backing["csi"].get("readOnly"),
            "retained-storage")
    for field in ("accessModes", "volumeMode", "storageClassName"):
        same(spec[field], expected[field], "claim-shape")
        same(backing[field], expected[field], "volume-shape")
    size = expected["resources"]["requests"]["storage"]
    require(spec["resources"]["requests"]["storage"] == size
            and claim["status"]["capacity"]["storage"] == backing["capacity"]["storage"] == size,
            "storage-size")
    handle = backing["csi"]["volumeHandle"]
    require(isinstance(handle, str) and handle, "storage-handle")
    return handle


def endpoints(records, service, pods):
    """Reconcile the complete set of ready IPv4 backends across the supplied slices."""
    ns, name = (service["metadata"][k] for k in ("namespace", "name"))
    spec = service["spec"]
    port, = spec["ports"]
    cluster_ip = spec["clusterIP"]
    require(type(cluster_ip) is str and str(IPv4Address(cluster_ip)) == cluster_ip
            and spec.get("clusterIPs", [cluster_ip]) == [cluster_ip]
            and spec.get("internalTrafficPolicy", "Cluster") == "Cluster", "service-routing")
    expected = {}
    addresses = {cluster_ip}
    for pod in pods:
        meta = pod["metadata"]
        address = pod["status"]["podIP"]
        require(type(address) is str and str(IPv4Address(address)) == address
                and address not in addresses, "endpoint-address")
        addresses.add(address)
        expected[meta["uid"]] = (meta["name"], address, pod["spec"]["nodeName"])
    found = set()
    for key in list(records):
        if key[:3] != ("discovery.k8s.io/v1", "EndpointSlice", ns):
            continue
        route = records.pop(key)
        owner(route, service)
        labels = route["metadata"]["labels"]
        actual, = route["ports"]
        require(route["addressType"] == "IPv4"
                and labels["kubernetes.io/service-name"] == name
                and labels["endpointslice.kubernetes.io/managed-by"] == "endpointslice-controller.k8s.io"
                and actual.get("name") == port.get("name") and actual["protocol"] == "TCP"
                and actual["port"] == port["port"], "slice-route")
        for peer in route["endpoints"]:
            conditions, target = peer["conditions"], peer["targetRef"]
            uid = target["uid"]
            require(uid in expected and target["kind"] == "Pod" and target["namespace"] == ns
                    and conditions["ready"] is True and conditions.get("serving", True) is True
                    and conditions.get("terminating", False) is False, "endpoint-target")
            pod_name, address, node = expected[uid]
            require(target["name"] == pod_name and peer["addresses"] == [address]
                    and peer.get("nodeName", node) == node, "endpoint-placement")
            # A destination may be repeated across slices. Count the checked Pod only once.
            found.add(uid)
    require(found == set(expected), "missing-endpoints")
    return len(found)


def image(status, expected):
    require(status["ready"] is True and "running" in status["state"]
            and status["imageID"].split("@")[-1] == pinned_digest(expected), "observed-image")


def app_container(container, expected):
    actual = deepcopy(container)
    defaults(actual, dict(terminationMessagePath="/dev/termination-log", terminationMessagePolicy="File"),
             "termination-message")
    for field in ("startupProbe", "readinessProbe", "livenessProbe"):
        defaults(actual[field], dict(successThreshold=1, initialDelaySeconds=0), "probe-default")
    same(actual, expected, "application-drift")


def workload(target, expected, proxy=None):
    require(target["metadata"]["labels"][LABEL] == APP, "pod-selector")
    spec = target["spec"]
    for field in ("serviceAccountName", "automountServiceAccountToken", "enableServiceLinks",
                  "nodeSelector", "securityContext", "restartPolicy", "terminationGracePeriodSeconds",
                  "topologySpreadConstraints"):
        same(spec.get(field), expected.get(field), "pod-contract")
    for field in ("hostPID", "hostNetwork", "hostIPC", "shareProcessNamespace", "hostAliases",
                  "ephemeralContainers", "runtimeClassName", "dnsConfig"):
        require(not spec.get(field), "pod-isolation")
    volumes = {v["name"]: v for v in spec["volumes"]}
    require(len(volumes) == len(spec["volumes"]), "repeated-volume")
    for volume in expected["volumes"]:
        same(volumes.pop(volume["name"]), volume, "unexpected-mount")
    # Accept a CNI validator and either a conventional or restartable init sidecar.
    regular = spec["containers"]
    init = spec.get("initContainers", [])
    app, = [c for c in regular if c["name"] == "mog"]
    app_container(app, expected["containers"][0])
    additions = [c for c in regular if c is not app] + init
    if not proxy:
        require(not additions and not volumes, "unexpected-injection")
        return
    require(len(additions) in (1, 2) and
            sorted(c["name"] for c in additions) in (["istio-proxy"], ["istio-proxy", "istio-validation"]),
            "mesh-containers")
    for volume in volumes.values():
        require(len(volume) == 2 and set(volume) & {"emptyDir", "configMap", "projected", "downwardAPI"},
                "mesh-volume")
        for src in volume.get("projected", {}).get("sources", []):
            require(len(src) == 1 and set(src) & {"serviceAccountToken", "configMap", "downwardAPI"},
                    "mesh-projection")
    for container in additions:
        security = container["securityContext"]
        require(container["image"] == proxy and security.get("privileged", False) is False and
                security["allowPrivilegeEscalation"] is False and security["readOnlyRootFilesystem"] is True
                and "ALL" in security["capabilities"]["drop"] and not security["capabilities"].get("add")
                and all(m["name"] in volumes for m in container.get("volumeMounts", [])),
                "mesh-privilege")
        if container["name"] == "istio-validation":
            require(container in init and "restartPolicy" not in container, "mesh-init")
        elif container in init:
            require(container.get("restartPolicy") == "Always", "mesh-sidecar")


def process(pod, parent, expected, proxy):
    owner(pod, parent)
    workload(pod, expected, proxy)
    status = pod["status"]
    ready, = [c for c in status["conditions"] if c["type"] == "Ready"]
    require(status["phase"] == "Running" and ready["status"] == "True", "unready-pod")
    rows = status["containerStatuses"] + status.get("initContainerStatuses", [])
    reported = {c["name"]: c for c in rows}
    actual = pod["spec"]["containers"] + pod["spec"].get("initContainers", [])
    require(len(rows) == len(actual) == len(reported)
            and set(reported) == {c["name"] for c in actual}, "statuses")
    image(reported["mog"], expected["containers"][0]["image"])
    if proxy:
        image(reported["istio-proxy"], proxy)
        if "istio-validation" in reported:
            init = reported["istio-validation"]
            require(init["state"]["terminated"]["exitCode"] == 0
                    and init["imageID"].split("@")[-1] == pinned_digest(proxy), "mesh-validation")
    node = pod["spec"]["nodeName"]
    require(isinstance(node, str) and node, "unscheduled")
    return node


def rollout(obj, replicas):
    spec, state = obj["spec"], obj["status"]
    require(state["observedGeneration"] == obj["metadata"]["generation"], "stale-rollout")
    same(spec["replicas"], replicas, "desired-size")
    for field in ("replicas", "readyReplicas", "availableReplicas"):
        same(state[field], replicas, "rollout")


def verify(expected, capture, *, driver=None, proxy=None):
    """Supply the reviewed service plan, a complete selected List and independent pins."""
    records = index(capture)
    items = expected["items"]
    local = any(i["kind"] == "PersistentVolumeClaim" for i in items)
    mesh = any(i["kind"] == "PeerAuthentication" for i in items)
    require(local == (driver is not None) and mesh == (proxy is not None), "profile-mismatch")
    if local:
        storage_class(driver)
    if mesh:
        pinned_digest(proxy)
    volumes = set()
    for item in items:
        obj = records.pop(key(item))
        kind = item["kind"]
        spec, goal = obj.get("spec", {}), item.get("spec", {})
        if kind == "Namespace":
            labels = obj["metadata"]["labels"]
            for k, v in item["metadata"]["labels"].items():
                same(labels[k], v, "namespace-label")
            require(("istio-injection" not in labels) if mesh else "istio.io/rev" not in labels,
                    "injection-labels")
        elif kind == "PersistentVolumeClaim":
            handle = bound(obj, goal, records, driver)
            require(handle not in volumes, "same-backing")
            volumes.add(handle)
        elif kind == "Deployment":
            deploy = obj
            count = goal["replicas"]
            template = goal["template"]["spec"]
            rollout(obj, count)
            same(obj["status"]["updatedReplicas"], count, "unfinished-rollout")
            for field in ("selector", "strategy", "minReadySeconds", "progressDeadlineSeconds"):
                same(spec[field], goal[field], "deployment")
            require(not spec.get("paused"), "paused")
            workload(spec["template"], template)
        elif kind == "ServiceAccount":
            require(obj["automountServiceAccountToken"] is False, "account")
        elif kind == "Service":
            service = obj
            for field in ("selector", "type", "ports"):
                same(spec[field], goal[field], "private-service")
            require(not spec.get("externalIPs") and not spec.get("publishNotReadyAddresses"),
                    "service-exposure")
        elif kind == "NetworkPolicy":
            same(dict(ingress=[], egress=[]) | spec, goal, "network-policy")
        else:
            same(spec, goal, "plan-spec")
    ns = deploy["metadata"]["namespace"]
    sets = [k for k in records if k[:3] == ("apps/v1", "ReplicaSet", ns)]
    key_rs, = sets
    active = records.pop(key_rs)
    owner(active, deploy)
    rollout(active, count)
    workload(active["spec"]["template"], template)
    pods = [records.pop(k) for k in list(records) if k[:3] == ("v1", "Pod", ns)]
    require(len(pods) == count, "pod-count")
    nodes = {process(pod, active, template, proxy) for pod in pods}
    routed = endpoints(records, service, pods)
    require(not records, "unexpected-records")
    require(len(nodes) == count, "same-node")
    return dict(revision="mog.service-observation/v1", plan_sha256=sha(encode(expected)),
                capture_sha256=sha(encode(capture)), matches=True, pods=count, nodes=len(nodes),
                ready_endpoints=routed,
                retained_volumes=len(volumes), mesh=mesh, authenticated=False,
                cluster_checked=False, traffic_tested=False, operational_authority=False)
