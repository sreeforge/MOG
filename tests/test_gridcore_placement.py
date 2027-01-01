"""Whole-Pod checks use saved, prefiltered candidate Nodes, never a cluster API."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from gridcore import comparison, examples, placement, service_tools
from lfe.catalog import decode, encode
from test_gridcore_advisor import launch
from test_lfe_preflight import capture


def nodes(count=3):
    document = capture()
    common = document["items"].pop()
    common["status"]["allocatable"].update(cpu="3", memory="2Gi", pods="2")
    for n in range(count):
        row = deepcopy(common)
        meta = row["metadata"]
        meta["name"] = f"private-node-{n}"
        meta["uid"] = f"private-id-{n}"
        meta["labels"][placement.HOST] = f"private-host-{n}"
        document["items"].append(row)
    return document


class PlacementTests(unittest.TestCase):
    def setUp(self):
        self.record = examples.example("steady")
        self.profile = self.record["candidate"]["profile"]
        self.size = comparison.validate_profile(self.profile)

    def project(self, document):
        return placement.project(document, self.profile, self.size)

    def test_five_pods_cannot_share_fractional_slots(self):
        example = examples.example("fragmented")
        result = comparison.evaluate(example)
        self.assertEqual(result["holds"], ["node-capacity"])
        fit = result["placement"]
        self.assertEqual(fit["whole_pods"], "insufficient")
        self.assertEqual((fit["covered_pods"], fit["planned_pods"]), (3, 5))
        self.assertEqual(fit["capable_hosts"], fit["required_hosts"])
        self.assertIn(b"Whole Pods  3 of 5", launch("advisor", "review", "--text", raw=encode(example)))
        document = nodes()
        for item in document["items"]:
            item["status"]["allocatable"].update(cpu="2500m", memory="1280Mi", pods="5")
        self.record["nodes"] = self.project(document)
        self.assertEqual(comparison.evaluate(self.record)["holds"], ["node-capacity"])
        self.record["nodes"] = self.project(nodes())
        fit = comparison.evaluate(self.record)["placement"]
        self.assertEqual(fit["whole_pods"], "fits")
        self.assertEqual((fit["covered_pods"], fit["planned_pods"]), (5, 5))
        self.assertFalse(fit["scheduler_checked"] or fit["current_load_checked"])

    def test_storage_count_and_spread_checked_independently(self):
        for field, limit in [("pods", "1"), ("ephemeral-storage", "255Mi"),
                             ("cpu", "2999m"), ("memory", "1535Mi")]:
            document = nodes()
            for item in document["items"]:
                item["status"]["allocatable"][field] = limit
            self.record["nodes"] = self.project(document)
            self.assertIn("node-capacity", comparison.evaluate(self.record)["holds"])
        document = nodes(1)
        document["items"][0]["status"]["allocatable"] = {
            "cpu":"16", "memory":"32Gi", "ephemeral-storage":"10Gi", "pods":"64"}
        self.record["nodes"] = self.project(document)
        result = comparison.evaluate(self.record)
        self.assertEqual(result["placement"]["whole_pods"], "fits")
        self.assertEqual(result["holds"], ["node-spread"])
        self.assertEqual(self.record["nodes"]["capacity"], [[7500, 3840, 640, 5]])

    def test_incomplete_or_unhealthy_captures_refused(self):
        for modify in (lambda d: d["items"].append(d["items"][0]),
                       lambda d: d["items"][0]["metadata"]["labels"].pop(placement.HOST),
                       lambda d: d["items"][0]["metadata"]["labels"].update(
                           {placement.HOST:"private-host-1"}),
                       lambda d: d["items"][0]["status"]["nodeInfo"].update(architecture="amd64"),
                       lambda d: d["items"][0]["status"]["conditions"][1].update(status="True"),
                       lambda d: d["metadata"].update(remainingItemCount=2),
                       lambda d: d["items"][0]["spec"].update(unschedulable=True)):
            document = nodes()
            modify(document)
            with self.assertRaises(ValueError):
                self.project(document)
        with self.assertRaises(ValueError):
            self.project(nodes(placement.MAX_NODES + 1))

    def test_plan_binding_and_closed_projection(self):
        projection = self.project(nodes())
        for patch in (dict(plan_sha256="1"*64), dict(host="local"), dict(capacity=[[1, 2]]),
                      dict(capacity=[[1, 2, 3, 6]]), dict(capacity=[[True, 1, 1, 1]])):
            with self.assertRaises(ValueError):
                comparison.evaluate(dict(self.record, nodes=dict(projection, **patch)))
        with self.assertRaises(ValueError):
            placement.assess(projection, self.profile, dict(self.size, target="compose"))

    def test_assemble_then_query_without_copying_node_identities(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()

            def save(name, data):
                path = directory / name
                path.write_bytes(data)
                path.chmod(0o600)
                return path

            command = ["advisor", "assemble", "--nodes", save("nodes", encode(nodes()))]
            for side in comparison.SIDES:
                run = self.record[side]
                command.extend(["--" + side, save(side, encode(run["profile"]) + b"\n"),
                                "--" + side + "-workload", run["workload_sha256"]])
            result = launch(*command, raw=encode(self.record["policy"]))
        self.assertNotIn(b"private-", result)
        self.assertNotIn(b"local-notes", result)
        report = comparison.evaluate(decode(result))
        view = service_tools.Session(report).invoke("mog_change_capacity",
                                                    dict(report_sha256=report["report_sha256"]))
        self.assertEqual(view["placement"]["nodes"], 3)
        self.assertNotIn(b"capture_sha256", encode(view))
        self.assertNotIn(b'"capacity":', encode(view))
