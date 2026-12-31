"""Check a complete read-only view of the installed Kubernetes guard resources."""
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest

from lfe import guards, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import policy_lists, projected

KEYS = ["openleadr", "operatorfabric"]
REGISTRY = "registry.invalid/mog"


def get(data, kind):
    return next(it for it in data["items"] if it["kind"] == kind)


class GuardsTests(unittest.TestCase):
    def test_accept_typed_defaults_in_either_order(self):
        doc = study.template(KEYS)
        options = dict(arch="amd64", study=doc, parallelism=2)
        policies, access = policy_lists(KEYS, REGISTRY, **options)
        policies["items"].reverse()
        get(policies, "LimitRange")["spec"]["limits"][0]["max"]["memory"] = "1Gi"
        before = deepcopy((policies, access))
        report = guards.verify(KEYS, REGISTRY, policies, access, **options)
        self.assertEqual(report["objects"], 10)
        self.assertFalse(report["authenticated"])
        self.assertFalse(report["operational_authority"])
        self.assertEqual(report["guards_sha256"], sha(encode(policies)))
        self.assertEqual((policies, access), before)
        with self.assertRaises(ValueError):
            guards.verify(KEYS, REGISTRY, policies, access, study=doc, parallelism=2)

    def test_absent_extra_or_mutated_guards(self):
        for mutate in (
            lambda g: g["items"].pop(),
            lambda g: g.update(metadata={"remainingItemCount": 1}),
            lambda g: get(g, "ServiceAccount")["metadata"].update(annotations={"test": "unexpected"}),
            lambda g: get(g, "Role")["metadata"].update(labels={"test": "unexpected"}),
            lambda g: get(g, "NetworkPolicy")["metadata"].update(ownerReferences=[{}]),
            lambda g: g.update(metadata={"continue": "partial"}),
            lambda g: get(g, "Namespace")["metadata"]["labels"].update({"pod-security.kubernetes.io/enforce": "baseline"}),
            lambda g: get(g, "ValidatingAdmissionPolicy")["status"].update(observedGeneration=0),
            lambda g: get(g, "ValidatingAdmissionPolicy")["status"].pop("typeChecking"),
            lambda g: get(g, "ValidatingAdmissionPolicy")["status"]["typeChecking"].update(expressionWarnings=[{}]),
            lambda g: get(g, "ValidatingAdmissionPolicy")["spec"].update(failurePolicy="Ignore"),
            lambda g: get(g, "ValidatingAdmissionPolicyBinding")["spec"].update(validationActions=["Warn"]),
            lambda g: get(g, "ValidatingAdmissionPolicy")["spec"]["matchConstraints"].update(objectSelector={"a": 1}),
            lambda g: get(g, "ResourceQuota")["status"]["hard"].update(secrets="1"),
            lambda g: get(g, "LimitRange")["spec"]["limits"][0]["default"].update(cpu="2"),
        ):
            policies, access = policy_lists(KEYS, REGISTRY)
            mutate(policies)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                guards.verify(KEYS, REGISTRY, policies, access)

    def test_reject_additive_network_or_access_changes(self):
        def extra(d, kind):
            d["items"].append({"kind": kind, "metadata": {"name": "other", "uid": "other"}})

        for mutate in (
            lambda g: extra(g, "NetworkPolicy"),
            lambda g: extra(g, "RoleBinding"),
            lambda g: g["items"].pop(),
            lambda g: g.update(metadata={"remainingItemCount": 1}),
            lambda g: get(g, "ServiceAccount")["metadata"].update(annotations={"test": "unexpected"}),
            lambda g: get(g, "Role")["metadata"].update(labels={"test": "unexpected"}),
            lambda g: get(g, "NetworkPolicy")["metadata"].update(ownerReferences=[{}]),
            lambda g: g["items"][-1].update(imagePullSecrets=[{"name": "unexpected"}]),
            lambda g: get(g, "ServiceAccount").update(automountServiceAccountToken=True),
            lambda g: get(g, "NetworkPolicy")["spec"].update(egress=[{}]),
            lambda g: get(g, "Role")["rules"][0]["verbs"].append("patch"),
            lambda g: get(g, "Role")["metadata"].update(uid="replacement"),
            lambda g: get(g, "Role")["metadata"].update(deletionTimestamp="2026-01-01T00:00:00Z"),
        ):
            policies, access = policy_lists(KEYS, REGISTRY)
            mutate(access)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                guards.verify(KEYS, REGISTRY, policies, access)

    def test_cli_uses_only_the_saved_lists(self):
        policies, access = policy_lists(KEYS, REGISTRY)
        with tempfile.TemporaryDirectory() as folder:
            files = Path(folder)
            (files / "guards").write_bytes(encode(policies))
            (files / "access").write_bytes(encode(access))
            opts = arguments().parse_args(["verify-guards", *KEYS, "--registry", REGISTRY,
                                           "--guards", str(files / "guards"), "--access", str(files / "access")])
            self.assertEqual(run(opts, io.BytesIO())["access_sha256"], sha(encode(access)))
            (files / "access").write_bytes(encode(policies))
            with self.assertRaises(ValueError):
                run(opts, io.BytesIO())

    def test_verify_all_immutable_configmaps_after_workload_staging(self):
        doc = study.template(KEYS)
        options = dict(study=doc, arch="amd64")
        policies, access = policy_lists(KEYS, REGISTRY, **options)
        maps = projected(KEYS, REGISTRY, **options)

        def verify(captured):
            return guards.verify(KEYS, REGISTRY, policies, access, configmaps=captured, **options)

        self.assertIsNone(verify(None)["configmaps_sha256"])
        for kind in ("ConfigMapList", "List"):
            maps["kind"] = kind
            maps["items"].reverse()
            self.assertEqual(verify(maps)["configmaps_sha256"], sha(encode(maps)))
        for change in (
            lambda m: m.update(metadata={"continue": "partial"}),
            lambda m: m.update(kind="SecretList"),
            lambda m: m["items"].pop(),
            lambda m: m["items"].append(deepcopy(m["items"][0])),
            lambda m: m["items"][0].update(immutable=False),
            lambda m: m["items"][0].update(binaryData={}),
            lambda m: m["items"][0]["metadata"].update(namespace="other"),
            lambda m: m["items"][0]["metadata"].update(ownerReferences=[{}]),
            lambda m: m["items"][0]["metadata"].update(deletionTimestamp="pending"),
            lambda m: m["items"][0]["data"].update({"task.json": "{}"}),
            lambda m: m["items"][0]["data"].update({"component.json": "{}"}),
            lambda m: m["items"][0]["data"].update({"other": "unapproved"}),
        ):
            updated = deepcopy(maps)
            change(updated)
            with self.assertRaises(ValueError):
                verify(updated)
        with self.assertRaises(ValueError):
            verify(projected(KEYS, REGISTRY, study=doc))
