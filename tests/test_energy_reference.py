"""Exhaustive three-period price checks, including an optional isolated HiGHS run."""
from fractions import Fraction
from itertools import product
import unittest

from energy import examples, optimization, study
from review.core import digest


def fixtures():
    """Small whole-watt fixtures with a single battery and a known full-service alternative."""
    for step, charge, eta, price, enrolled in (
            (60, True, 1000, [-30, 20, 400], True),
            (60, True, 750, [-110, -40, 120], False),
            (30, False, 1000, [5, -200, 30], True),
            (15, True, 800, [-50, 5, 200], True),
            (5, False, 1000, [15, -300, 50], False)):
        r = examples.example(interval=step)
        r["assumptions"] = ["Three synthetic intervals. Solar and storage use whole-W decisions."]
        r["periods"] = r["periods"][:3]
        for i, p in enumerate(r["periods"]):
            p.update(import_per_mwh=price[i], export_per_mwh=[-10, 22, 60][i],
                     target_w=int(i == 1))
        load = examples.load("load", "Demand", [1, 1, 1], 1)
        solar = examples.solar("pv", "PV", 3)
        solar.update(availability=[1000] * 3, profile_w=[0, 3, 0], enrolled=enrolled)
        battery = examples.battery()
        battery.update(capacity_wh=4, min_wh=0, max_wh=4, reserve_wh=0, terminal_wh=1,
                       initial_wh=1, charge_w=2, discharge_w=2, eta_in=eta, eta_out=eta,
                       availability=[1000] * 3, wear_per_mwh=3, enrolled=enrolled)
        r["assets"] = [load, solar, battery]
        r["policy"].update(peak_milli_per_kw=1, grid_charge=charge, objective="arbitrage",
                           shortfall_per_mwh=31)
        r["sites"][0].update(import_w=3, export_w=2, request_import_w=3, request_export_w=2)
        yield r


def solutions(r):
    """Enumerate without using the scheduler's balance, SoC, rounding or objective helpers."""
    dt = Fraction(r["time"]["interval_minutes"], 60)
    asset = r["assets"][-1]
    rate = Fraction(asset["eta_in"], 1000)
    for changes, sale in product(product(range(-2, 3), repeat=3), range(3)):
        soc = Fraction(1)
        peak = 0
        cost = Fraction(0)
        dispatch = []
        for i, change in enumerate(changes):
            p = r["periods"][i]
            charge, discharge = max(0, change), max(0, -change)
            soc += dt * (rate * charge - discharge / rate)
            if not 0 <= soc <= 4:
                break
            # The array covers local load in the middle period and leaves 2 W.
            net, surplus, pv_sale = (0, 2, sale) if i == 1 else (1, 0, 0)
            from_grid = max(0, charge - surplus)
            if pv_sale + min(surplus, charge) > surplus or (from_grid and not r["policy"]["grid_charge"]):
                break
            purchases = max(0, net - discharge) + from_grid
            battery_sale = max(0, discharge - net)
            exports = pv_sale + battery_sale
            if exports > 2 or (battery_sale and not asset["enrolled"]):
                break
            # Both resources share enrollment. When enrolled, the base protects
            # 1 W of middle-period delivery. Otherwise the full target is missed.
            credit = min(exports, p["target_w"]) if asset["enrolled"] else 0
            if asset["enrolled"] and credit != p["target_w"]:
                break
            penalty = 31 * (p["target_w"] - credit)
            cost += dt * (purchases * p["import_per_mwh"] - exports * p["export_per_mwh"]
                          + penalty + 3 * abs(change))
            peak = max(peak, purchases)
            dispatch.append(dict(charge_w=[charge], discharge_w=[discharge], solar_sale_w=pv_sale))
        else:
            if soc >= 1:
                yield cost + peak, dispatch


def check(r, candidate):
    original = study.plan(r)
    if candidate["original_sha256"] != digest(original):
        raise ValueError("different-input")
    optimization.replay(candidate, digest(candidate))
    possibilities = list(solutions(r))
    cost = min(c for c, _ in possibilities)
    if (cost, candidate["decisions"]) not in possibilities:
        raise ValueError("not-minimum")
    return cost, len(possibilities)


def check_native():
    """Run explicitly in the isolated HiGHS test environment. No skip in the base test suite."""
    for r in fixtures():
        result = optimization.solve(study.plan(r))
        minimum, count = check(r, result)
        yield dict(minutes=r["time"]["interval_minutes"], schedules=count, exact_micro=str(minimum),
                   report_sha256=digest(result))


class TinyReference(unittest.TestCase):
    def test_exact_schedule_and_independent_cost(self):
        for r in fixtures():
            original = study.plan(r)
            feasible = list(solutions(r))
            least, choices = min(feasible, key=lambda pair: pair[0])
            candidate = optimization.assessment(original, choices)
            self.assertEqual(check(r, candidate), (least, len(feasible)))
            self.assertEqual(candidate["summary"]["cost_micro"]["net"],
                             int(least + (Fraction(1, 2) if least >= 0 else Fraction(-1, 2))))
            worst, choices = max(feasible, key=lambda pair: pair[0])
            self.assertLess(least, worst)
            with self.assertRaisesRegex(ValueError, "not-minimum"):
                check(r, optimization.assessment(original, choices))

    def test_feasible_lattice_includes_the_incumbent(self):
        for r in fixtures():
            baseline = study.plan(r)["selected"]
            decisions = [dict(charge_w=[s["power_w"]["charge"]], discharge_w=[s["power_w"]["discharge"]],
                              solar_sale_w=s["solar"][0]["export_w"]) for s in baseline["intervals"]]
            self.assertIn(decisions, [d for _, d in solutions(r)])

    def test_aggregate_bound_matches_separate_fractional_balances(self):
        for minutes in (5, 15, 30, 60):
            for objective in ("cost", "arbitrage"):
                stores = [
                    dict(eta_in=x, eta_out=y, initial_wh=start, terminal_wh=end)
                    for x, y, start, end in ((887, 943, 2, 5), (950, 950, 4, 1), (887, 943, 2, 3))]
                rows = list(optimization.terminal_rows(stores, dict(objective=objective), minutes))
                self.assertEqual([row[0] for row in rows], [[0, 2], [1]])
                for group, c_unit, d_unit, limit in rows:
                    a = stores[group[0]]
                    delta = sum(b["initial_wh"] - (max(b["initial_wh"], b["terminal_wh"])
                                if objective == "arbitrage" else b["terminal_wh"])
                                for b in (stores[i] for i in group))
                    for charge, discharge in product(range(0, 65, 3), repeat=2):
                        exchange = Fraction(minutes, 60) * (charge * Fraction(a["eta_in"], 1000)
                                                           - discharge * Fraction(1000, a["eta_out"]))
                        self.assertEqual(delta + exchange >= 0, discharge*d_unit - charge*c_unit <= limit)
