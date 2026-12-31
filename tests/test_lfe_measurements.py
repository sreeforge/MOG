"""The SQL read model must agree with the full, verified event."""
import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lfe import events, measurements, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode
from tests.lfe_fixtures import fixed, observations


class MeasurementTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / "measurements.db"
        self.doc = study.template(["all"], alternate=True)
        self.rows = observations(self.doc)
        with events.local(self.path) as journal:
            self.key = journal.enqueue(self.doc["projects"], reversed(self.rows), study=self.doc)["event_id"]

    def query(self, *options):
        args = arguments().parse_args(["measurements", "--database", str(self.path),
                                      "--event", self.key, *options])
        return run(args, io.BytesIO())

    def test_all_projects_csv_and_numeric_arrays(self):
        report = self.query()
        self.assertFalse(report["operational_authority"])
        self.assertEqual(report["event_id"], self.key)
        self.assertEqual(sorted({r["project"] for r in report["rows"]}), self.doc["projects"])
        args = ("--project", "rtdip", "--pointer", "/readings_kwh")
        values = self.query(*args)["rows"]
        self.assertEqual([r["pointer"] for r in values], ["/readings_kwh/" + str(i) for i in range(4)])
        expected = next(r for r in self.rows if r["project"] == "rtdip")
        self.assertEqual([r["value"] for r in values], expected["result"]["readings_kwh"])
        data = list(csv.DictReader(io.StringIO(self.query("--format", "csv"))))
        self.assertEqual(len(data), len(report["rows"]))
        for item, row in zip(data, report["rows"], strict=True):
            self.assertEqual(item.pop("event_id"), self.key)
            item["value"] = json.loads(item.pop("value_json"))
            self.assertEqual(encode(item), encode(row))

    def test_missing_fields_and_tampered_unselected_receipt(self):
        for flags in [("--project", "unknown"), ("--pointer", "/readings_kw")]:
            with self.assertRaisesRegex(ValueError, "no-matching-measurements"):
                self.query(*flags)
        with events.local(self.path) as journal:
            before = journal.pending()
            payload = json.loads(journal.lookup(self.key))
            payload["receipts"][-1]["result"].clear()
            journal.execute("UPDATE mog_lfe_event SET payload = ?", (encode(payload).decode(),))
            self.assertEqual(len(before), 1)
        with self.assertRaises(ValueError):
            self.query("--project", "rtdip")

    def test_inbox_requires_the_same_event_and_leaves_delivery_state_untouched(self):
        with events.local(self.path) as journal:
            names = ["cds-customer-data", "rtdip"]
            key = journal.enqueue(names, fixed(names))["event_id"]
            with self.assertRaisesRegex(ValueError, "measurement-count"):
                measurements.read(journal, key, inbox=True)
            before = journal.pending()
            self.assertTrue(journal.accept(events.TOPIC, key, journal.lookup(key)))
            self.assertEqual(measurements.read(journal, key), measurements.read(journal, key, inbox=True))
            self.assertEqual(before, journal.pending())

    def test_pointer_escaping_and_types(self):
        value = {"a/b~": [False, 0, 0.0, "", [], {}, None]}
        fields = list(measurements.fields(value))
        self.assertEqual([k for k, t, v in fields], ["/a~1b~0/" + str(i) for i in range(7)])
        self.assertEqual([t for k, t, v in fields],
                         ["boolean", "integer", "number", "string", "array", "object", "null"])


if __name__ == "__main__":
    unittest.main()
