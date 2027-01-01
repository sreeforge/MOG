"""Hand calculations and invariants for the local planner. No native dependencies."""
from copy import deepcopy
import csv
import io
import unittest

from energy import dispatch, examples, model, optimization, physics, report, study
from lfe.catalog import decode, encode
from review import core


def simple(load, minutes=60, solar=None):
    n = len(load)
    r = examples.example(interval=minutes)
    r["periods"] = r["periods"][:n]
    for p in r["periods"]:
        p.update(import_per_mwh=100, export_per_mwh=40)
    r["assets"] = [examples.load("demand", "Demand", load, 1)]
    r["assets"][0]["rated_w"] = max(max(load), 1000)
    if solar is not None:
        pv = examples.solar("pv", "PV", max(1, max(solar)))
        pv.update(profile_w=solar, availability=[1000] * n)
        r["assets"].append(pv)
    r["policy"].update(peak_milli_per_kw=0, objective="cost")
    return r


def add_store(r, **options):
    a = examples.battery()
    a.update(capacity_wh=2000, charge_w=1000, discharge_w=1000, initial_wh=1000,
             min_wh=0, max_wh=2000, reserve_wh=0, terminal_wh=0, eta_in=1000, eta_out=1000,
             availability=[1000] * len(r["periods"]), wear_per_mwh=0)
    a.update(options)
    r["assets"].append(a)
    return a


def add_gas(r, **options):
    gas = examples.turbine()
    gas.update(availability=[1000] * len(r["periods"]), maintenance=[False] * len(r["periods"]),
               rated_w=5000, start_steps=0, start_milli=20, start_fuel_wh=100,
               heat_wh_per_kwh=3000, fuel_per_mwh=10, variable_per_mwh=5,
               emissions_g_per_kwh_fuel=200, ramp_w_per_min=1000)
    gas.update(options)
    r["assets"].append(gas)
    r["sources"] = examples.claims(True)
    return gas


def selected(r):
    return study.plan(r)["selected"]


