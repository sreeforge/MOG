"""Synthetic Kubernetes records exercise the passive checker. No cluster or network."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from gridcore import kubernetes, observed
from gridcore.topology import APP, LABEL
from lfe.catalog import decode, encode
from lfe.kubernetes import resource
from test_gridcore_deploy import API, CLASS, doc, kind, plan

PROXY = "mirror.example.invalid/mesh/proxy@sha256:" + "2" * 64
DRIVER = "storage.example.invalid"


def reference(parent):
    meta = parent["metadata"]
    return [dict(controller=True, kind=parent["kind"], apiVersion=parent["apiVersion"],
                 name=meta["name"], uid=meta["uid"])]


def fixture(shared, mesh, native=False):
    """Build a coherent, settled snapshot. Deliberately omit real admission and network state."""
    p = plan(shared)
    target = kubernetes.service(p, None if shared else CLASS, "stable" if mesh else None)
    capture = deepcopy(target)
    items = capture["items"]
    for i, obj in enumerate(list(items)):
        obj["metadata"]["uid"] = "object-" + str(i)
        if obj["kind"] == "PersistentVolumeClaim":
            meta = obj["metadata"]
            spec = obj["spec"]
            name = "private-volume-" + str(i)
            spec["volumeName"] = name
            capacity = spec["resources"]["requests"]
            obj["status"] = dict(phase="Bound", capacity=capacity.copy())
            volume = resource("v1", "PersistentVolume", name,
                              spec=dict(storageClassName=CLASS, capacity=capacity.copy(),
                                        accessModes=["ReadWriteOncePod"], volumeMode="Filesystem",
                                        claimRef=dict(namespace=p.name, name=meta["name"], uid=meta["uid"]),
                                        persistentVolumeReclaimPolicy="Retain",
                                        csi=dict(driver=DRIVER, volumeHandle=name + "-backing")),
                              status=dict(phase="Bound"))
            volume["metadata"]["uid"] = "pv-" + str(i)
            items.append(volume)
    deploy = kind(capture, "Deployment")
    replicas = deploy["spec"]["replicas"]
    rollout = dict(observedGeneration=3, availableReplicas=replicas, readyReplicas=replicas,
                   replicas=replicas)
    deploy["metadata"]["generation"] = 3
    deploy["status"] = dict(rollout, updatedReplicas=replicas)
    rs = resource("apps/v1", "ReplicaSet", "mog-api-example", p.name,
                  spec=dict(replicas=replicas, selector=deepcopy(deploy["spec"]["selector"]),
                            template=deepcopy(deploy["spec"]["template"])),
                  status=rollout)
    rs["metadata"].update(uid="revision", generation=3, ownerReferences=reference(deploy))
    items.append(rs)
    service = kind(capture, "Service")
    service["spec"].update(clusterIP="192.0.2.12", internalTrafficPolicy="Cluster")
    route = resource("discovery.k8s.io/v1", "EndpointSlice", "mog-api-route", p.name,
                     addressType="IPv4", endpoints=[],
                     ports=[dict(name="tcp-mog", protocol="TCP", port=8443)])
    labels = {"kubernetes.io/service-name": APP,
              "endpointslice.kubernetes.io/managed-by": "endpointslice-controller.k8s.io"}
    route["metadata"].update(uid="route", labels=labels, ownerReferences=reference(service))
    items.append(route)
    for idx in range(replicas):
        status = dict(phase="Running", conditions=[dict(type="Ready", status="True")],
                      containerStatuses=[], initContainerStatuses=[])
        pod = resource("v1", "Pod", "mog-api-example-" + str(idx), p.name, status=status,
                       spec=deepcopy(rs["spec"]["template"]["spec"]))
        pod["metadata"].update(labels={LABEL: APP}, uid="pod-" + str(idx), ownerReferences=reference(rs))
        status["podIP"] = "192.0.2." + str(20 + idx)
        ref = dict(kind="Pod", uid=pod["metadata"]["uid"], name=pod["metadata"]["name"],
                   namespace=p.name)
        route["endpoints"].append(dict(targetRef=ref, addresses=[status["podIP"]],
                                       nodeName="private-node-" + str(idx),
                                       conditions=dict(ready=True, serving=True, terminating=False)))
        spec = pod["spec"]
        spec["nodeName"] = "private-node-" + str(idx)
        app = spec["containers"][0]
        app["readinessProbe"]["successThreshold"] = 1
        app["terminationMessagePolicy"] = "File"
        if mesh:
            spec["volumes"].append(dict(name="proxy", emptyDir={}))
            proxy = dict(name="istio-proxy", securityContext=deepcopy(app["securityContext"]),
                         image=PROXY, volumeMounts=[dict(name="proxy", mountPath="/var/run/proxy")])
            spec["initContainers"] = [dict(proxy, name="istio-validation")]
            if native:
                spec["initContainers"].append(dict(proxy, restartPolicy="Always"))
            else:
                spec["containers"].append(proxy)
        for field, statuses in (("containers", "containerStatuses"), ("initContainers", "initContainerStatuses")):
            for container in spec.get(field, []):
                done = container["name"] == "istio-validation"
                status[statuses].append(dict(name=container["name"], image=container["image"], restartCount=0,
                                             imageID=container["image"], ready=True, state=(
                                                 dict(terminated=dict(exitCode=0)) if done else dict(running={}))))
        items.append(pod)
    options = dict(driver=None if shared else DRIVER, proxy=PROXY if mesh else None)
    return target, capture, options


def first(records, name):
    return next(o for o in records["items"] if o["kind"] == name)


class Observations(unittest.TestCase):
    def test_settled_profiles_and_minimal_report(self):
        for shared in (False, True):
            for mesh, native in [(False, False), (True, False), (True, True)]:
                expected, capture, opts = fixture(shared, mesh, native)
                before = encode(capture)
                result = observed.verify(expected, capture, **opts)
                self.assertEqual(encode(capture), before)
                self.assertEqual(result["retained_volumes"], 0 if shared else 2)
                self.assertEqual(result["nodes"], 2 if shared else 1)
                self.assertEqual(result["ready_endpoints"], result["pods"])
                self.assertEqual(result["mesh"], mesh)
                self.assertFalse(result["traffic_tested"] or result["authenticated"] or result["cluster_checked"])
                for value in (b"private-node", b"private-volume", b"example.invalid", b"mog-north", b"192.0.2."):
                    self.assertNotIn(value, encode(result))

    def test_unready_foreign_owners_and_unexpected_containers(self):
        expected, _, opts = fixture(True, True)
        for case in ("incomplete", "extra", "stale", "same-node", "owner", "readiness", "image",
                     "injection", "mount", "proxy", "token", "ingress", "allowed", "privilege",
                     "credentials", "exposure", "unapproved-init", "restart", "replica-count"):
            _, records, _ = fixture(True, True)
            pod = first(records, "Pod")
            app, proxy = pod["spec"]["containers"]
            status = pod["status"]
            if case == "incomplete":
                records["metadata"] = {"continue": "missing"}
            elif case == "extra":
                records["items"].append(deepcopy(pod))
            elif case == "stale":
                kind(records, "Deployment")["status"]["observedGeneration"] -= 1
            elif case == "same-node":
                pod["spec"]["nodeName"] = "private-node-1"
            elif case == "owner":
                pod["metadata"]["ownerReferences"][0]["uid"] = "other"
            elif case == "readiness":
                status["conditions"][0]["status"] = "False"
            elif case == "image":
                status["containerStatuses"][0]["imageID"] = PROXY
            elif case == "injection":
                pod["spec"]["containers"].pop()
            elif case == "mount":
                proxy["volumeMounts"][0]["name"] = "identity"
            elif case == "proxy":
                proxy["image"] = API
            elif case == "token":
                pod["spec"]["automountServiceAccountToken"] = True
            elif case == "ingress":
                first(records, "NetworkPolicy")["spec"]["ingress"] = [{}]
            elif case == "allowed":
                kind(records, "PeerAuthentication")["spec"]["mtls"]["mode"] = "PERMISSIVE"
            elif case == "privilege":
                app["securityContext"]["readOnlyRootFilesystem"] = False
            elif case == "credentials":
                pod["spec"]["volumes"][0]["secret"]["secretName"] = "other"
            elif case == "exposure":
                kind(records, "Service")["spec"]["type"] = "LoadBalancer"
            elif case == "unapproved-init":
                pod["spec"]["initContainers"][0]["name"] = "unexpected"
            elif case == "restart":
                pod["spec"]["restartPolicy"] = "Never"
            elif case == "replica-count":
                kind(records, "ReplicaSet")["spec"]["replicas"] += 1
            with self.subTest(case=case), self.assertRaises(ValueError):
                observed.verify(expected, records, **opts)

    def test_routes_across_slices_must_agree_even_during_deduplication(self):
        expected, records, opts = fixture(True, True)
        first_route = first(records, "EndpointSlice")
        second = deepcopy(first_route)
        second["metadata"].update(name="mog-api-other", uid="another")
        second["endpoints"].pop(0)
        records["items"].append(second)
        self.assertEqual(observed.verify(expected, records, **opts)["ready_endpoints"], 2)
        first_route["endpoints"].pop()
        self.assertEqual(observed.verify(expected, records, **opts)["ready_endpoints"], 2)
        second["endpoints"][0]["conditions"]["serving"] = False
        with self.assertRaises(ValueError):
            observed.verify(expected, records, **opts)

    def test_ready_pods_are_insufficient_without_consistent_routing(self):
        for case in ("stale", "address", "ports", "restricted", "missing", "node", "manager",
                     "readiness", "exiting", "controller", "wrong-service", "duplicate", "headless",
                     "aliased-address", "pod-conditions", "missing-pod"):
            expected, records, opts = fixture(True, False)
            service = kind(records, "Service")
            route = kind(records, "EndpointSlice")
            endpoint = route["endpoints"][0]
            pod = first(records, "Pod")
            if case == "stale":
                endpoint["targetRef"]["uid"] = "stale"
            elif case == "address":
                endpoint["addresses"] = ["192.0.2.1"]
            elif case == "ports":
                route["ports"][0]["port"] = 443
            elif case == "restricted":
                service["spec"]["internalTrafficPolicy"] = "Local"
            elif case == "missing":
                records["items"].remove(route)
            elif case == "node":
                endpoint["nodeName"] = "other"
            elif case == "manager":
                route["metadata"]["labels"]["endpointslice.kubernetes.io/managed-by"] = "other"
            elif case == "readiness":
                endpoint["conditions"]["ready"] = False
            elif case == "exiting":
                endpoint["conditions"]["terminating"] = True
            elif case == "controller":
                route["metadata"]["ownerReferences"][0]["uid"] = "replaced"
            elif case == "wrong-service":
                route["metadata"]["labels"]["kubernetes.io/service-name"] = "other"
            elif case == "duplicate":
                route["endpoints"][1] = deepcopy(endpoint)
            elif case == "headless":
                service["spec"]["clusterIP"] = "None"
            elif case == "aliased-address":
                second = route["endpoints"][1]
                pod["status"]["podIP"] = second["addresses"][0]
                endpoint["addresses"] = second["addresses"]
            elif case == "pod-conditions":
                pod["status"]["conditions"].append(dict(type="Ready", status="False"))
            else:
                route["endpoints"].pop()
            with self.subTest(case=case), self.assertRaises(ValueError):
                observed.verify(expected, records, **opts)

    def test_wrong_claim_reclaim_or_reused_backend(self):
        for case in ("pending", "delete", "access", "uid", "handle", "size", "class", "driver"):
            expected, records, opts = fixture(False, False)
            a, b = [o for o in records["items"] if o["kind"] == "PersistentVolume"]
            spec = a["spec"]
            if case == "pending":
                first(records, "PersistentVolumeClaim")["status"]["phase"] = "Pending"
            elif case == "delete":
                spec["persistentVolumeReclaimPolicy"] = "Delete"
            elif case == "access":
                spec["accessModes"] = ["ReadWriteOnce"]
            elif case == "uid":
                spec["claimRef"]["uid"] = "disconnected"
            elif case == "handle":
                spec["csi"]["volumeHandle"] = b["spec"]["csi"]["volumeHandle"]
            elif case == "size":
                spec["capacity"]["storage"] = "1Gi"
            elif case == "class":
                spec["storageClassName"] = "generic"
            else:
                opts["driver"] = "other.invalid"
            with self.subTest(case=case), self.assertRaises(ValueError):
                observed.verify(expected, records, **opts)

    def test_saved_list_command(self):
        with tempfile.TemporaryDirectory() as work:
            base = Path(work).resolve()
            path = base / "settings.json"
            path.write_bytes(encode(doc(False)))
            path.chmod(0o600)
            _, capture, _ = fixture(False, True)
            cmd = [sys.executable, "-B", "-S", "-m", "gridcore.deploy", "kubernetes", "--bundle",
                   str(base), "--arch", "arm64", "--slot", "r01", "--image", API, "--storage-class",
                   CLASS, "--mesh-revision", "stable", "--observe", "--csi-driver", DRIVER, "--proxy-image", PROXY]
            ok = subprocess.run(cmd, input=encode(capture), check=True, capture_output=True)
            self.assertTrue(decode(ok.stdout)["matches"])
            for raw in [encode({}), encode(first(capture, "Pod")), b"0", b"<xml>", b"[]" * 2097153]:
                denied = subprocess.run(cmd, input=raw, capture_output=True)
                self.assertEqual((denied.returncode, denied.stdout), (2, b""))
