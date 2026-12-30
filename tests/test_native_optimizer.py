"""Offline tests for the checks applied to the synthetic FlexMeasures benchmark."""
from contextlib import redirect_stdout
from datetime import timedelta, timezone
import io
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from exchange import native_optimizer as lab
from postgres.qualification import Withheld

ROOT = Path(__file__).resolve().parents[1]
POWER = [-2000, 8000, 4000, -8000, -4000, 2000]
STOCK = [6000, 4000, 12000, 16000, 8000, 4000, 6000]


def sample():
    def series(name, unit, numbers):
        sensor = SimpleNamespace(unit=unit, timezone="UTC",
                                 event_resolution=lab.HOUR if unit == "kW" else timedelta(0))
        index = [lab.START + i * lab.HOUR for i in range(len(numbers))]
        data = SimpleNamespace(index=index, tolist=numbers.copy)
        return dict(name=name, unit=unit, sensor=sensor, data=data)

    return [series("storage_schedule", "kW", POWER),
            series("state_of_charge", "kWh", STOCK),
            dict(name="commitment_costs", unit="EUR", data={"electricity net energy": -1280}),
            dict(name="scheduling_result", data=SimpleNamespace(unresolved=[]))]


def check(rows):
    return lab.inspect_result(rows, rows[0]["sensor"], rows[1]["sensor"])


class OptimizerContract(unittest.TestCase):
    def test_independent_minimum_on_integer_mwh_grid(self):
        # Dynamic programming on a coarse grid cross-checks the separate
        # continuous cost bound. Each transition lasts exactly one hour.
        states = {6: (0, [])}
        for price in (100, 10, 20, 120, 90, 40):
            next_states = {}
            for start, (cost, path) in states.items():
                for end in range(max(4, start - 8), min(16, start + 8) + 1):
                    candidate = cost + price * (end - start), path + [(end - start) * 1000]
                    if end not in next_states or candidate < next_states[end]:
                        next_states[end] = candidate
            states = next_states
        cost, power = states[6]
        self.assertEqual((cost, power), (-1280, POWER))
        self.assertEqual(check(sample()), dict(energy_kwh=STOCK, power_kw=power,
                                              net_cost_eur=cost, lower_bound_eur=cost))

    def test_higher_reserve_changes_the_solution(self):
        tight = lab.verify([0, 8000, 2000, -8000, -2000, 0],
                           [6000, 6000, 14000, 16000, 8000, 6000, 6000], -1020, 6000)
        self.assertEqual(tight["lower_bound_eur"], tight["net_cost_eur"])
        with self.assertRaisesRegex(Withheld, "storage-bounds"):
            lab.verify(POWER, STOCK, -1280, 6000)
        with self.assertRaisesRegex(Withheld, "suboptimal"):
            lab.verify(tight["power_kw"], tight["energy_kwh"], -1020, 4000)

    def test_price_and_energy_checks_are_independent(self):
        for load, energy, cost, reason in [
                (POWER[:-1], STOCK, -1280, "wrong-length"),
                (POWER, STOCK[:-1], -1280, "wrong-length"),
                (POWER, [5000] + STOCK[1:], -1280, "wrong-boundaries"),
                (POWER, STOCK[:-1] + [5000], -1280, "wrong-boundaries"),
                (POWER, [6000, 3999] + STOCK[2:], -1280, "storage-bounds"),
                (POWER, STOCK[:3] + [16001] + STOCK[4:], -1280, "storage-bounds"),
                ([-9000] + POWER[1:], STOCK, -1280, "power-bounds"),
                (POWER, STOCK[:2] + [11999] + STOCK[3:], -1280, "energy-balance"),
                (POWER, STOCK, 1280, "wrong-cost"),
                ([0] * 6, [6000] * 7, 0, "suboptimal")]:
            with self.subTest(reason=reason), self.assertRaisesRegex(Withheld, reason):
                lab.verify(load, energy, cost)

    def test_invalid_numbers(self):
        for value in (True, False, "0", float("nan"), float("inf"), -1280.001):
            with self.subTest(value=value), self.assertRaisesRegex(Withheld, "unexpected-number"):
                lab.verify(POWER, STOCK, value)

    def test_changed_battery_is_not_the_qualified_case(self):
        changed = lab.study.template("constrained")
        changed["battery"]["reserve_kwh"] -= 1000
        with patch.object(lab.study, "snapshot", return_value=changed):
            with self.assertRaisesRegex(Withheld, "changed-study"):
                lab.fixture()

    def test_incomplete_or_misidentified_schedule(self):
        for i in (0, 1):
            rows = sample()
            rows[i]["data"].index.pop()
            with self.assertRaisesRegex(Withheld, "wrong-time"):
                check(rows)
            rows = sample()
            times = rows[i]["data"].index
            times[0] = times[0].astimezone(timezone(timedelta(hours=1)))
            with self.assertRaisesRegex(Withheld, "wrong-time"):
                check(rows)
            rows = sample()
            rows[i]["sensor"].event_resolution = timedelta(minutes=15)
            with self.assertRaisesRegex(Withheld, "wrong-sensor"):
                check(rows)
            rows = sample()
            rows[i]["unit"] = "MW"
            with self.assertRaisesRegex(Withheld, "wrong-sensor"):
                check(rows)
        rows = sample()
        with self.assertRaisesRegex(Withheld, "wrong-sensor"):
            lab.inspect_result(rows, rows[1]["sensor"], rows[0]["sensor"])

    def test_unresolved_duplicate_and_extra_cost_refused(self):
        rows = sample()
        for unresolved in (None, False, [{"asset": 1}]):
            rows[-1]["data"].unresolved = unresolved
            with self.assertRaisesRegex(Withheld, "unresolved"):
                check(rows)
        rows = sample()
        with self.assertRaisesRegex(Withheld, "duplicate"):
            check(rows + rows[:1])
        rows[2]["data"]["penalty"] = 20
        with self.assertRaisesRegex(Withheld, "unexpected-cost"):
            check(rows)
        rows[2]["unit"] = "USD"
        with self.assertRaisesRegex(Withheld, "unexpected-cost"):
            check(rows)

    def test_wrong_version_prevents_database_initialization(self):
        with patch.object(lab.postgres, "disposable") as start:
            for package in lab.VERSIONS:
                versions = {**lab.VERSIONS, package: "other"}
                with self.subTest(package=package), patch.object(
                        lab, "version", side_effect=versions.__getitem__):
                    with self.assertRaisesRegex(Withheld, "unsupported-stack"):
                        lab.qualify()
            start.assert_not_called()

    def test_no_partial_result_on_failure(self):
        with patch.object(sys, "argv", ["lab", "--run-disposable-lab"]), redirect_stdout(
                io.StringIO()) as out, patch.object(lab, "qualify", side_effect=RuntimeError("detail")):
            self.assertEqual(lab.main(), 2)
        self.assertEqual(json.loads(out.getvalue()), {"status": "withheld",
                                                      "native_optimization_verified": False,
                                                      "reason": "RuntimeError"})

    def test_lab_requires_opt_in_and_dependencies(self):
        for args in ([], ["--run"], ["--run-disposable-lab"]):
            proc = subprocess.run([sys.executable, "-B", "-S", "-m", lab.__name__, *args],
                                  cwd=ROOT, env={"PYTHONPATH": ""}, capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 2)
            if args == ["--run-disposable-lab"]:
                self.assertIs(json.loads(proc.stdout)["native_optimization_verified"], False)
            else:
                self.assertEqual(proc.stdout, b"")
                self.assertIn(b"usage:", proc.stderr)