class Balance(unittest.TestCase):
    def test_grid_energy_price_and_peak_are_dimensionally_distinct(self):
        for minutes in (5, 15, 30, 60):
            r = simple([6000, 3000], minutes)
            r["policy"]["peak_milli_per_kw"] = 20
            summary = selected(r)["summary"]
            self.assertEqual(summary["energy_w_min"]["import"], 9000 * minutes)
            self.assertEqual(summary["peak_import_w"], 6000)
            self.assertEqual(summary["cost_micro"]["imports"], 15000 * minutes)
            self.assertEqual(summary["cost_micro"]["peak"], 120000)
            self.assertEqual(summary["cost_micro"]["net"], 15000 * minutes + 120000)

    def test_solar_curtailment_and_negative_prices(self):
        r = simple([1000, 2000], solar=[4000, 0])
        r["sites"][0]["export_w"] = 1500
        r["periods"][1]["import_per_mwh"] = -30
        a = selected(r)["summary"]
        self.assertEqual(a["energy_w_min"]["curtailed"], 1500 * 60)
        self.assertEqual(a["cost_micro"]["net"], -120000)
        r["periods"][0]["export_per_mwh"] = -15
        b = selected(r)["summary"]
        self.assertEqual(b["energy_w_min"]["export"], 0)
        self.assertEqual(b["energy_w_min"]["curtailed"], 3000 * 60)
        r["periods"][0]["export_per_mwh"] = 150
        r["policy"]["allow_export"] = False
        self.assertEqual(selected(r)["summary"]["energy_w_min"]["export"], 0)

    def test_conversion_losses_and_exact_limits(self):
        r = simple([0, 1000], solar=[1000, 0])
        add_store(r, initial_wh=0, eta_in=800, eta_out=750)
        r["policy"].update(mode="islanded")
        x, y = selected(r)["intervals"]
        self.assertEqual(x["storage"][0]["soc_wh"], 800)
        self.assertEqual(y["power_w"]["discharge"], 600)
        self.assertEqual(y["power_w"]["unserved"], 400)
        self.assertEqual(y["storage"][0]["after_ticks"], "0")
        self.assertIn("battery-discharge-limit", y["flags"])

    def test_reserve_availability_and_emergency_release(self):
        r = simple([1000, 1000, 1000])
        b = add_store(r, reserve_wh=700, availability=[1000, 0, 500])
        r["sites"][0]["import_w"] = 0
        r["periods"][2]["outage"] = True
        x, y, z = selected(r)["intervals"]
        self.assertEqual([s["power_w"]["discharge"] for s in (x, y, z)], [300, 0, 500])
        self.assertTrue(z["storage"][0]["below_reserve"])
        self.assertEqual(z["storage"][0]["soc_wh"], 200)
        r["policy"]["release_reserve"] = False
        self.assertEqual(selected(r)["intervals"][2]["power_w"]["discharge"], 0)
        b["terminal_wh"] = 2000
        self.assertIn("terminal-energy", selected(r)["summary"]["issues"])

    def test_peak_objective_and_arbitrage_terminal_inventory(self):
        r = simple([2000, 3000])
        a = add_store(r)
        r["policy"]["objective"] = "peak"
        self.assertLess(selected(r)["summary"]["peak_import_w"], 3000)
        r = simple([0, 1000])
        a = add_store(r, initial_wh=0, eta_in=1000)
        r["periods"][0]["import_per_mwh"] = -100
        r["periods"][1]["import_per_mwh"] = 300
        r["policy"].update(objective="arbitrage", grid_charge=True)
        best = selected(r)
        self.assertEqual(best["summary"]["cost_micro"]["net"], -100000)
        self.assertEqual(best["intervals"][-1]["storage"][0]["soc_wh"], 0)
        r["policy"]["grid_charge"] = False
        self.assertEqual(selected(r)["summary"]["cost_micro"]["net"], 300000)
        a["initial_wh"] = 1000
        best = selected(r)
        self.assertEqual(best["intervals"][-1]["storage"][0]["soc_wh"], 1000)

    def test_priority_cooling_outage_and_unavailable_load(self):
        r = simple([2000, 2000])
        r["assets"][0].update(cooling_permille=250, availability=[1000, 0])
        r["assets"].insert(0, examples.load("aaa", "Deferrable", [1100, 1100], 3))
        r["sites"][0]["import_w"] = 2800
        x, y = selected(r)["intervals"]
        self.assertEqual(x["loads"][0]["id"], "demand")
        self.assertEqual(x["loads"][0]["cooling_w"], 500)
        self.assertEqual(x["loads"][1]["served_w"], 300)
        self.assertEqual(y["power_w"]["unserved"], 2500)
        r["periods"][0]["outage"] = True
        self.assertEqual(selected(r)["intervals"][0]["power_w"]["unserved"], 3600)

    def test_vpp_opt_out_and_penalty(self):
        r = simple([200], solar=[1000])
        r["assets"][1]["enrolled"] = False
        r["periods"][0]["target_w"] = 1000
        r["sites"][0]["export_w"] = 850
        data = selected(r)
        self.assertEqual(data["intervals"][0]["power_w"]["export"], 800)
        self.assertEqual(data["summary"]["cost_micro"]["vpp_shortfall"], 500000)
        r["assets"][1]["enrolled"] = True
        data = selected(r)
        self.assertEqual(data["intervals"][0]["solar"][0]["credited_w"], 800)
        self.assertEqual(data["summary"]["cost_micro"]["vpp_shortfall"], 100000)
        self.assertEqual(data["summary"]["issues"], ["vpp-target"])

    def test_different_batteries_and_pv_share_one_meter(self):
        r = examples.example("fleet")
        for step in selected(r)["intervals"]:
            w = step["power_w"]
            per_asset = step["solar"] + step["storage"]
            self.assertEqual(sum(a["credited_w"] for a in per_asset), w["vpp_delivered"])
            self.assertEqual(sum(a["export_w"] for a in per_asset), w["export"])
            self.assertTrue(all(a["enrolled"] or not a["credited_w"] for a in per_asset))
            self.assertEqual(w["vpp_delivered"] + w["vpp_shortfall"], w["vpp_target"])

    def test_turbine_heat_cost_and_emissions(self):
        r = simple([1000, 1000], 30)
        add_gas(r)
        r["policy"]["mode"] = "islanded"
        s = selected(r)["summary"]
        self.assertEqual(s["starts"], 1)
        self.assertEqual(s["thermal_wh"], 3100)
        self.assertEqual(s["emissions_g"], 620)
        self.assertEqual(s["cost_micro"]["fuel"], 31000)
        self.assertEqual(s["cost_micro"]["starts"], 20000)
        self.assertEqual(s["cost_micro"]["variable"], 5000)
        self.assertEqual(s["cost_micro"]["net"], 56000)

    def test_turbine_start_ramp_quiet_outage_and_shutdown(self):
        r = simple([5000] * 8, 5)
        g = add_gas(r, start_steps=1, ramp_w_per_min=100)
        r["policy"]["mode"] = "islanded"
        r["periods"][4]["quiet"] = True
        g["maintenance"][7] = True
        rows = selected(r)["intervals"]
        self.assertEqual([s["power_w"]["turbine"] for s in rows],
                         [0, 500, 1000, 500, 0, 0, 500, 0])
        self.assertEqual([s["gas"]["state"] for s in rows[:2]], ["starting", "generating"])
        self.assertEqual(rows[4]["gas"]["reason"], "quiet")
        self.assertEqual(rows[7]["gas"]["reason"], "maintenance")
        self.assertEqual(sum(s["gas"]["start"] for s in rows), 2)
        g["availability"] = [0] * 8
        self.assertEqual(selected(r)["summary"]["thermal_wh"], 0)


