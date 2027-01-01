"""What fits during an update and what still needs an independent operator."""
from copy import deepcopy
import unittest

from gridcore import comparison, deploy, examples, sizing, trials
from lfe.catalog import DATABASE, encode, sha
from test_gridcore_deploy import API, CLASS, doc, kind


def checked(target, shared, mesh=False, image=API, slot="stable", arch="arm64"):
    config = doc(shared)
    args = [target, "--bundle", "unused", "--slot", slot, "--image", image, "--arch", arch]
    if target == "kubernetes":
        if not shared:
            args.extend(["--storage-class", CLASS])
        if mesh:
            args.extend(["--mesh-revision", "r1"])
    elif shared:
        config["database"].update(host="db.example.invalid", durability="single")
        args.extend(["--database-image", "mirror.example.invalid/db/postgres@" + DATABASE[arch]])
    opts = deploy.parser().parse_args(args)
    plan = deploy.render(opts, config)
    result = deploy.check(plan, encode(plan))
    return plan, deploy.profile(opts, config, plan, result)


class SizingTests(unittest.TestCase):
    def test_profiles_hide_private_fields_and_bind_both_renderers(self):
        for arch in ("arm64", "amd64"):
            for target, shared, mesh in (("compose", False, False), ("compose", True, False),
                                         ("kubernetes", False, True), ("kubernetes", True, False)):
                with self.subTest(arch=arch, target=target, shared=shared):
                    plan, profile = checked(target, shared, mesh, arch=arch)
                    size = comparison.validate_profile(profile)
                    self.assertEqual(profile["plan_sha256"], sha(encode(plan)))
                    self.assertEqual(profile["arch"], arch)
                    self.assertFalse(profile["image_checked"])
                    self.assertEqual(size["mesh"], mesh)
                    for private in (b"example.invalid", b"engineer", b"north", b"stable", b"e"*64):
                        self.assertNotIn(private, encode(profile))
                    self.assertEqual(size["maintenance_required"], not (target == "kubernetes" and shared))
                    if target == "compose":
                        services = plan["services"].values()
                        self.assertEqual(size["budget"]["limits"], dict(
                            cpu_m=int(1000 * sum(s["cpus"] for s in services)),
                            memory_mib=sum(int(s["mem_limit"][:-1]) for s in services)))
                        self.assertIsNone(size["budget"]["requests"])
                        self.assertEqual(size["database_scope"], "included" if shared else "embedded")

    def test_surge_and_terminating_work_distinct(self):
        plan, profile = checked("kubernetes", True, True)
        size = comparison.validate_profile(profile)
        actual = kind(plan, "Deployment")["spec"]
        self.assertEqual(size["steady"]["api_instances"], actual["replicas"])
        self.assertEqual(size["rollout"]["api_instances"], actual["replicas"] +
                         actual["strategy"]["rollingUpdate"]["maxSurge"])
        self.assertEqual(size["terminating_allowance"], 2)
        self.assertEqual(size["database_scope"], "separate")
        self.assertEqual(size["steady"]["limits"], dict(cpu_m=3000, memory_mib=1536))
        self.assertEqual(size["budget"], dict(api_instances=5,
                         requests=dict(cpu_m=1750, memory_mib=1920),
                         limits=dict(cpu_m=7500, memory_mib=3840)))
        self.assertEqual(kind(plan, "ResourceQuota")["spec"]["hard"]["pods"], "5")
        for args in (("host", "sqlite", False), ("compose", "postgres", True),
                     ("kubernetes", "other", False), ("kubernetes", "sqlite", 1)):
            with self.assertRaises(ValueError):
                sizing.estimate(*args)

    def test_only_service_image_masked(self):
        for target in ("kubernetes", "compose"):
            original = checked(target, False)[1]
            image = API.partition("@")[0] + "@sha256:" + "b"*64
            change = checked(target, False, image=image)[1]
            self.assertEqual(original["shape_sha256"], change["shape_sha256"])
            self.assertNotEqual(original["plan_sha256"], change["plan_sha256"])
            rotated = checked(target, False, slot="rotated")[1]
            self.assertNotEqual(original["shape_sha256"], rotated["shape_sha256"])

    def test_refuse_invalid_profile(self):
        profile = checked("compose", True)[1]
        for patch in (dict(arch="x86"), dict(backend="sqlite"), dict(image_checked=1),
                      dict(authenticated=True), dict(operational_authority=True),
                      dict(manifest=API), dict(plan_sha256="a"*63), dict(sizing_sha256="b"*64),
                      dict(cluster="wrong"), dict(settings_sha256="0"*64)):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                comparison.validate_profile(dict(profile, **patch))


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.original = examples.example("steady")

    def compare(self):
        return comparison.evaluate(self.original)

    def test_examples_have_an_explicit_evidence_ceiling(self):
        results = {case: comparison.evaluate(examples.example(case)) for case in examples.CASES}
        for result in results.values():
            self.assertFalse(result["release_authorized"] or result["authenticated"]
                             or result["operational_authority"])
            self.assertIn("illustrative-data", result["missing"])
            self.assertNotEqual(result["outcome"], "human-review")
        self.assertEqual(results["steady"]["outcome"], "needs-evidence")
        self.assertEqual(results["slower"]["holds"], ["throughput-regression"])
        self.assertEqual(results["slower"]["rate_change_bp"], -2857)
        self.assertEqual(results["storage"]["outcome"], "hold")
        self.assertIn("candidate.storage-failed", results["storage"]["holds"])
        self.assertIn("candidate.process-changed", results["restart"]["holds"])
        self.assertEqual(results["capacity"]["holds"], ["cpu-budget", "memory-budget"])
        self.assertEqual(results["capacity"]["budget_remaining"], dict(cpu_m=-1500, memory_mib=-768))
        self.assertIn("baseline.missing-window", results["plan"]["missing"])

    def test_replay_integrity_and_human_ceiling(self):
        # Exercise the arithmetic for asserted inputs. The service cannot authenticate the author.
        self.original["basis"] = "supplied"
        for side in comparison.SIDES:
            self.original[side]["profile"]["image_checked"] = True
        self.assertIn("distinct-source-inventories", self.compare()["missing"])
        self.original["candidate"]["profile"]["code_sha256"] = "d"*64
        for row in self.original["candidate"]["samples"]:
            row["code_sha256"] = "d"*64
        self.assertIn("node-evidence", self.compare()["missing"])
        self.original["nodes"] = examples.example("fragmented")["nodes"]
        self.original["nodes"]["capacity"] = [[3000, 1536, 640, 5] for _ in range(3)]
        before = deepcopy(self.original)
        report = self.compare()
        self.assertEqual(self.original, before)
        self.assertEqual(self.compare(), report)
        self.assertEqual(report["input_sha256"], sha(encode(before)))
        self.assertEqual(report["outcome"], "human-review")
        self.assertFalse(report["release_authorized"] or report["authenticated"])
        self.assertEqual(report.pop("report_sha256"), sha(encode(report)))
        digest = self.compare()["report_sha256"]
        self.original["policy"]["memory_mib"] += 1
        self.assertEqual(report["policy"], before["policy"])
        self.assertNotEqual(self.compare()["report_sha256"], digest)
        self.original["policy"].update(cpu_m=7500, memory_mib=3840)
        self.assertEqual(self.compare()["budget_remaining"], dict(cpu_m=0, memory_mib=0))

    def test_same_image_scope_and_workload(self):
        candidate = self.original["candidate"]
        baseline = self.original["baseline"]
        candidate["workload_sha256"] = "f"*64
        self.assertIn("different-workload", self.compare()["holds"])
        candidate["samples"] = deepcopy(baseline["samples"])
        candidate["profile"] = dict(baseline["profile"], shape_sha256="f"*64)
        result = self.compare()
        self.assertTrue({"shared-process", "no-image-change", "outside-image-scope"}
                        <= set(result["holds"]))
        self.assertIsNone(result["rate_change_bp"])

    def test_maintenance_and_mesh_policies(self):
        self.original = examples.example("plan")
        for index, side in enumerate(comparison.SIDES):
            img = "mirror.example.invalid/app@" + "sha256:" + ("ab"[index] * 64)
            self.original[side]["profile"] = checked("compose", False, image=img)[1]
        self.assertEqual(self.compare()["holds"], ["maintenance-required", "mesh-required"])
        self.original["policy"].update(maintenance_allowed=True, mesh_required=False)
        self.assertEqual(self.compare()["outcome"], "needs-evidence")

    def test_ratio_uses_exact_counts_and_spans(self):
        policy = self.original["policy"]
        baseline = dict(span_ms=18000, totals=dict(requests=40, successes=40))
        trial = dict(span_ms=20000, totals=dict(requests=40, successes=40))
        holds = set()
        self.assertEqual(comparison.compare_runs(baseline, trial, policy, holds), -1000)
        self.assertFalse(holds)
        trial.update(span_ms=20001)
        self.assertEqual(comparison.compare_runs(baseline, trial, policy, holds), -1000)
        self.assertEqual(holds, {"throughput-regression"})
        trial["totals"].update(requests=41, successes=41)
        comparison.compare_runs(baseline, trial, policy, holds)
        self.assertIn("different-request-count", holds)

    def test_excessive_or_ambiguous_limits(self):
        policy = self.original["policy"]
        for patch in (dict(cpu_m=True), dict(memory_mib=-1), dict(maintenance_allowed=1),
                      dict(mesh_required=None), dict(min_successes=1), dict(max_p95_ms=37),
                      dict(max_rate_drop_pct=51), dict(deploy=True)):
            with self.assertRaises(ValueError):
                comparison.validate_policy(dict(policy, **patch))
        for patch in (dict(basis="verified"), dict(revision="v2"), dict(as_of_ms=1.0),
                      dict(approve=True), dict(candidate=None)):
            with self.assertRaises(ValueError):
                comparison.evaluate(dict(self.original, **patch))
        with self.assertRaises(ValueError):
            trials.digest("0"*64)
