"""Small synthetic examples can cross studies without copying execution evidence."""
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest

from lfe import samples, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode
from tests.lfe_fixtures import observations


def ingest(name, data, target):
    return samples.read(name, target, io.BytesIO(encode(data)))


class SampleTests(unittest.TestCase):
    def test_round_trip_each_shape_and_keep_unrelated_inputs(self):
        names = sorted({k for writers in samples.WRITERS.values() for k in writers})
        original = study.template(names, alternate=True)
        target = study.template(names)
        target["parameters"]["line_milliohm"] = 505
        saved = deepcopy(target)
        rows = observations(original)
        expected = original["parameters"]
        for name in samples.READERS:
            with self.subTest(name=name):
                data = samples.export(name, original, reversed(rows))
                result = ingest(name, data, target)
                self.assertEqual(result["projects"], names)
                self.assertEqual(result["parameters"]["line_milliohm"], 505)
                self.assertEqual(samples.sample(name, result["parameters"]), data)
                changed = samples.inputs(name, data)
                self.assertEqual(changed, {k: expected[k] for k in changed})
                self.assertEqual(target, saved)
                self.assertEqual(len(result), 4)
        demand = samples.export("cds-demand", original, rows)
        self.assertEqual(demand["unit"], "MWh")
        self.assertEqual(demand["demand"][0]["value"], 2.3)
        grid = samples.export("power-grid-model", original, rows)["data"]
        self.assertEqual(grid["sym_load"][0]["p_specified"], 2300000)
        self.assertEqual(grid["node"][0]["u_rated"], 11000)
        for name in ("power-grid-model", "cds-demand"):
            with self.assertRaisesRegex(ValueError, "sample-not-importable"):
                ingest(name, samples.export(name, original, rows), target)

    def test_transfer_between_independent_projects(self):
        for key in ("citrineos", "everest"):
            doc = study.template([key], alternate=True)
            readings = samples.export("ocpp-meter-values", doc, observations(doc))
            target = ingest("ocpp-meter-values", readings, study.template(["geisa"]))
            self.assertEqual(study.task(target, "geisa")["parameters"], {"charge_ma": 6250})
        doc = study.template(["rtdip"], alternate=True)
        data = samples.export("rtdip-usage", doc, observations(doc))
        target = ingest("rtdip-usage", data, study.template(["sogno"]))
        self.assertEqual(study.task(target, "sogno")["parameters"]["energy_kwh"], 2300)
        with self.assertRaisesRegex(ValueError, "sample-target-mismatch"):
            ingest("rtdip-usage", data, study.template(["geisa"]))

    def test_withhold_on_missing_unrelated_records_or_missing_exporter(self):
        doc = study.template(["rtdip", "geisa"])
        rows = observations(doc)
        with self.assertRaisesRegex(ValueError, "sample-project-required"):
            samples.export("cds-usage", doc, rows)
        with self.assertRaises(ValueError):
            samples.export("rtdip-usage", doc, [rows[1]])
        rows[0]["result"]["power_w"] = 0
        with self.assertRaises(ValueError):
            samples.export("rtdip-usage", doc, rows)

    def test_reject_partial_profiles_bad_units_unknown_values_and_changed_clocks(self):
        doc = study.template(["all"])
        for name, path, value in [
            ("cds-usage", ["interval"], 901), ("cds-usage", ["formats", 0, "units"], "Wh"),
            ("cds-usage", ["values", 3, 0, "eu"], 0.5), ("cds-usage", ["values"], []),
            ("rtdip-usage", [0, "Uid"], "other"), ("rtdip-usage", [1, "Value"], True),
            ("rtdip-usage", [2, "Timestamp"], 1735689600), ("rtdip-usage", [0, "extra"], "unexpected"),
            ("geisa", ["geisa-instantaneous-quantities", "phase-a", "active-power-micro-w-sum"], 400),
            ("ocpp-meter-values", ["evseId"], True),
            ("ocpp-meter-values", ["meterValue", 0, "sampledValue", 0, "value"], 1801),
            ("ocpp-meter-values", ["meterValue", 0, "sampledValue", 0, "unitOfMeasure", "unit"], "kW"),
            ("battery-trace", [0, "Test Time / s"], 1), ("battery-trace", [1, "Current / A"], -1.0101),
            ("trolie-limits", [1, "mw"], 0), ("trolie-limits", [4, "voltage-pu-min"], 1.05),
        ]:
            data = samples.sample(name, doc["parameters"])
            item = data
            for index in path[:-1]:
                item = item[index]
            item[path[-1]] = value
            with self.subTest(name=name, path=path), self.assertRaises(ValueError):
                ingest(name, data, doc)
        for name in samples.READERS:
            for item in ({}, [], [None], [1], "unexpected"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    ingest(name, item, doc)

    def test_refuse_lossy_numbers_duplicate_fields_and_oversized_samples(self):
        doc = study.template(["citrineos"])
        raw = encode(samples.sample("ocpp-meter-values", doc["parameters"]))
        self.assertIn(b"1800.0", raw)
        for bad in (raw.replace(b"1800.0", b"1800.000000000000000001"),
                    raw.replace(b"evseId", b'evseId":1,"evseId'), raw + b" " * samples.MAX_SAMPLE):
            with self.assertRaises(ValueError):
                samples.read("ocpp-meter-values", doc, io.BytesIO(bad))

    def test_cli_uses_streams_without_replacing_source(self):
        doc = study.template(["cds-customer-data"])
        rows = observations(doc)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "study.json"
            path.write_bytes(encode(doc))
            args = ["cds-usage", "--study", str(path)]
            sample = run(arguments().parse_args(["export-sample", *args]), io.BytesIO(encode(rows[0]) + b"\n"))
            sample["values"][2][0]["eu"] = 500
            changed = run(arguments().parse_args(["import-sample", *args]), io.BytesIO(encode(sample)))
            self.assertEqual(changed["parameters"]["readings_kwh"], [420, 450, 500, 450])
            self.assertEqual(path.read_bytes(), encode(doc))


if __name__ == "__main__":
    unittest.main()
