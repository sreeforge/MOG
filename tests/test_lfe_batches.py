"""Offline group release, including recovery after a partial application of conditional patches."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lfe import approval, batches, compatibility, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import fixed, observations, policy_lists, projected
from tests.test_lfe_approval import POLICY, SIGNATURE, START, key
from tests.test_lfe_observed import REGISTRY, capture

NAMES = ["cds-customer-data", "geisa", "rtdip", "cds-power-systems-data"]


def snapshot(doc, done):
    raw = capture(doc, names=NAMES, parallelism=2)
    items = []
    for i in range(len(NAMES)):
        job, pod = raw["items"][i*2:i*2+2]
        items.append(job)
        if job["metadata"]["name"][4:] in done:
            items.append(pod)
        else:
            job["metadata"].update(resourceVersion=str(i + 10), generation=1)
            job["spec"]["suspend"] = True
            job["status"] = {"conditions": [{"type": "Suspended", "status": "True"}]}
    raw["items"] = items[::-1]
    return raw


class BatchTests(unittest.TestCase):
    def test_no_consumer_in_the_same_batch_as_a_selected_producer(self):
        doc = study.template(["all"])
        graph = compatibility.connections(doc)
        for limit in (1, 2, 3, 8, 42):
            groups = batches.schedule(["all"], limit, doc)["batches"]
            self.assertEqual([k for group in groups for k in group], graph["order"])
            done = set()
            for group in groups:
                self.assertTrue(1 <= len(group) <= limit)
                for k in group:
                    self.assertLessEqual(set(graph["routes"].get(k, {}).values()), done)
                done.update(group)
        for invalid in (True, 0, 43):
            with self.assertRaisesRegex(ValueError, "invalid-concurrency"):
                batches.schedule(["all"], invalid, doc)

    def test_recover_only_unfinished_members_before_moving_on(self):
        doc = study.template(NAMES, alternate=True)
        rows = {r["project"]: r for r in observations(doc)}

        def request(n, done):
            return batches.patches(NAMES, REGISTRY, snapshot(doc, done),
                                   [rows[k] for k in reversed(done)], n, 2, doc=doc)

        self.assertEqual(batches.schedule(NAMES, 2, doc)["batches"], [NAMES[:2], [NAMES[2]], [NAMES[3]]])
        start = request(1, [])
        self.assertEqual(list(start["patches"]), NAMES[:2])
        self.assertEqual(list(request(1, ["geisa"])["patches"]), [NAMES[0]])
        self.assertEqual(list(request(2, NAMES[:2])["patches"]), ["rtdip"])
        self.assertEqual(list(request(3, NAMES[:3])["patches"]), [NAMES[3]])
        for n, done in ((0, []), (1, NAMES[:2]), (1, ["rtdip"]), (2, ["geisa"]), (3, NAMES[:2]), (4, [])):
            with self.assertRaises(ValueError):
                request(n, done)
        for name, ops in start["patches"].items():
            self.assertEqual(ops[1]["value"], "mog-" + name)
            self.assertTrue(all(op["op"] == "test" for op in ops[:-1]))
            self.assertEqual(ops[-1], {"op": "replace", "path": "/spec/suspend", "value": False})

    def test_no_patch_with_unsettled_state_or_unverified_results(self):
        doc = study.template(NAMES)
        row = next(r for r in observations(doc) if r["project"] == "geisa")
        valid = snapshot(doc, ["geisa"])
        for rows in ([], [row, row], [dict(row, architecture="amd64")], [dict(row, result={})], fixed(["geisa"])):
            with self.assertRaises(ValueError):
                batches.patches(NAMES, REGISTRY, valid, rows, 1, 2, doc=doc)
        next(x for x in valid["items"] if x["kind"] == "Pod")["status"]["phase"] = "Running"
        with self.assertRaises(ValueError):
            batches.patches(NAMES, REGISTRY, valid, [row], 1, 2, doc=doc)
        self.assertEqual(set(batches.patches(NAMES, REGISTRY, snapshot(None, NAMES[:2]),
                                             fixed(NAMES[:2]), 2, 2)["patches"]), set(NAMES[2:]))
        with self.assertRaisesRegex(ValueError, "parallel-review-only"):
            batches.patches(NAMES, REGISTRY, valid, [row], 1, 1, doc=doc)

    def test_cli_signatures_bind_the_quota_before_returning_patches(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            doc = study.template(NAMES)
            guards, access = policy_lists(NAMES, REGISTRY, study=doc, parallelism=2)
            trust = dict(POLICY, revision="mog.lfe-trust/v2", collect=key(3))
            maps = projected(NAMES, REGISTRY, study=doc, parallelism=2)
            opts = ["--registry", REGISTRY, "--directory", str(folder), "--parallelism", "2"]
            for name, obj in (("study", doc), ("trust", trust), ("guards", guards), ("access", access),
                              ("configmaps", maps), ("snapshot", snapshot(doc, []))):
                path = folder / name
                path.write_bytes(encode(obj))
                opts.extend(["--" + name, str(path)])
            for role in approval.ROLES:
                path = folder / role
                path.write_bytes(SIGNATURE)
                opts.extend(["--" + role + "-signature", str(path)])

            def action(*args, rows=()):
                data = BytesIO(b"".join(encode(r) + b"\n" for r in rows))
                return run(arguments().parse_args([*args, *opts]), data)

            schedule = run(arguments().parse_args(["batches", "--study", str(folder / "study"),
                                                   "--parallelism", "2"]), BytesIO())
            self.assertEqual(schedule["batches"][0], NAMES[:2])
            with patch.object(approval.bundle, "verify", return_value={"release_sha256": "a"*64}), \
                    patch.object(approval, "current", return_value=START), \
                    patch.object(approval, "signature") as signature:
                result = action("next-batch", "--batch", "1")
                self.assertEqual(signature.call_count, 2)
                self.assertEqual(result["approval_sha256"], sha(signature.call_args.args[2]))
                self.assertEqual(list(result["patches"]), NAMES[:2])
                (folder / "snapshot").write_bytes(encode(capture(doc, names=NAMES, parallelism=2)))
                statement = action("collection-request", rows=observations(doc))
                self.assertEqual(statement["parallelism"], 2)
                self.assertEqual(statement["approval_sha256"], result["approval_sha256"])
                self.assertEqual(statement["plan_sha256"], result["plan_sha256"])
                (folder / "configmaps").write_bytes(encode(dict(maps, items=maps["items"][:-1])))
                signature.reset_mock()
                with self.assertRaises(ValueError):
                    action("next-batch", "--batch", "1")
                signature.assert_not_called()


if __name__ == "__main__":
    unittest.main()