class Evidence(unittest.TestCase):
    def test_input_gaps_hold_dispatch_and_are_not_zeros(self):
        r = simple([100, 200, 300, 100])
        r["assets"][0].update(seed_w=None, profile_w=[100, None, 300, 100])
        r["periods"][0]["export_per_mwh"] = None
        add_gas(r, heat_wh_per_kwh=None, start_steps=None)
        output = study.plan(r)
        self.assertEqual(output["status"], "missing-data")
        self.assertIsNone(output["selected"])
        self.assertEqual(len(output["missing"]), 4)
        forecast = output["forecasts"][0]
        self.assertEqual(forecast["predicted_w"], [None, 100, None, 300])
        self.assertEqual(forecast["mae_w"], 200)
        self.assertEqual(forecast["bias_w"], 200)
        self.assertEqual(forecast["unscored_indices"], [0, 1, 2])
        self.assertEqual(forecast["pairs"], 1)
        with self.assertRaises(ValueError):
            report.intervals(output)

    def test_forecast_no_future_leakage(self):
        r = simple([20, 90, 30], solar=[0, 50, 0])
        r["assets"][0]["seed_w"] = None
        forecasts = study.plan(r)["forecasts"]
        self.assertEqual(forecasts[0]["error_w"], [None, -70, 60])
        self.assertEqual(forecasts[0]["bias_w"], -5)
        self.assertEqual(forecasts[0]["mae_w"], 65)
        self.assertEqual(forecasts[1]["predicted_w"], [0, 0, 50])
        r["assets"][0]["profile_w"][-1] = 70
        self.assertEqual(forecasts[0]["predicted_w"], study.plan(r)["forecasts"][0]["predicted_w"])

    def test_sources_and_assessment_time(self):
        r = examples.example()
        at = examples.EXPIRES
        for event, reason in ((at, "stale"), (examples.RECORDED - 1, "future")):
            d = study.plan(r, event)
            self.assertEqual(d["status"], "needs-evidence")
            self.assertIn(["profiles", reason], d["holds"])
            self.assertIsNone(d["selected"])
        r["sources"][0]["state"] = "conflict"
        self.assertIn(["inventory", "conflict"], study.plan(r)["holds"])

    def test_all_profiles_replay_and_every_interval_balances(self):
        for key in examples.EXAMPLES:
            r = examples.example(key)
            saved = deepcopy(r)
            study_result = study.plan(r)
            self.assertEqual(r, saved)
            self.assertEqual(encode(study_result), encode(study.plan(r)))
            self.assertEqual(study_result, study.replay(study_result, core.digest(study_result)))
            output = study_result["selected"]
            self.assertFalse(study_result["vendor_compatibility_verified"])
            self.assertFalse(study_result["operational_authority"])
            self.assertEqual(output["summary"], study_result["comparisons"][0]["summary"])
            for row in output["intervals"]:
                w = row["power_w"]
                self.assertEqual(w["served"] + w["unserved"], w["requested"])
                self.assertEqual(w["served"] + w["charge"] + w["export"],
                                 w["import"] + w["solar"] + w["turbine"] + w["discharge"])
                self.assertFalse(w["import"] and w["export"])
                self.assertFalse(w["charge"] and w["discharge"])
                self.assertLessEqual(w["export"], row["export_cap_w"])
                self.assertLessEqual(w["import"], row["import_cap_w"])
                self.assertEqual(w["unserved"], sum(l["unserved_w"] for l in row["loads"]))
                for b in row["storage"]:
                    self.assertLessEqual(b["charge_w"], b["charge_limit_w"])
                    self.assertLessEqual(b["discharge_w"], b["discharge_limit_w"])
            rows = list(csv.DictReader(io.StringIO(report.intervals(study_result))))
            self.assertEqual(len(rows), len(r["periods"]))
            self.assertEqual(int(rows[-1]["unserved_w"]), w["unserved"])
            self.assertIn("Synthetic", report.table(study_result))
            study_result["selected"]["summary"]["cost_micro"]["net"] += 1
            with self.assertRaises(ValueError):
                study.replay(study_result, core.digest(study_result))

    def test_interconnection_and_one_at_a_time_stress(self):
        r = examples.example("compute")
        v = study.plan(r)
        self.assertEqual(v["sites"][0]["combined_cost"], 7000000)
        self.assertIsNone(v["sites"][1]["combined_cost"])
        self.assertEqual(v["sites"][0]["load"]["margin_w"], -8000000)
        self.assertEqual(v["sites"][1]["injection"]["derated_margin_w"], -2300000)
        self.assertTrue(all(s["engineering_review_required"] for s in v["sites"]))
        alt = {c["change"]: c for c in v["comparisons"] if c["site"] == "north"}
        self.assertEqual(alt["island"]["summary"]["energy_w_min"]["import"], 0)
        self.assertEqual(alt["turbine-out"]["summary"]["thermal_wh"], 0)
        self.assertGreater(alt["turbine-out"]["delta_unserved_w_min"], 0)
        self.assertGreater(alt["fuel"]["delta_cost_micro"], 0)
        self.assertEqual(alt["without-storage"]["summary"]["energy_w_min"]["discharge"], 0)
        self.assertEqual(v["inventory"][-1]["maintenance_intervals"], 1)
        self.assertIn(["asset/compute.cooling", "depends-on", "asset/compute"],
                      study.binding(v)["edges"])

    def test_dst_gaps_repeated_local_times_and_wrong_keys(self):
        r = simple([900, 1000, 1100, 1200])
        for day, hours in (("2027-03-14", ["00", "01", "03", "04"]),
                           ("2027-11-07", ["00", "01", "01", "02"])):
            r["time"].update(zone="America/New_York", day=day, first=1)
            times = model.timeline(r["time"], 4)
            for slot, t in zip(r["periods"], times):
                slot["utc_start"] = t["utc_start"]
            v = study.plan(r)
            self.assertEqual([t["local_start"][11:13] for t in v["calendar"]], hours)
            self.assertEqual(len({t["utc_start"] for t in times}), 4)
            self.assertEqual(v["selected"]["summary"]["energy_w_min"]["requested"], 4200 * 60)
            r["periods"][2]["utc_start"] = times[1]["utc_start"]
            with self.assertRaisesRegex(ValueError, "interval-misaligned"):
                study.plan(r)

    def test_schema_rejects_unknown_malformed_oversized_and_untyped_values(self):
        r = examples.example()
        for path, value in (("revision", "mog.energy/v2"), ("connect", True),
                            ("assets.3.initial_wh", False), ("assets.3.min_wh", -1),
                            ("assets.3.eta_out", 0), ("assets.3.eta_in", 1001),
                            ("assets.3.charge_w", 0.0), ("assets.2.profile_w.2", -1),
                            ("assets.0.id", "battery"), ("assets.0.id", "bus"),
                            ("assets.0.availability", []), ("sites.0.import_w", -1),
                            ("sites.0.queue_months", -1), ("periods.1.quiet", 1),
                            ("periods.1.import_per_mwh", -90000), ("sources.0.origin", "verified"),
                            ("time.first", 25), ("time.interval_minutes", 17),
                            ("policy.shed_per_mwh", -1), ("policy.currency", "USD/MWh"),
                            ("mode", "live"), ("assets.0.name", "a\r\nx")):
            with self.subTest(path=path):
                obj = deepcopy(r)
                here = obj
                parts = [int(k) if k.isdigit() else k for k in path.split(".")]
                for part in parts[:-1]:
                    here = here[part]
                here[parts[-1]] = value
                with self.assertRaises(ValueError):
                    study.plan(obj)
        with self.assertRaises(ValueError):
            decode(b'{"a":NaN}')
        with self.assertRaises(ValueError):
            decode(b'{"a":1,"a":2}')

    def test_exact_storage_ticks_do_not_accumulate_rounding(self):
        r = simple([100, 200], 5)
        asset = add_store(r, eta_in=923, eta_out=857)
        b = physics.Battery(asset, 5)
        initial = b.energy
        for _ in range(100):
            b.move(0, False, 17, 0)
            b.move(1, False, 0, 13)
        self.assertEqual(b.energy - initial, 100 * 5 * (17 * 923 * 857 - 13 * 1000000))
        with self.assertRaises(ValueError):
            b.move(0, False, 1, 1)


