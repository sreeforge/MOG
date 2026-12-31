"""Offline checks for the generated Kubernetes contract and the worker side of the mount."""
from collections import Counter
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lfe import catalog, kubernetes as kube, oci, parameters, release, study, worker
from lfe.__main__ import arguments, run
from lfe.catalog import encode, identity, select, sha

REGISTRY = "registry.invalid:5000/approved/mog"


def parts(doc, kind):
    return [item for item in doc["items"] if item["kind"] == kind]


def name(item):
    return item["metadata"]["name"]


class KubernetesTests(unittest.TestCase):
    def test_registry_and_project_boundary(self):
        for value in ("test", "invalid/path", "example.org", "https://example.org/a",
                      "user@example.org/a", "example.org//a", "example.org:0/a",
                      "example.org:65536/a", "x.example/../a", "x.example/a:tag",
                      "example.org/A", "example.org/a@sha256:abc", "x.example/ab-",
                      "b.example/a\n", 3, "x" * 64 + ".example/a"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                kube.prefix(value)
        self.assertEqual(kube.prefix(REGISTRY), REGISTRY)
        for keys, limit in [(["hyphae-apis"], 1), (["data-services"], 1),
                            (["hyphae"], True), (["hyphae"], 0), (["hyphae"], 2)]:
            with self.assertRaises(ValueError):
                kube.render(keys, REGISTRY, limit)
        with self.assertRaises(ValueError):
            kube.render(["arras"], REGISTRY, study=study.template(["hyphae"]))

    def test_all_profiles_have_suspended_bounded_work_and_no_grants(self):
        keys = select(["all"])
        with patch("socket.socket", side_effect=AssertionError("network")):
            doc = kube.render(["all"], REGISTRY, 2)
        self.assertEqual(Counter(i["kind"] for i in doc["items"]), Counter({
            "Namespace": 1, "NetworkPolicy": 1, "ServiceAccount": 1, "Role": 1,
            "LimitRange": 1, "ResourceQuota": 1, "ValidatingAdmissionPolicy": 2,
            "ValidatingAdmissionPolicyBinding": 2, "Job": len(keys), "ConfigMap": len(keys),
        }))
        namespace, = parts(doc, "Namespace")
        ns = name(namespace)
        self.assertRegex(ns, r"^mog-lfe-[0-9a-f]{16}$")
        for action in ("warn", "audit", "enforce"):
            self.assertEqual(namespace["metadata"]["labels"]["pod-security.kubernetes.io/" + action],
                             "restricted")
        for item in doc["items"]:
            if item["kind"] not in ("Namespace", "ValidatingAdmissionPolicy", "ValidatingAdmissionPolicyBinding"):
                self.assertEqual(item["metadata"]["namespace"], ns)
        account, = parts(doc, "ServiceAccount")
        self.assertEqual(name(account), kube.WORKER)
        self.assertIs(account["automountServiceAccountToken"], False)
        role, = parts(doc, "Role")
        self.assertEqual({r for rule in role["rules"] for r in rule["resources"]},
                         {"jobs", "pods", "pods/log"})
        self.assertEqual({v for rule in role["rules"] for v in rule["verbs"]}, {"get", "list", "watch"})
        policy, = parts(doc, "NetworkPolicy")
        self.assertEqual(policy["spec"], dict(podSelector={}, policyTypes=["Ingress", "Egress"],
                                              ingress=[], egress=[]))
        hard = parts(doc, "ResourceQuota")[0]["spec"]["hard"]
        self.assertEqual((hard["pods"], hard["count/jobs.batch"]), ("2", str(len(keys))))
        for kind in ("services", "secrets", "persistentvolumeclaims"):
            self.assertEqual(hard[kind], "0")
        for key in ("cpu", "memory", "ephemeral-storage"):
            self.assertEqual(hard["requests." + key], hard["limits." + key])
        plans = {name(item): item for item in parts(doc, "ConfigMap")}
        rows = catalog.catalog()
        self.assertEqual(set(plans), {"mog-" + k for k in keys})
        for item in parts(doc, "Job"):
            key = name(item)[4:]
            row = rows[key]
            with self.subTest(project=key):
                plan = plans[name(item)]
                self.assertTrue(plan["immutable"])
                self.assertEqual(plan["data"], {"component.json": encode(identity(key)).decode()})
                spec = item["spec"]
                self.assertTrue(spec["suspend"])
                self.assertEqual((spec["parallelism"], spec["completions"], spec["backoffLimit"]),
                                 (1, 1, 0))
                self.assertEqual(spec["activeDeadlineSeconds"], 120 + row["deadline_seconds"])
                pod = spec["template"]["spec"]
                self.assertEqual(pod["restartPolicy"], "Never")
                self.assertEqual(pod["nodeSelector"],
                                 {"kubernetes.io/os": "linux", "kubernetes.io/arch": "arm64"})
                self.assertEqual(pod["serviceAccountName"], kube.WORKER)
                self.assertFalse(pod["automountServiceAccountToken"])
                self.assertFalse(pod["enableServiceLinks"])
                self.assertEqual(pod["securityContext"]["supplementalGroupsPolicy"], "Strict")
                self.assertFalse({"hostNetwork", "hostPID", "initContainers", "ephemeralContainers",
                                  "imagePullSecrets", "hostAliases", "hostIPC"} & pod.keys())
                container, = pod["containers"]
                self.assertEqual(container["name"], key)
                self.assertEqual(container["image"], f"{REGISTRY}/{key}@" + release.release(key)["manifest"])
                self.assertEqual(container["imagePullPolicy"], "Never")
                self.assertEqual(container["command"], oci.config(key)["Entrypoint"])
                self.assertEqual(container["args"], ["check", key, "--cluster-plan"])
                self.assertFalse({"ports", "env", "envFrom", "lifecycle", "volumeDevices"} & container.keys())
                for ctx in (container["securityContext"], pod["securityContext"]):
                    self.assertEqual((ctx["runAsUser"], ctx["runAsGroup"]), (65532, 65532))
                    self.assertIs(ctx["runAsNonRoot"], True)
                    self.assertEqual(ctx["seccompProfile"], {"type": "RuntimeDefault"})
                sandbox = container["securityContext"]
                self.assertIs(sandbox["readOnlyRootFilesystem"], True)
                self.assertIs(sandbox["privileged"], False)
                self.assertIs(sandbox["allowPrivilegeEscalation"], False)
                self.assertEqual(sandbox["capabilities"], {"drop": ["ALL"]})
                limits = {"cpu": "1", "ephemeral-storage": "256Mi", "memory": f"{row['memory_mib']}Mi"}
                self.assertEqual(container["resources"], dict(requests=limits, limits=limits))
                self.assertEqual(container["volumeMounts"], [
                    dict(name="scratch", mountPath="/tmp"),
                    dict(name="plan", mountPath=kube.PLAN, readOnly=True)])
                self.assertEqual(pod["volumes"], [
                    dict(name="scratch", emptyDir=dict(medium="Memory",
                         sizeLimit=str(min(1024, row["memory_mib"] // 2)) + "Mi")),
                    dict(name="plan", configMap=dict(name=name(item), defaultMode=0o444))])

    def test_admission_rules_and_approval_are_tied_to_namespace_and_task(self):
        keys = ["everest", "citrineos"]
        doc = study.template(keys)
        plan = kube.render(keys, REGISTRY, study=doc)
        self.assertEqual(kube.render(keys[::-1], REGISTRY, study=doc), plan)
        ns = name(plan["items"][0])
        for other in (kube.render(keys, REGISTRY), kube.render(keys, "second.invalid/mog", study=doc),
                      kube.render(keys, REGISTRY, 2, study=doc),
                      kube.render(keys, REGISTRY, study=study.template(keys, alternate=True))):
            self.assertNotEqual(name(other["items"][0]), ns)
        bindings = {name(r): r["spec"] for r in parts(plan, "ValidatingAdmissionPolicyBinding")}
        self.assertEqual(set(bindings), {ns + "-jobs", ns + "-pods"})
        selector = {"matchLabels": {"kubernetes.io/metadata.name": ns}}
        for policy in parts(plan, "ValidatingAdmissionPolicy"):
            spec = policy["spec"]
            self.assertEqual(spec["failurePolicy"], "Fail")
            self.assertEqual(spec["matchConstraints"]["namespaceSelector"], selector)
            rule, = spec["matchConstraints"]["resourceRules"]
            self.assertEqual(rule["scope"], "Namespaced")
            self.assertEqual(rule["operations"], ["CREATE", "UPDATE"])
            job = name(policy).endswith("-jobs")
            self.assertEqual(rule["resources"], ["jobs"] if job else ["pods", "pods/ephemeralcontainers"])
            self.assertEqual(bindings[name(policy)], dict(policyName=name(policy),
                             validationActions=["Deny", "Audit"], matchResources=dict(namespaceSelector=selector)))
            variables = {v["name"]: v["expression"] for v in spec["variables"]}
            predicates = " ".join(v["expression"] for v in spec["validations"])
            for key in keys:
                self.assertIn(release.release(key)["manifest"], variables["approved"])
                self.assertIn(sha(encode(study.task(doc, key))), variables["args"])
            for field in ("automountServiceAccountToken", "privileged", "volumeMounts", "envFrom",
                          "allowPrivilegeEscalation", "supplementalGroupsPolicy", "capabilities",
                          "variables.approved", "variables.args", "quantity(", "initContainers",
                          "object.spec.suspend" if job else "ownerReferences"):
                self.assertIn(field, predicates)

    def test_verify_plan_cli_refuses_mutations(self):
        args = arguments().parse_args(["verify-plan", "--registry", REGISTRY, "hyphae"])
        plan = kube.render(["hyphae"], REGISTRY)
        self.assertEqual(run(args, io.BytesIO(encode(plan))),
                         dict(plan_sha256=sha(encode(plan)), jobs=1, verified=True))
        for value in (False, 1, "true"):
            altered = deepcopy(plan)
            parts(altered, "Job")[0]["spec"]["suspend"] = value
            with self.assertRaises(ValueError):
                run(args, io.BytesIO(encode(altered)))
        plan["items"].pop(1)
        with self.assertRaises(ValueError):
            run(args, io.BytesIO(encode(plan)))


class WorkerPlanTests(unittest.TestCase):
    def test_mounted_study_matches_stdin_and_local_argv(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            doc = study.template(["all"], alternate=True)
            for key in doc["projects"]:
                component, job = kube.workload("test", catalog.catalog()[key], "example",
                                               study.task(doc, key))
                for filename, data in component["data"].items():
                    (root / filename).write_text(data)
                args = job["spec"]["template"]["spec"]["containers"][0]["args"]
                request = study.task(doc, key)
                raw = encode(request)
                for argv, stdin in ((args, b""), (["study", key], raw),
                                    (["study", key, "--input", raw.decode()], b"")):
                    self.assertEqual(worker.request(identity(key), argv, io.BytesIO(stdin), root), request)
                self.assertIsNone(worker.request(identity(key), ["check", key, "--cluster-plan"], None, root))

    def test_unknown_inputs_and_mismatched_mounts_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            key = "hyphae"
            component = identity(key)
            request = study.task(study.template([key]), key)
            args = kube.arguments(key, request)
            (root / "component.json").write_bytes(encode(identity("arras")))
            (root / "task.json").write_bytes(encode(request))
            with self.assertRaises(ValueError):
                worker.request(component, args, None, root)
            (root / "component.json").write_bytes(encode(component))
            (root / "task.json").write_bytes(encode(request) + b" ")
            for argv in ([], ["check"], ["check", "arras"], args, args[:-1], args + ["extra"],
                         ["study", key, "--input"], ["check", key, "--input", "not-json"],
                         ["study", key, "--task", "file"], ["study", key]):
                with self.assertRaises(ValueError):
                    worker.request(component, argv, io.BytesIO(b" " * parameters.MAX_TASK + b"{}"), root)
            lab = identity("data-services")
            for argv in (["check", "data-services", "--cluster-plan"], ["study", "data-services"]):
                with self.assertRaises(ValueError):
                    worker.request(lab, argv, io.BytesIO(), root)


if __name__ == "__main__":
    unittest.main()
