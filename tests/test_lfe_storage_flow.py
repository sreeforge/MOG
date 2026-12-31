"""Storage and AC flow agreement using offline reference observations."""
from io import BytesIO
from itertools import product
from pathlib import Path
import tempfile
import unittest

from lfe import harbor, intervals, picker, storage_flow, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import observations


def trial(doc=None, feeders=10):
    if doc is None:
        doc = study.template(picker.PRESETS["Storage on AC feeders"])
    return storage_flow.StorageFlow(doc, observations(doc), feeders)


def lines(doc):
    return b"".join(encode(row) + b"\n" for row in observations(doc))


class StorageFlowTests(unittest.TestCase):
    def test_total_balance_weighted_loss_change_and_overloaded_hours(self):
        flow = trial()
        result = flow.analyze([observations(flow.case(i)) for i in range(1, 7)])
        self.assertEqual(result["fleet_energy_kwh"], [6000, 4000, 12000, 16000, 8000, 4000, 6000])
        self.assertEqual(result["fleet_net_charge_kwh"], 0)
        self.assertEqual(result["fleet_storage_cost_eur"], -1280)
        self.assertTrue(result["citylearn_replay"])
        self.assertFalse(result["baseline_above_limit"])
        self.assertEqual(result["hours_above_limit"], [2, 3, 6])
        rows = result["per_feeder_hours"]
        self.assertEqual([r["load_kw"] for r in rows], [1600, 2600, 2200, 1000, 1400, 2000])
        self.assertEqual(sum(r["load_kw"] for r in rows), 6 * 1800)
        base = result["per_feeder_baseline"]["line_loss_w"]
        losses = [(r["line_loss_w"] - base) * 10 / 1000 for r in rows]
        self.assertAlmostEqual(sum(losses), result["fleet_loss_change_kwh"])
        prices = [100, 10, 20, 120, 90, 40]
        cost = sum(loss * price / 1000 for loss, price in zip(losses, prices, strict=True))
        self.assertAlmostEqual(cost, result["fleet_loss_cost_change_eur"])
        self.assertAlmostEqual(cost - 1280, result["fleet_total_cost_change_eur"])
        self.assertEqual(result.pop("storage_flow_sha256"), sha(encode(result)))

    def test_each_meter_solver_and_optimizer_on_its_own(self):
        for names in product(intervals.METERS, intervals.SOLVERS, harbor.OPTIMIZERS):
            with self.subTest(names=names):
                flow = trial(study.template(names, alternate=True))
                result = flow.analyze([observations(case) for case in flow.cases])
                self.assertEqual(result["fleet_storage_cost_eur"], -1910)
                self.assertEqual(result["per_feeder_hours"][0]["load_kw"], 3100)
                self.assertFalse(result["citylearn_replay"])
                self.assertNotIn("current_limit_a", result)
                self.assertNotIn("TROLIE", storage_flow.markdown(result))

    def test_no_rounding_clipping_or_incomplete_baseline(self):
        for n in (0, 1, 3, 1.0, True, -10):
            with self.assertRaises(ValueError):
                trial(feeders=n)
        names = ["cds-customer-data", "arras", "rtc-tools"]
        for name in names:
            with self.assertRaises(ValueError):
                trial(study.template([key for key in names if key != name]))
        for reading in (1, 900):
            doc = study.template(names)
            doc["parameters"]["readings_kwh"][2] = reading
            with self.assertRaisesRegex(ValueError, "storage-outside-meter-range"):
                trial(doc)
        with self.assertRaisesRegex(ValueError, "invalid-storage-hour"):
            trial().case(7)

    def test_every_hour_requires_its_own_input_and_complete_receipts(self):
        flow = trial()
        rows = [observations(case) for case in flow.cases]
        for broken in (rows[:-1], rows[::-1], [rows[0]]*6, [rows[0][1:], *rows[1:]]):
            with self.assertRaises(ValueError):
                flow.analyze(broken)
        rows[2][1]["result"].clear()
        with self.assertRaises(ValueError):
            flow.analyze(rows)

    def test_cli_repeat_equal_inputs_and_markdown(self):
        doc = study.template(picker.PRESETS["Storage on AC feeders"], alternate=True)
        parser = arguments()
        with tempfile.TemporaryDirectory() as tmp:
            main = Path(tmp) / "baseline.json"
            main.write_bytes(encode(doc))
            cmd = ["storage-flow", "--study", str(main), "--feeders", "10"]
            files = []
            for i in range(1, 7):
                case = run(parser.parse_args([*cmd, "--hour", str(i)]), BytesIO(lines(doc)))
                path = Path(tmp) / str(i)
                path.write_bytes(lines(case))
                files.append(str(path))
            self.assertEqual(Path(files[0]).read_bytes(), Path(files[3]).read_bytes())
            args = parser.parse_args([*cmd, "--hours", *files, "--format", "markdown"])
            text = run(args, BytesIO(lines(doc)))
            self.assertIn("hours 1, 3, 4, 6", text)
            self.assertIn("-1,937.850798 EUR", text)