class EconomicReplay(unittest.TestCase):
    def setUp(self):
        self.r = simple([0, 1000])
        self.r["policy"].update(objective="arbitrage", grid_charge=True)
        self.r["periods"][0]["import_per_mwh"] = 20
        self.r["periods"][1]["import_per_mwh"] = 300
        add_store(self.r, initial_wh=0, eta_in=800, eta_out=750)
        self.base = study.plan(self.r)
        self.solution = [dict(charge_w=[1000], discharge_w=[0], solar_sale_w=0),
                         dict(charge_w=[0], discharge_w=[600], solar_sale_w=0)]

    def test_restore_independent_of_solver(self):
        value = optimization.assessment(self.base, self.solution)
        self.assertEqual(value["summary"]["cost_micro"]["net"], 140000)
        self.assertEqual(optimization._economic_ticks(value), 140000 * dispatch.TICKS)
        self.assertEqual(value, optimization.replay(value, core.digest(value)))
        self.assertFalse(value["execution_attested"])
        value["intervals"][1]["storage"][0]["soc_wh"] = 1000
        with self.assertRaises(ValueError):
            optimization.replay(value, core.digest(value))

    def test_infeasible_flows_and_unsupported_inputs_are_withheld(self):
        for i, key, value in ((0, "charge_w", [1001]), (0, "discharge_w", [1]),
                              (1, "discharge_w", [601]), (1, "discharge_w", [False]),
                              (1, "solar_sale_w", 50), (0, "charge_w", [])):
            altered = deepcopy(self.solution)
            altered[i][key] = value
            with self.assertRaises(ValueError):
                optimization.assessment(self.base, altered)
        self.r["policy"]["grid_charge"] = False
        with self.assertRaises(ValueError):
            optimization.assessment(study.plan(self.r), self.solution)
        with self.assertRaises(ValueError):
            optimization.setup(study.plan(simple([500])))

    def test_no_credit_for_opted_out_exports(self):
        r = simple([0])
        add_store(r, enrolled=False)
        with self.assertRaisesRegex(ValueError, "opted-out"):
            optimization.assessment(study.plan(r), [dict(charge_w=[0], discharge_w=[1], solar_sale_w=0)])


