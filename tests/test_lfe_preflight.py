"""Resource and placement review uses saved Kubernetes objects only."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lfe import kubernetes, preflight, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha


REGISTRY = "registry.invalid/synthetic"


def capture(arch="arm64"):
    node = dict(kind="Node", apiVersion="v1",
                metadata=dict(name="private-node", uid="unique-node",
                              labels={"kubernetes.io/os": "linux", "kubernetes.io/arch": arch},
                              annotations={"do-not-copy": "local-notes"}),
                spec={},
                status=dict(nodeInfo=dict(architecture=arch, operatingSystem="linux"),
                            features=dict(supplementalGroupsPolicy=True),
                            allocatable={"cpu": "1", "memory": "3145728Ki", "ephemeral-storage": "256Mi", "pods": "1"},
                            conditions=[dict(type=k, status=str(k == "Ready"))
                                        for k in ("Ready", "DiskPressure", "MemoryPressure", "PIDPressure")]))
    return dict(apiVersion="v1", kind="List", metadata={}, items=[node])


class NodeTests(unittest.TestCase):
    def test_review_is_plan_specific_and_keeps_node_information_private(self):
        for arch in ("arm64", "amd64"):
            nodes = capture(arch)
            doc = study.template(["all"])
            result = preflight.check(doc["projects"], REGISTRY, nodes, arch=arch, study=doc)
            self.assertEqual(result["jobs"], 42)
            self.assertEqual(result["nodes_sha256"], sha(encode(nodes)))
            self.assertFalse(result["operational_authority"])
            plan = kubernetes.render(["all"], REGISTRY, arch=arch, study=doc)
            self.assertEqual(result["plan_sha256"], sha(encode(plan)))
            self.assertEqual(result["largest_request"], dict(cpu_millicores=1000,
                             ephemeral_storage_bytes=256 * 1024**2, memory_bytes=3 * 1024**3))
            for value in (b"private-node", b"unique-node", b"local-notes"):
                self.assertNotIn(value, encode(result))
            self.assertNotEqual(result["plan_sha256"],
                                preflight.check(["all"], REGISTRY, nodes, arch=arch)["plan_sha256"])

    def test_simultaneous_capacity_is_separate_from_individual_fit(self):
        names = ["cds-customer-data", "geisa", "rtdip"]
        doc = study.template(names)
        nodes = capture()

        def result():
            return preflight.check(names, REGISTRY, nodes, parallelism=2, study=doc)["concurrency"]

        trial = result()
        self.assertIs(trial["current_load_checked"], False)
        first, second = trial["batches"]
        self.assertEqual(first["pods"], 2)
        self.assertEqual(first["cpu_millicores"], 2000)
        self.assertEqual(first["ephemeral_storage_bytes"], 512 * 1024**2)
        self.assertEqual(first["allocatable_fit"], "insufficient")
        self.assertEqual(second["allocatable_fit"], "fits")
        extra = deepcopy(nodes["items"][0])
        extra["metadata"].update(name="other-node", uid="other-uid")
        nodes["items"].append(extra)
        before = result()
        self.assertTrue(all(g["allocatable_fit"] == "fits" for g in before["batches"]))
        nodes["items"].reverse()
        self.assertEqual(result(), before)
        self.assertNotIn(b"other-node", encode(before))

    def test_whole_jobs_and_bounded_search(self):
        # Totals fit but neither node can fit a second worker.
        nodes = [(3, 2), (3, 2)]
        self.assertEqual(preflight.group_fit(nodes, [(2, 1)] * 3), "insufficient")
        self.assertEqual(preflight.group_fit(nodes, [(2, 1)] * 3, max_states=1), "unknown")
        self.assertEqual(preflight.group_fit(nodes, [(2, 1)] * 2 + [(1, 1)] * 2), "fits")
        # Largest-first greedy placement alone misses this packing.
        self.assertEqual(preflight.group_fit([(10,), (10,)], [(n,) for n in (6, 5, 3, 2, 2, 2)]), "fits")

    def test_only_supported_quantity_units_are_counted(self):
        for key, valid, bad in [
            ("cpu", ("1", "1000m"), ("1Mi", "1e8", "1.1", 2, True)),
            ("memory", ("1Gi", "1024Mi", "1048576Ki", "1073741824"), ("4GB", "-2Gi", "4m", "2Gi\n")),
            ("ephemeral-storage", ("1000000000", "1G", "1000M"), ("3g", "6E", "9" * 19 + "Pi")),
            ("pods", ("1",), ("10k", "2m", "1.0", True)),
        ]:
            self.assertEqual(len({preflight.quantity(key, v) for v in valid}), 1)
            for item in bad:
                with self.subTest(key=key, value=item), self.assertRaises(ValueError):
                    preflight.quantity(key, item)

    def test_no_pooling_across_nodes(self):
        nodes = capture()
        extra = deepcopy(nodes["items"][0])
        extra["metadata"].update(name="second", uid="other")
        nodes["items"].append(extra)
        approved = preflight.check(["everest"], REGISTRY, nodes)
        self.assertEqual(approved["nodes"], 2)
        swapped = preflight.check(["everest"], REGISTRY, dict(nodes, items=nodes["items"][::-1]))
        self.assertEqual(approved["node_set_sha256"], swapped["node_set_sha256"])
        self.assertNotEqual(approved["nodes_sha256"], swapped["nodes_sha256"])
        for key, value in {"memory": "3071Mi", "cpu": "999m", "ephemeral-storage": "255Mi", "pods": "0"}.items():
            copy = deepcopy(nodes)
            copy["items"][1]["status"]["allocatable"][key] = value
            with self.subTest(resource=key), self.assertRaisesRegex(ValueError, "node-insufficient-" + key):
                preflight.check(["everest"], REGISTRY, copy)

    def test_unavailable_and_incomplete_captures_are_refused(self):
        for path, value in [
            (["apiVersion"], "v2"), (["kind"], "PodList"), (["items"], []), (["items"], [None]),
            (["metadata", "continue"], "opaque"), (["metadata", "remainingItemCount"], 2),
            (["items", 0, "kind"], "Pod"), (["items", 0, "metadata", "uid"], ""),
            (["items", 0, "metadata", "deletionTimestamp"], "present"),
            (["items", 0, "metadata", "labels", "kubernetes.io/arch"], "amd64"),
            (["items", 0, "status", "nodeInfo", "operatingSystem"], "windows"),
            (["items", 0, "status", "nodeInfo", "architecture"], "amd64"),
            (["items", 0, "spec", "unschedulable"], True),
            (["items", 0, "spec", "taints"], [{"effect": "NoSchedule"}]),
            (["items", 0, "spec", "taints"], [{"effect": "NoExecute"}]),
            (["items", 0, "status", "features"], None),
            (["items", 0, "status", "features", "supplementalGroupsPolicy"], 1),
            (["items", 0, "status", "conditions", 0, "status"], "Unknown"),
            (["items", 0, "status", "conditions", 1, "status"], "True"),
            (["items", 0, "status", "conditions", 2, "type"], "PIDPressure"),
            (["items", 0, "status", "allocatable"], {}),
        ]:
            data = capture()
            current = data
            for part in path[:-1]:
                current = current[part]
            current[path[-1]] = value
            with self.subTest(field=path, value=value), self.assertRaises(ValueError):
                preflight.check(["hyphae"], REGISTRY, data)
        data = capture()
        data["items"] *= 2
        with self.assertRaisesRegex(ValueError, "duplicate-node"):
            preflight.check(["hyphae"], REGISTRY, data)

    def test_cli_typed_list_accepts_an_optional_soft_taint(self):
        data = capture("amd64")
        data["kind"] = "NodeList"
        node = data["items"][0]
        del node["kind"], node["apiVersion"]
        node["spec"]["taints"] = [{"key": "lab", "effect": "PreferNoSchedule"}]
        with TemporaryDirectory() as work:
            doc = study.template(["hyphae", "power-grid-model"])
            path = Path(work) / "nodes.json"
            case = Path(work) / "case.json"
            path.write_bytes(encode(data))
            case.write_bytes(encode(doc))
            params = ["preflight", "--nodes", str(path), "--study", str(case), "--arch", "amd64",
                      "--registry", REGISTRY, "--pull-if-missing", "--parallelism", "2"]
            result = run(arguments().parse_args(params), BytesIO())
            self.assertEqual(result["pod_quota"], 2)
            self.assertEqual(result["jobs"], 2)
            self.assertEqual(result, preflight.check(doc["projects"], REGISTRY, data, arch="amd64",
                                                     parallelism=2, study=doc, pull="IfNotPresent"))
            path.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                run(arguments().parse_args(params), BytesIO())


if __name__ == "__main__":
    unittest.main()
