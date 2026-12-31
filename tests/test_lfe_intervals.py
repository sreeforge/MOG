"""Exercise the interval model with offline reference observations."""
from copy import deepcopy
from io import BytesIO
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lfe import intervals, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import observations


def example(names=None):
    doc = study.template(names or [*intervals.METERS, *intervals.SOLVERS, "trolie"])
    doc["parameters"]["readings_kwh"] = [240, 320, 790, 450]
    return doc


def results(hour):
    return [observations(hour.case(i)) for i in range(1, 5)]


def lines(doc):
    return b"".join(encode(row) + b"\n" for row in observations(doc))


class IntervalTests(unittest.TestCase):
    def test_hourly_mean_can_hide_a_high_interval(self):
        doc = example()
        original = deepcopy(doc)
        hour = intervals.Hour(doc, observations(doc))
        cases = results(hour)
        result = hour.analyze(cases)
        self.assertEqual(original, doc)
        self.assertEqual([row["load_kw"] for row in result["quarters"]], [960, 1280, 3160, 1800])
        self.assertEqual(result["total_energy_kwh"], 1800)
        self.assertEqual(result["hourly_mean"]["current_a"], 111.892)
        self.assertEqual(result["maximum_interval_current_a"], 190.041)
        self.assertTrue(result["hidden_by_averaging"])
        self.assertEqual(result["intervals_above_limit"], [3])
        self.assertEqual(result["hourly_model_loss_kwh"], 15.023808)
        self.assertEqual(result["loss_difference_kwh"], 3.03441675)
        self.assertEqual(intervals.distribution_case(result)["parameters"], {
            "limit_a": 120, "peaks_a": [68, 84, 112, 191]})
        for i in (0, -1, True, 1.0, 5):
            with self.assertRaises(ValueError):
                hour.case(i)

    def test_interchangeable_meters_and_solvers_without_ratings(self):
        for meter, solver in product(intervals.METERS, intervals.SOLVERS):
            with self.subTest(meter=meter, solver=solver):
                doc = example([meter, solver])
                hour = intervals.Hour(doc, observations(doc))
                result = hour.analyze(results(hour))
                self.assertEqual(result["maximum_interval_current_a"], 190.041)
                self.assertNotIn("current_limit_a", result)
                self.assertNotIn("current_margin_a", result["hourly_mean"])
                with self.assertRaisesRegex(ValueError, "trolie-limit-required"):
                    intervals.distribution_case(result)

    def test_same_load_preserves_multiplicity_and_no_extra_loss(self):
        doc = example()
        doc["parameters"].update(readings_kwh=[420] * 4, limit_a=1)
        hour = intervals.Hour(doc, observations(doc))
        records = observations(hour.case(1))
        data = hour.analyze([records] * 4)
        self.assertEqual(data["intervals_above_limit"], [1, 2, 3, 4])
        self.assertFalse(data["hidden_by_averaging"])
        self.assertEqual(data["loss_difference_kwh"], 0)
        with self.assertRaisesRegex(ValueError, "distinct-samples"):
            intervals.distribution_case(data)

    def test_wrong_inputs_and_wrong_order_fail_closed(self):
        for names in (["trolie"], ["powsybl"], ["cds-customer-data"]):
            doc = study.template(names)
            with self.assertRaises(ValueError):
                intervals.Hour(doc, observations(doc))
        doc = example()
        with self.assertRaises(ValueError):
            intervals.Hour(doc, observations(doc)[1:])
        hour = intervals.Hour(doc, observations(doc))
        rows = results(hour)
        for wrong in (rows[1:], rows[::-1], rows + rows, [rows[0]] * 4, [rows[0][1:], *rows[1:]]):
            with self.assertRaises(ValueError):
                hour.analyze(wrong)
        changed = hour.case(4)
        changed["parameters"]["nominal_kv"] += 1
        with self.assertRaises(ValueError):
            hour.analyze([*rows[:3], observations(changed)])

    def test_cli_distribution_and_summary(self):
        doc = example()
        hour = intervals.Hour(doc, observations(doc))
        with TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "hour.json"
            source.write_bytes(encode(doc))
            paths = []

            def cli(*opts):
                parsed = arguments().parse_args(["intervals", "--study", str(source), *opts])
                return run(parsed, BytesIO(lines(doc)))

            for index in range(1, 5):
                slot = cli("--slot", str(index))
                self.assertEqual(slot, hour.case(index))
                out = base / f"{index}.jsonl"
                out.write_bytes(lines(slot))
                paths.append(str(out))
            args = ["--quarters", *paths]
            raw = cli(*args)
            self.assertNotIn("covxtreme", raw)
            digest = raw.pop("intervals_sha256")
            self.assertEqual(digest, sha(encode(raw)))
            distribution = cli(*args, "--format", "covxtreme-study")
            result = base / "distribution.jsonl"
            result.write_bytes(lines(distribution))
            args += ["--cdf", str(result)]
            detailed = cli(*args)
            self.assertEqual(detailed["covxtreme"]["at_or_below_limit"], .75)
            report = cli(*args, "--format", "markdown")
            for expected in ("Q3", "-70.041", "75%", "misses", detailed["intervals_sha256"]):
                self.assertIn(expected, report)
            result.write_bytes(lines(study.template(["covxtreme"])))
            with self.assertRaises(ValueError):
                cli(*args)
            with self.assertRaises(ValueError):
                cli("--slot", "1", "--format", "covxtreme-study")
            with self.assertRaises(ValueError):
                cli(*args, "--format", "covxtreme-study")


if __name__ == "__main__":
    unittest.main()