class EnergyReview(unittest.TestCase):
    def test_open_and_annotate_saved_planning_case_offline(self):
        from energy import records
        from review import readers
        r = study.plan(examples.example("compute"))
        pkg = records.capture(r, "planner", "local")
        head = pkg["case"]["head"]
        recovered = readers.recover(encode(pkg), head)
        case = core.annotate(recovered["case"], head, "person", r["as_of"], "note", "limitations")
        recovered["case"] = case
        reopened = readers.recover(encode(recovered), case["head"])
        self.assertEqual(reopened["artifact"], r)
        self.assertEqual(len(core.briefing(case, examples.EXPIRES)["current_holds"]), 5)
        reopened["case"]["base"]["sources"][1]["expires"] += 1
        with self.assertRaises(ValueError):
            readers.recover(encode(reopened), case["head"])


class SupplyLoss(unittest.TestCase):
    def test_no_fictitious_loss_from_baseline_shedding_or_exports(self):
        r = simple([1000, 2500], 15, [4000, 0])
        r["sites"][0]["import_w"] = 1500
        r["assets"].append(examples.load("aux", "Auxiliary", [1000, 1000], 3))
        v = study.plan(r)
        traces = {a["omitted"]: a for a in v["exposure"]["traces"]}
        pv = traces["pv"]["rows"][0]
        self.assertEqual(pv["lost_supply_w"], 4000)
        self.assertEqual(pv["forgone_export_or_charge_w"], 2000)
        self.assertEqual(pv["additional_unserved_w"], 2000)
        self.assertEqual([a["id"] for a in pv["affected"]], ["aux", "demand"])
        outage = traces["grid"]["rows"][1]
        self.assertEqual(outage["baseline_unserved_w"], 2000)
        self.assertEqual(outage["additional_unserved_w"], 1500)
        self.assertEqual(outage["total_unserved_w"], 3500)
        self.assertEqual(traces["grid"]["peak_interval_w_min"], 22500)

    def test_advance_warning_and_unexpected_loss_are_different_questions(self):
        r = simple([1000])
        add_store(r, reserve_wh=1000)
        v = study.plan(r)
        self.assertEqual(v["exposure"]["maximum_additional_w"], 1000)
        island, = [x for x in v["comparisons"] if x["change"] == "island"]
        self.assertEqual(island["summary"]["energy_w_min"]["unserved"], 0)
        self.assertEqual(v["exposure"]["worst_omission"], "grid")
