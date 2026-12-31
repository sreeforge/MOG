"""No partial summaries or unverified project text should be emitted."""
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest

from lfe import catalog, evidence, report, study, worker
from lfe.__main__ import arguments, run
from lfe.catalog import encode
from tests.lfe_fixtures import fixed, observations


class ReportTests(unittest.TestCase):
    def test_each_independent_project_and_both_optional_labs(self):
        for name, spec in catalog.catalog(labs=True).items():
            with self.subTest(name=name):
                raw = report.render([name], fixed([name]))
                self.assertIn("| " + spec["name"] + " | arm64 |", raw)
                self.assertNotIn("Agreement across projects", raw)
                self.assertNotIn("Storage and transfer limits", raw)
                self.assertNotIn("None", raw)

    def test_reordering_limits_and_storage(self):
        for alternate in (False, True):
            doc = study.template(["all"], alternate=alternate)
            rows = observations(doc)
            text = report.render(["all"], reversed(rows), doc=doc)
            self.assertEqual(text, report.render(doc["projects"], rows, doc=doc))
            self.assertIn(evidence.compose(["all"], rows, study=doc)["comparison_sha256"], text)
            self.assertEqual(text.count("| arm64 |"), 42)
            self.assertIn("3,000 |", text)
            self.assertEqual(text.count("Limit exceeded."), 3 if alternate else 0)
            self.assertIn("Read reference trace with 327 points", text)
            self.assertNotIn("IDA simulation matched", text)
            self.assertNotIn("None", text)

    def test_meter_rate_join_uses_exact_units_and_requires_both_values(self):
        for producer in ("cds-customer-data", "cds-power-systems-data", "rtdip", "sef"):
            names = [producer, "urpx"]
            doc = study.template(names)
            doc["parameters"]["readings_kwh"] = [1, 1, 1, 2]
            rows = observations(doc)
            summary = evidence.compose(names, rows, study=doc)
            self.assertEqual(summary["derived"]["hourly_energy_charge_eur"], .625)
            self.assertIn("0.625 EUR", report.render(names, rows, doc=doc))
            for key in names:
                self.assertNotIn("hourly_energy_charge_eur", evidence.compose([key], fixed([key]))["derived"])
        names = ["shapeshifter", "urpx"]
        doc = study.template(names, alternate=True)
        text = report.render(names, observations(doc), doc=doc)
        self.assertIn("90 minutes, response matched", text)
        self.assertIn("125 EUR/MWh", text)
        self.assertNotIn("hourly energy charge", text)

    def test_platform_evidence_is_explicit(self):
        record = worker.receipt(catalog.identity("dynawo", "amd64"), evidence.expected("dynawo"))
        raw = report.render(["dynawo"], [record])
        self.assertIn("IDA simulation matched 327 points", raw)
        self.assertIn("| amd64 |", raw)

    def test_no_report_from_an_edited_or_missing_receipt(self):
        doc = study.template(["flexmeasures", "citylearn"])
        rows = observations(doc)
        broken = deepcopy(rows)
        broken[0]["result"]["energy_kwh"][1] = 0
        for invalid in (broken, rows[:1], rows + rows):
            with self.assertRaises(ValueError):
                report.render(doc["projects"], invalid, doc=doc)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "case.json"
            path.write_bytes(encode(doc))
            args = arguments().parse_args(["report", "--study", str(path)])
            text = run(args, io.BytesIO(b"".join(encode(r) + b"\n" for r in rows)))
            self.assertIn("-1,280 EUR net", text)
            self.assertIn("| headroom | 1 | 3,000 |", text)
