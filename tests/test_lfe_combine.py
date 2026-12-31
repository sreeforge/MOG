"""Only compatible independent studies can form a proposal. No receipt is relabeled."""
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest

from lfe import combine, evidence, reference, study, worker
from lfe.__main__ import arguments, run
from lfe.catalog import encode, identity, select, sha
from tests.lfe_fixtures import observations


def part(keys, *, arch="arm64", alternate=False):
    doc = study.template(keys, alternate=alternate)
    records = []
    for key in keys:
        task = study.task(doc, key)
        records.append(worker.receipt(identity(key, arch), reference.answer(task), task))
    return doc, records


class CombinedStudyTests(unittest.TestCase):
    def test_all_projects_individually_against_a_joint_study(self):
        names = select(["all"])
        parts = [part([name], arch="arm64" if i % 2 else "amd64", alternate=True)
                 for i, name in enumerate(names)]
        saved = deepcopy(parts)
        result, rows = combine.reconcile(parts)
        self.assertEqual(parts, saved)
        self.assertEqual(rows, [p[1][0] for p in parts])
        self.assertEqual(combine.reconcile(reversed(parts)), (result, rows))
        self.assertEqual(len(result["sources"]), len(names))
        self.assertEqual(set(result["architectures"].values()), {"arm64", "amd64"})
        doc = study.template(names, alternate=True)
        self.assertEqual(result["proposed_study"], doc)
        self.assertEqual(sha(encode(doc)), result["proposed_study_sha256"])
        paired = evidence.compose(names, observations(doc), study=doc)
        for field in ("comparisons", "derived"):
            self.assertEqual(result[field], paired[field])
        for original, receipts in parts:
            digest = sha(encode(original))
            actual = evidence.compose(original["projects"], receipts, study=original)
            source = result["sources"][digest]
            self.assertEqual(source["comparison_sha256"], actual["comparison_sha256"])
            self.assertEqual(source["records"], actual["records"])
        self.assertFalse(result["authenticated"])
        self.assertFalse(result["operational_authority"])
        check = result.pop("combination_sha256")
        self.assertEqual(check, sha(encode(result)))
        with self.assertRaises(ValueError):
            evidence.compose(names, rows, study=doc)

    def test_accept_distinct_choices_but_require_identical_shared_inputs(self):
        left, right = part(["rtdip"]), part(["urpx"], alternate=True)
        result, _ = combine.reconcile([left, right])
        self.assertEqual(result["proposed_study"]["parameters"]["billing_start_day"], 20)
        with self.assertRaisesRegex(ValueError, "conflicting-study-inputs"):
            combine.reconcile([left, part(["arras"], alternate=True)])
        # Equal totals alone do not make different time series interchangeable.
        other = study.template(["cds-customer-data"])
        other["parameters"]["readings_kwh"].reverse()
        with self.assertRaisesRegex(ValueError, "conflicting-study-inputs"):
            combine.reconcile([left, (other, observations(other))])

    def test_split_projects_read_only_their_own_inputs(self):
        doc = study.template(["all"], alternate=True)
        doc["parameters"].update(readings_kwh=[240, 320, 790, 450], nominal_kv=14)
        parts = []
        for name in doc["projects"]:
            one = combine.subset(doc, [name])
            self.assertEqual(set(one["parameters"]), set(study.fields([name])))
            self.assertEqual(study.task(doc, name)["parameters"], study.task(one, name)["parameters"])
            parts.append((one, observations(one)))
        result, _ = combine.reconcile(parts)
        self.assertEqual(result["proposed_study"], doc)
        child = combine.subset(doc, ["rtdip"])
        child["parameters"]["readings_kwh"][0] = 1
        self.assertEqual(doc["parameters"]["readings_kwh"][0], 240)
        for group in (["all"], ["billing"], ["rtdip", "rtdip"], ["trolie"], ["data-services"], []):
            with self.subTest(group=group), self.assertRaises(ValueError):
                combine.subset(child, group)

    def test_no_overlap_missing_rows_or_wrong_studies(self):
        a = part(["openstef", "rtdip"])
        b, rows = part(["smart-hems-benchmark"])
        for parts in ([], [a], [a, a], [a, part(["openstef"])], [a, (b, [])],
                      [a, (b, rows * 2)], [a, (b, a[1])], [a, (b, [dict(rows[0], result={})])]):
            with self.assertRaises(ValueError):
                combine.reconcile(parts)

    def test_shared_projects_preserve_both_receipts_but_count_quantities_once(self):
        parts = [part(["cds-customer-data", "rtdip"]), part(["rtdip", "urpx"], arch="amd64"),
                 part(["rtdip", "cds-power-systems-data", "urpx"])]
        saved = deepcopy(parts)
        shared = ["urpx", "rtdip"]
        result, rows = combine.reconcile(parts, shared=shared)
        self.assertEqual(parts, saved)
        self.assertEqual(result["revision"], "mog.lfe-combination/v2")
        self.assertEqual(result["shared"], sorted(shared))
        self.assertEqual(result["architectures"]["rtdip"], ["amd64", "arm64"])
        self.assertEqual(result["derived"]["hourly_total_kwh"], 1800)
        self.assertEqual(result["derived"]["hourly_energy_charge_eur"], 225)
        self.assertEqual(len(rows), 4)
        self.assertEqual(combine.reconcile(reversed(parts), shared=shared[::-1]), (result, rows))
        for original, receipts in parts:
            source = result["sources"][sha(encode(original))]
            for row in receipts:
                self.assertEqual(source["records"][row["project"]], row["record_sha256"])
                self.assertEqual(source["architectures"][row["project"]], row["architecture"])

    def test_shared_list_is_exact_and_repeated_studies_are_refused(self):
        a = part(["cds-customer-data", "rtdip"])
        b = part(["rtdip", "urpx"])
        for shared in (None, [], ["all"], ["rtdip", "rtdip"], ["rtdip", "urpx"], ["urpx"], ["bad"]):
            with self.subTest(shared=shared), self.assertRaises(ValueError):
                combine.reconcile([a, b], shared=shared)
        with self.assertRaisesRegex(ValueError, "duplicate-study"):
            combine.reconcile([a, part(a[0]["projects"], arch="amd64")], shared=a[0]["projects"])
        with self.assertRaisesRegex(ValueError, "conflicting-study-inputs"):
            combine.reconcile([a, part(["rtdip"], alternate=True)], shared=["rtdip"])
        for index in (0, 1):
            parts = deepcopy([a, b])
            row = next(r for r in parts[index][1] if r["project"] == "rtdip")
            row["result"]["energy_kwh"] += 1
            with self.assertRaises(ValueError):
                combine.reconcile(parts, shared=["rtdip"])

    def test_shared_cli_identifies_all_platforms_and_never_publishes_replacement_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            options = ["combine", "--shared", "rtdip"]
            left = part(["rtdip", "geisa"])
            right = part(["rtdip", "openstef"], arch="amd64")
            for i, (doc, rows) in enumerate([left, right]):
                path = Path(tmp) / str(i)
                path.write_bytes(encode(doc))
                path.with_suffix(".jsonl").write_bytes(b"".join(encode(row) + b"\n" for row in rows))
                options.extend(["--input", str(path), str(path.with_suffix(".jsonl"))])
            result = run(arguments().parse_args(options), io.BytesIO())
            self.assertNotIn("records", result)
            text = run(arguments().parse_args(options + ["--format", "markdown"]), io.BytesIO())
            self.assertIn("rtdip appeared in 2 distinct studies", text)
            self.assertIn(result["combination_sha256"], text)
            self.assertEqual(text.count("RTDIP) |"), 2)

    def test_cli_formats_and_no_filenames_or_new_attestations(self):
        with tempfile.TemporaryDirectory() as tmp:
            options = []
            parts = [part(["cds-customer-data"]), part(["sogno", "arras"], arch="amd64")]
            for num, (doc, records) in enumerate(parts):
                study_file = Path(tmp) / f"private-{num}.json"
                data_file = Path(tmp) / f"private-{num}.jsonl"
                study_file.write_bytes(encode(doc))
                data_file.write_bytes(b"".join(encode(r) + b"\n" for r in reversed(records)))
                options.extend(["--input", str(study_file), str(data_file)])

            def cli(fmt, *opts):
                parsed = arguments().parse_args(["combine", *options, "--format", fmt, *opts])
                return run(parsed, io.BytesIO())

            proof = cli("json")
            self.assertEqual(cli("study"), proof["proposed_study"])
            text = cli("markdown")
            self.assertIn(proof["combination_sha256"], text)
            self.assertIn("The source studies ran separately", text)
            self.assertIn("| amd64 |", text)
            self.assertIn("| arm64 |", text)
            self.assertNotIn("private-", text)
            self.assertNotIn("private-", str(proof))
            self.assertNotIn("comparison_sha256", proof)
            parent = Path(tmp) / "parent.json"
            parent.write_bytes(encode(proof["proposed_study"]))
            self.assertEqual(proof, cli("json", "--expect", str(parent)))
            parsed = arguments().parse_args(["subset", "arras", "sogno", "--study", str(parent)])
            self.assertEqual(run(parsed, io.BytesIO()), parts[1][0])
            for wrong in (study.template(["all"]), parts[0][0],
                          study.template(proof["proposed_study"]["projects"], alternate=True)):
                parent.write_bytes(encode(wrong))
                with self.assertRaisesRegex(ValueError, "different-combined-study"):
                    cli("markdown", "--expect", str(parent))
            data_file.write_text("null\n")
            for fmt in ("json", "markdown", "study"):
                with self.assertRaises(ValueError):
                    cli(fmt)


if __name__ == "__main__":
    unittest.main()
