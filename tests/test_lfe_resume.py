"""Partitioning must preserve the original study, recipe, unit and worker identities."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lfe import evidence, reference, runtime, study, worker
from lfe.__main__ import arguments, run
from lfe.catalog import encode, identity
from tests.lfe_fixtures import observations


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.keys = ["cds-customer-data", "rtdip", "cds-power-systems-data", "sogno", "arras"]
        self.doc = study.template(self.keys)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name).resolve()
        self.config = self.directory / "study.json"
        self.config.write_bytes(encode(self.doc))
        self.partial = self.directory / "saved.jsonl"
        self.launches = []
        self.options = dict(engine="apple", images=self.directory, study=self.doc)

    def execute(self, key, request):
        self.launches.append(key)
        self.assertEqual(request, study.task(self.doc, key))
        return worker.receipt(identity(key), reference.answer(request), request)

    def save(self, records):
        self.partial.write_bytes(b"".join(encode(r) + b"\n" for r in records))

    def cli(self, *options):
        argv = ["run", "--study", str(self.config), "--engine", "apple", "--images", str(self.directory), *options]
        output = run(arguments().parse_args(argv), io.BytesIO())
        return list(evidence.read_records(io.BytesIO(output.encode())))

    def test_interleaved_inputs_resume_to_the_same_ordered_report(self):
        with patch.object(runtime, "launcher", return_value=(self.execute, "arm64")) as prepare:
            part = self.cli("--only", "sogno", "--only", "cds-customer-data")
            self.assertEqual(self.launches, ["cds-customer-data", "sogno"])
            self.assertEqual(prepare.call_args.args[0], ["cds-customer-data", "sogno"])
            with self.assertRaisesRegex(ValueError, "missing-observation"):
                evidence.compose(self.keys, part, study=self.doc)
            self.save(reversed(part))
            original = self.partial.read_bytes()
            self.launches.clear()
            merged = self.cli("--resume", str(self.partial))
            self.assertEqual(self.partial.read_bytes(), original)
            self.assertEqual(self.launches, ["rtdip", "cds-power-systems-data", "arras"])
            self.assertEqual(prepare.call_args.args[0], sorted(self.launches))
            self.assertEqual(merged, self.cli())
            self.assertEqual([r["project"] for r in merged], self.keys)
            self.assertEqual(evidence.compose(self.keys, merged, study=self.doc),
                             evidence.compose(self.keys, list(reversed(merged)), study=self.doc))

    def test_changed_or_incomplete_provenance_stops_before_launch(self):
        examples = observations(self.doc)
        last = self.keys[-1]
        req = study.task(self.doc, last)
        invalid = worker.receipt(identity(last), {"load_w": 1}, req)
        other = observations(study.template([last]))
        for records in ([], examples, other, [examples[0]] * 2, [invalid], [None], [{}],
                        [dict(examples[0], architecture="amd64")], observations(study.template(["geisa"]))):
            self.save(records)
            with self.subTest(count=len(records)), patch.object(runtime, "launcher") as launcher:
                with self.assertRaises(ValueError):
                    runtime.run(self.keys, **self.options, resume=self.partial)
                launcher.assert_not_called()

    def test_refuse_to_expand_selection_or_change_scope(self):
        for change in ({"only": ["geisa"]}, {"only": ["arras", "arras"]}, {"only": ["data-services"]},
                       {"only": ["arras"], "study": None}, {"resume": self.partial, "study": None},
                       {"only": ["arras"], "resume": self.partial}):
            with patch.object(runtime, "launcher") as launcher, self.assertRaises(ValueError):
                try:
                    runtime.run(self.keys, **dict(self.options, **change))
                finally:
                    launcher.assert_not_called()

    def test_keep_individual_platform_and_verify_each_row(self):
        first = self.keys[0]
        req = study.task(self.doc, first)
        row = worker.receipt(identity(first, "amd64"), reference.answer(req), req)
        self.save([row])
        with patch.object(runtime, "launcher", return_value=(self.execute, "arm64")):
            merged = runtime.run(self.keys, **self.options, resume=self.partial)
        self.assertEqual(merged[0], row)
        self.assertEqual(self.launches, self.keys[1:])
        with patch.object(runtime, "launcher", return_value=(lambda *_: row, "arm64")):
            with self.assertRaisesRegex(ValueError, "unexpected-architecture"):
                runtime.run(self.keys, **self.options, only=[first])
        with patch.object(runtime, "launcher", return_value=(lambda *_: row, "amd64")):
            with self.assertRaises(ValueError):
                runtime.run(self.keys, **self.options, only=["arras"])


if __name__ == "__main__":
    unittest.main()
