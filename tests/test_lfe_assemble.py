"""Changing the project selection must not silently change a retained assumption."""
from copy import deepcopy
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lfe import assemble, combine, study
from lfe.__main__ import arguments, run
from lfe.catalog import catalog, encode, sha


class AssemblyTests(unittest.TestCase):
    def test_all_independent_projects_reconstruct_the_parent_in_any_order(self):
        for alternate in (False, True):
            parent = study.template(["all"], alternate=alternate)
            parent["parameters"]["nominal_kv"] = 13
            sources = [combine.subset(parent, [key]) for key in catalog()]
            self.assertEqual(parent, assemble.assemble(sources))
            first = assemble.assemble(sources, review=True)
            second = assemble.assemble(list(reversed(sources)), review=True)
            self.assertEqual(encode(first), encode(second))
            self.assertEqual(first["example_fields"], [])
            self.assertEqual(first["study_sha256"], sha(encode(parent)))
            self.assertEqual(first.pop("assembly_sha256"), sha(encode(first)))

    def test_overlap_preserves_every_shared_value_without_aliasing(self):
        left = study.template(["cds-customer-data", "rtdip"])
        right = study.template(["rtdip", "power-grid-model"])
        for doc in (left, right):
            doc["parameters"]["readings_kwh"] = [315, 486, 765, 143]
        saved = deepcopy(left)
        options = dict(add=["powsybl"], drop=["power-grid-model"])
        out = assemble.assemble([left, right], **options)
        self.assertEqual(out["projects"], ["cds-customer-data", "powsybl", "rtdip"])
        review = assemble.assemble([left, right], review=True, **options)
        self.assertEqual(review["shared"], ["rtdip"])
        self.assertEqual(review["removed"], ["power-grid-model"])
        self.assertEqual(review["added"], ["powsybl"])
        self.assertEqual(review["example_fields"], [])
        self.assertEqual(len(review["retained"]["readings_kwh"]), 2)
        self.assertEqual(assemble.assemble([right, left, left], review=True, **options), review)
        self.assertEqual(out["parameters"], right["parameters"])
        out["parameters"]["readings_kwh"][0] = 12
        self.assertEqual(left, saved)
        self.assertEqual(right["parameters"]["readings_kwh"][0], 315)

    def test_fill_only_missing_fields_and_report_unused_values(self):
        left = study.template(["rtdip", "citrineos"])
        left["parameters"]["readings_kwh"] = [1, 2, 3, 4]
        options = dict(add=["sogno"], drop=["rtdip", "citrineos"], fill="alternate")
        result = assemble.assemble([left], **options)
        expected = study.template(["sogno"], alternate=True)
        expected["parameters"]["readings_kwh"] = [1, 2, 3, 4]
        self.assertEqual(result, expected)
        report = assemble.assemble([left], review=True, **options)
        self.assertEqual(report["dropped_fields"], ["charge_ma"])
        self.assertEqual(set(report["example_fields"]), expected["parameters"].keys() - {"readings_kwh"})
        self.assertEqual(report["example_set"], "alternate")
        self.assertEqual(assemble.assemble([study.template(["arras"])], add=["all"]), study.template(["all"]))

    def test_no_precedence_or_unvalidated_combinations(self):
        a = study.template(["rtdip"])
        b = study.template(["cds-customer-data"], alternate=True)
        for docs in ([a, b], [b, a]):
            with self.assertRaisesRegex(ValueError, "conflict-readings-kwh"):
                assemble.assemble(docs)
        a["parameters"]["readings_kwh"] = [2]*4
        with self.assertRaisesRegex(ValueError, "variable-readings-required"):
            assemble.assemble([a], add=["opensynth"])
        for items, opts in (([], {}), ([a]*43, {}), ([a], dict(drop=["rtdip"])),
                            ([a], dict(drop=["cupid"])), ([a], dict(add=["rtdip"], drop=["rtdip"])),
                            ([a], dict(add=["data-services"])), ([a], dict(add=["../rtdip"])),
                            ([dict(a, operational_authority=True)], {})):
            with self.assertRaises(ValueError):
                assemble.assemble(items, **opts)

    def test_cli_saves_only_a_normal_study_and_keeps_paths_out_of_review(self):
        parser = arguments()
        with TemporaryDirectory() as tmp:
            cmd = ["assemble", "--add", "powsybl", "--drop", "arras"]
            for key in ("rtdip", "arras"):
                p = Path(tmp) / key
                p.write_bytes(encode(study.template([key])))
                cmd.extend(["--source", str(p)])
            doc = run(parser.parse_args(cmd), io.BytesIO())
            info = run(parser.parse_args(cmd + ["--review"]), io.BytesIO())
            self.assertEqual(doc, study.template(["powsybl", "rtdip"]))
            self.assertEqual(sha(encode(doc)), info["study_sha256"])
            self.assertNotIn(str(tmp).encode(), encode(info))
