"""Connection between independently verified storage receipts and MOG's lossless transfer study."""
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest

from capacity import study as transfer
from lfe import harbor, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import fixed, observations

PROJECTS = ["rtc-tools", "flexmeasures", "citylearn"]


class HarborTests(unittest.TestCase):
    def test_cost_optimum_does_not_imply_delivery(self):
        doc = study.template(PROJECTS)
        rows = observations(doc)
        result = harbor.compare(doc, rows[::-1])
        self.assertEqual(result, harbor.compare(doc, rows))
        self.assertEqual(result["report_sha256"], sha(encode({k: v for k, v in result.items()
                                                            if k != "report_sha256"})))
        self.assertIs(result["operational_authority"], False)
        self.assertEqual(result["optimizers"], ["flexmeasures", "rtc-tools"])
        self.assertTrue(result["citylearn_replay"])
        self.assertEqual(result["schedule"]["net_cost_eur"], -1280)
        expected = {"constrained": [2000, 12000, 8000, 0, 0, 6000], "headroom": [0, 3000, 0, 0, 0, 0],
                    "low-supply": [12000, 22000, 18000, 6000, 10000, 16000]}
        cases = {r["scenario"]: r for r in result["scenarios"]}
        self.assertEqual(cases.keys(), expected.keys())
        for scenario, gaps in expected.items():
            case = cases[scenario]
            rows = case["intervals"]
            self.assertEqual([r["shortfall_lower_kw"] for r in rows], gaps)
            self.assertEqual(case["hours_with_gap"], sum(g > 0 for g in gaps))
            self.assertEqual(case["maximum_gap_kw"], max(gaps))
            self.assertFalse(case["full_schedule_with_loads_possible_in_model"])
            self.assertEqual(rows[0]["start_utc"], "2030-01-15T17:00:00Z")
            self.assertEqual(rows[-1]["start_utc"], "2030-01-15T22:00:00Z")
            for interval in rows:
                self.assertEqual(interval["shortfall_lower_kw"],
                                 interval["supply_gap_kw"] + interval["transfer_gap_kw"])
                self.assertEqual(interval["grid_delivery_upper_kw"],
                                 sum(edge["capacity_kw"] for edge in interval["minimum_cut"]))
                self.assertNotIn("store-1", {edge["id"] for edge in interval["minimum_cut"]})
                self.assertEqual(interval["grid_requirement_kw"], 32000 + interval["battery_net_load_kw"])
                self.assertEqual(interval["closing_kwh"] - interval["opening_kwh"], interval["battery_net_load_kw"])
        self.assertEqual(cases["headroom"]["baseline_hour"]["shortfall_lower_kw"], 0)
        self.assertEqual(cases["headroom"]["intervals"][1]["grid_requirement_kw"], 40000)
        self.assertEqual(cases["headroom"]["intervals"][1]["grid_delivery_upper_kw"], 37000)

    def test_transfer_file_and_one_optimizer_at_a_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "transfer.json"
            path = Path(tmp) / "study.json"
            request = dict(transfer.defaults("headroom"), district_kw=22000, reserve_kwh=5000)
            report = transfer.calculate(request)
            source.write_bytes(encode(report))
            for provider in harbor.OPTIMIZERS:
                doc = study.template([provider], alternate=True)
                path.write_bytes(encode(doc))
                args = arguments().parse_args(["harbor", "--study", str(path), "--transfer", str(source)])
                result = run(args, io.BytesIO(encode(observations(doc)[0]) + b"\n"))
                self.assertEqual(result["optimizers"], [provider])
                self.assertFalse(result["citylearn_replay"])
                self.assertEqual(result["schedule"]["net_cost_eur"], -1910)
                case, = result["scenarios"]
                self.assertEqual(case["transfer_snapshot_sha256"], report["snapshot_sha256"])
                self.assertTrue(case["full_schedule_with_loads_possible_in_model"])
                self.assertEqual(case["hours_with_gap"], 0)
            for change in (dict(district_kw=0), dict(reserve_kwh=4000)):
                source.write_bytes(encode(transfer.calculate(dict(request, **change))))
                with self.assertRaises(ValueError):
                    harbor.compare(doc, observations(doc), source=source)
            for content in (b"{}", encode(dict(report, result={})), encode(dict(report, extra=1)),
                            encode(dict(report, snapshot={})), b" " * 65536 + encode(report)):
                source.write_bytes(content)
                with self.assertRaises(ValueError):
                    harbor.compare(doc, observations(doc), source=source)

    def test_refuses_unverified_or_unrelated_results(self):
        doc = study.template(PROJECTS)
        rows = observations(doc)
        changed = deepcopy(rows)
        changed[1]["result"]["net_cost_eur"] += 1
        for records in (fixed(PROJECTS), [], rows[:1], changed, observations(study.template(PROJECTS, alternate=True))):
            with self.assertRaises(ValueError):
                harbor.compare(doc, records)
        for key in ("citylearn", "sogno"):
            other = study.template([key])
            with self.assertRaisesRegex(ValueError, "storage-optimizer-required"):
                harbor.compare(other, observations(other))


if __name__ == "__main__":
    unittest.main()
