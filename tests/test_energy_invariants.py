"""Recompute an entire mixed portfolio in rational units, outside planner arithmetic."""
from fractions import Fraction
import unittest

from energy import examples, model, records, study
from lfe.catalog import encode
from review import readers


def mixed_request(count, minutes):
    request = examples.example("compute", interval=minutes)
    request["time"]["first"] = 1
    slots = model.timeline(request["time"], count)
    periods = request["periods"]
    request["periods"] = [dict(periods[i % 8], utc_start=t["utc_start"],
                          target_w=600_000 if i % 3 == 0 else 0,
                          export_per_mwh=-15 if i % 5 == 0 else 90)
                          for i, t in enumerate(slots)]
    request["sites"].append(examples.site("tight", "Other", 100, 0))
    assets = request["assets"]
    assets.extend([examples.solar("west", "West", 17_000_000),
                   dict(examples.solar("east", "East", 25_000_000), enrolled=False),
                   dict(examples.battery("local"), eta_in=811, eta_out=732, enrolled=False),
                   dict(examples.battery("bank", industrial=True), eta_in=877, eta_out=943),
                   examples.load("pumps", "Water", [37_121] * 8, 2, cooling=31)])
    for asset in assets:
        for k in ("availability", "profile_w", "maintenance"):
            if k in asset:
                asset[k] = [asset[k][i % 8] for i in range(count)]
        if asset["id"] in ("bank", "pumps", "west"):
            asset["availability"] = [[700, 1000, 0, 913][i % 4] for i in range(count)]
    request["feeder"]["meter_var"] = [(-1)**i * 330_111 for i in range(count)]
    return request


def nearest(value):
    return int(value + (Fraction(-1, 2) if value < 0 else Fraction(1, 2)))


class MixedPortfolio(unittest.TestCase):
    def reconstruct(self, result):
        request = result["request"]
        time = Fraction(request["time"]["interval_minutes"], 60)
        policy = request["policy"]
        assets = {a["id"]: a for a in request["assets"]}
        gas = assets["turbine"]
        stored = {k: Fraction(a["initial_wh"]) for k, a in assets.items() if "initial_wh" in a}
        peak = fuel = cash = 0
        for i, row in enumerate(result["selected"]["intervals"]):
            w = row["power_w"]
            period = request["periods"][i]
            self.assertEqual(sum(x["served_w"] for x in row["loads"]), w["served"])
            self.assertEqual(w["served"] + w["unserved"], w["requested"])
            self.assertEqual(w["turbine"] + w["solar"] + w["discharge"] + w["import"],
                             w["charge"] + w["export"] + w["served"])
            self.assertEqual(w["solar"] + w["curtailed"], sum(s["available_w"] for s in row["solar"]))
            export = eligible = wear = 0
            for d in row["solar"] + row["storage"]:
                export += d["export_w"]
                if assets[d["id"]]["enrolled"]:
                    eligible += d["export_w"]
                else:
                    self.assertEqual(d["credited_w"], 0)
            self.assertEqual(export, w["export"])
            self.assertEqual(min(eligible, period["target_w"]), w["vpp_delivered"])
            for b in row["storage"]:
                key = b["id"]
                a = assets[key]
                c, d = b["charge_w"], b["discharge_w"]
                wear += (c + d) * a["wear_per_mwh"]
                stored[key] += time * (c * Fraction(a["eta_in"], 1000) - d * Fraction(1000, a["eta_out"]))
                self.assertEqual(Fraction(int(b["after_ticks"]), b["ticks_per_wh"]), stored[key])
                self.assertEqual(b["soc_wh"], nearest(stored[key]))
                if d and not (row["island"] and policy["release_reserve"]):
                    self.assertGreaterEqual(stored[key], a["reserve_wh"])
                for k in ("charge_w", "discharge_w"):
                    self.assertLessEqual(b[k] * 1000, a[k] * a["availability"][i])
            start = int(row["gas"]["start"])
            if gas["maintenance"][i] or period["quiet"]:
                self.assertEqual(w["turbine"] + start, 0)
            heat = time * w["turbine"] * gas["heat_wh_per_kwh"] / 1000 + start * gas["start_fuel_wh"]
            fuel += heat
            # One Wh times whole currency/MWh is one micro currency unit.
            rate = (period["import_per_mwh"] * w["import"] - period["export_per_mwh"] * w["export"]
                    + gas["variable_per_mwh"] * w["turbine"] + policy["shed_per_mwh"] * w["unserved"]
                    + policy["shortfall_per_mwh"] * w["vpp_shortfall"] + wear)
            cash += time * rate + heat * gas["fuel_per_mwh"] + start * gas["start_milli"] * 1000
            peak = max(peak, w["import"])
        summary = result["selected"]["summary"]
        self.assertEqual(summary["thermal_wh"], nearest(fuel))
        self.assertEqual(summary["emissions_g"], nearest(fuel * gas["emissions_g_per_kwh_fuel"] / 1000))
        self.assertEqual(summary["cost_micro"]["net"], nearest(cash + peak * policy["peak_milli_per_kw"]))

    def test_subhourly_and_hourly_mixed_equipment(self):
        for minutes in (5, 15, 30, 60):
            with self.subTest(minutes=minutes):
                self.reconstruct(study.plan(mixed_request(8, minutes)))

    def test_maximum_dimensions_fit_the_portable_case(self):
        request = mixed_request(48, 30)
        self.assertEqual([len(request[k]) for k in ("assets", "periods", "sites")], [10, 48, 3])
        value = study.plan(request)
        self.reconstruct(value)
        package = records.capture(value, "example", "workspace")
        self.assertLess(len(encode(package)), readers.MAX_PACKAGE)
        self.assertEqual(len(value["comparisons"]), 10)
        self.assertEqual(readers.recover(encode(package), package["case"]["head"]), package)
