"""Exercise the full-capture contract with small synthetic, architecture-specific receipts."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lfe import __main__ as cli, evidence, qualification as q, reference, study, worker
from lfe.catalog import encode, identity, sha


def rows(arch, keys, doc):
    if doc is None:
        return [worker.receipt(identity(k, arch), evidence.expected(k)) for k in keys]
    values = []
    for key in study.ordered(keys):
        request = study.task(doc, key)
        values.append(worker.receipt(identity(key, arch), reference.answer(request), request))
    return values


def sample(keys, arch="arm64"):
    records = {mode: rows(arch, members, doc) for mode, members, doc in q.cases(keys)}
    return q.capture(keys, arch, records)


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.keys = ["cds-customer-data", "cds-power-systems-data", "rtdip"]

    def test_run_each_case_and_repeat_fixed_labs_only(self):
        names = q.selection(self.keys, True)
        with patch.object(q.runtime, "run", side_effect=lambda keys, study, **kw: rows("arm64", keys, study)) as run:
            parsed = cli.arguments().parse_args(["qualify", *self.keys, "--labs", "--engine", "apple",
                                                 "--images", "private"])
            result = cli.run(parsed, BytesIO())
        self.assertEqual([len(r.args[0]) for r in run.call_args_list], [5, 5, 3, 3])
        self.assertEqual(result, sample(names))
        self.assertFalse(result["authenticated"])
        self.assertEqual(result["total_receipts"], 16)
        labs = ["data-services", "hyphae-apis"]
        self.assertEqual(sample(labs)["total_receipts"], 4)
        self.assertEqual(len(q.selection(["all"], True)), 44)
        self.assertEqual(len(q.selection(["all"])), 42)

    def test_verify_both_architectures(self):
        a, b = [sample(self.keys, arch) for arch in ("arm64", "amd64")]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "other.json"
            path.write_bytes(encode(b))
            args = cli.arguments().parse_args(["verify-qualification", *self.keys, "--other", str(path)])
            result = cli.run(args, BytesIO(encode(a)))
            self.assertEqual(result["receipts"], 24)
            self.assertEqual(set(result["matching_results_sha256"]), set(a["cases"]))
            self.assertEqual(result["qualification_sha256"]["amd64"], b["qualification_sha256"])
            path.write_bytes(encode(a))
            with self.assertRaises(ValueError):
                cli.run(args, BytesIO(encode(a)))

    def test_fail_on_wrong_cases_plan_manifests_and_recomputed_digests(self):
        def corrupt(doc):
            doc["records"]["repeat"][0]["result"].clear()
        for change in [corrupt, lambda d: d["records"].pop("alternate"),
                       lambda d: d["records"]["standard"].reverse(),
                       lambda d: d["records"]["fixed"].pop(),
                       lambda d: d["records"].update(extra=[]),
                       lambda d: d.update(authenticated=True), lambda d: d["manifests"].clear(),
                       lambda d: d.update(total_receipts=True)]:
            capture = sample(self.keys)
            change(capture)
            capture.pop("qualification_sha256")
            capture["qualification_sha256"] = sha(encode(capture))
            with self.assertRaises(ValueError):
                q.review(self.keys, "arm64", BytesIO(encode(capture)))
        for raw in (b"{}", b"[]", b"x" * (q.MAX_CAPTURE + 1), encode(sample(self.keys)) + b"{}"):
            with self.assertRaises(ValueError):
                q.review(self.keys, "arm64", BytesIO(raw))

    def test_failure_does_not_attempt_later_cases(self):
        with patch.object(q.runtime, "run", side_effect=ValueError("stopped")) as run:
            with self.assertRaisesRegex(ValueError, "stopped"):
                q.execute(self.keys, engine="apple", images="unused")
            self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
