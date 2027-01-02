"""Dimensional checks on the facility supply model and small-area GIS."""
from copy import deepcopy
import random
import unittest

from hardware.twin import examples, model, spatial, supply
from lfe.catalog import decode, encode


class Power(unittest.TestCase):
    def setUp(self):
        self.doc = examples.example()
        self.plan = self.doc["power"]
        self.site = model.Facility(self.doc).site

    def run_case(self, case):
        return supply.run(self.site, self.plan, case)

    def test_known_ride_through_and_loss(self):
        # 20 kW load for 15 minutes. 1,200 Wh available at 95% makes 1,140 Wh AC.
        normal = self.run_case("normal")
        self.assertEqual({r["grid_w"] for r in normal["rows"]}, {20_000})
        self.assertEqual(normal["fuel_used_wh"], 0)
        self.assertFalse(normal["manual_recovery"])
        failed = self.run_case("start-failed")
        self.assertEqual(failed["unserved_wh"], 5_000-1_140)
        self.assertEqual(failed["rows"][-1]["ups_wh"], 400)
        self.assertEqual(failed["first_interruption"]["MOG"], 3)
        self.assertEqual(failed["rows"][3]["deficits_w"]["HOST"], 3600)
        loss = self.run_case("grid-loss")
        self.assertEqual(loss["unserved_wh"], 0)
        self.assertEqual([r["ups_w"] for r in loss["rows"][:4]], [20000, 20000, 8000, 0])
        self.assertEqual([r["generator_w"] for r in loss["rows"][:4]], [0, 0, 12000, 20000])
        # 4,200 Wh electrical, 35% efficiency and 300 Wh starting energy.
        self.assertEqual(loss["fuel_used_wh"], 12300)
        self.assertEqual(self.run_case("battery-loss")["unserved_wh"], 800)
        self.assertEqual(self.run_case("panel-loss")["unserved_wh"], 5000)

    def test_partial_fuel_and_start_failure(self):
        gen = self.plan["standby"]
        gen["fuel_wh"] = 299
        a = self.run_case("grid-loss")
        self.assertEqual(a["fuel_used_wh"], 0)
        self.assertTrue(all(r["generator"] == "fuel-limit" for r in a["rows"]))
        gen.update(fuel_wh=350, delay_min=0)
        b = self.run_case("grid-loss")
        self.assertEqual(b["fuel_used_wh"], 350)
        self.assertEqual(b["rows"][0]["generator_w"], 1050)
        self.assertEqual(b["rows"][1]["fuel_ticks"], "0")
        self.assertEqual(b["unserved_w_min"], 3860*60-1050)

    def test_conservation_and_exact_reserve_over_alternatives(self):
        dice = random.Random(731)
        for _ in range(24):
            ups, gen = self.plan["ups"], self.plan["standby"]
            ups.update(eta_out=dice.randint(400, 1000), discharge_w=dice.randint(1, 22000))
            gen.update(rated_w=dice.randint(1, 33000), delay_min=dice.randint(0, 10),
                       fuel_wh=dice.randint(500, 6000), eta_out=dice.randint(100, 1000))
            for case in supply.cases(self.plan, self.site):
                v = self.run_case(case)
                before = ups["initial_wh"] * v["ups_ticks_per_wh"]
                fuel = gen["fuel_wh"] * v["fuel_ticks_per_wh"]
                for r in v["rows"]:
                    self.assertEqual(r["grid_w"] + r["ups_w"] + r["generator_w"] + r["unserved_w"],
                                     v["demand_w"])
                    self.assertEqual(before - int(r["ups_ticks"]), r["ups_w"]*1000000)
                    before = int(r["ups_ticks"])
                    self.assertGreaterEqual(before, ups["reserve_wh"] * v["ups_ticks_per_wh"])
                    self.assertLessEqual(int(r["fuel_ticks"]), fuel)
                    fuel = int(r["fuel_ticks"])
                    self.assertGreaterEqual(fuel, 0)

    def test_no_ups_or_generator(self):
        self.plan.update(standby=None, ups=None)
        with self.assertRaisesRegex(ValueError, "unwired-panel"):
            self.run_case("normal")
        self.doc["site"]["links"].append({"from":"ATS", "to":"PDU", "relation":"feeds"})
        self.site = model.Facility(self.doc).site
        self.assertEqual(self.run_case("grid-loss")["unserved_wh"], 5000)
        self.assertIsNone(self.run_case("grid-loss")["fuel_used_wh"])
        with self.assertRaisesRegex(ValueError, "power-case"):
            self.run_case("battery-loss")

    def test_dependency_and_input_bounds(self):
        for case in ("start-failed", "panel-loss", "cooling-loss"):
            d = model.Facility(dict(self.doc, case=case))
            self.assertTrue(d.power["manual_recovery"])
            self.assertIn("platform-interrupted", d.view()["report"]["proposals"][0]["holds"])
        self.assertEqual(self.run_case("cooling-loss")["first_interruption"]["HOST"], 0)
        for patch in (dict(minutes=121), dict(grid_w=True), dict(grid="TX-01"),
                      dict(transfer="BUS"), dict(standby={}), dict(ups=None)):
            with self.assertRaises(ValueError):
                supply.run(self.site, dict(self.plan, **patch), "normal")
        self.plan["loads"].append(self.plan["loads"][0])
        with self.assertRaisesRegex(ValueError, "duplicate-load"):
            self.run_case("normal")


class Geography(unittest.TestCase):
    def test_known_origin_and_height(self):
        origin = [0, 0, 0]
        self.assertEqual(spatial.local(origin, [0, 0, 8]), [0, 0, 8000])
        # WGS 84 equator, 0.001 degrees longitude along a radius of 6378137 m.
        self.assertEqual(spatial.local(origin, [0.001, 0, 0]), [111319, 0, -1])
        self.assertEqual(spatial.local(origin, [0, .001, 0]), [0, 110574, -1])
        self.assertEqual(spatial.geographic(origin, [0, 0, 1000]), [0, 0, 1])
        for centre in ([90, 45, 280], [-129, -83, -7], [0, 0, 3500]):
            for point in ([0, 0, 0], [1000000, -2000000, 12345], [-42000, 500, -100]):
                self.assertEqual(spatial.local(centre, spatial.geographic(centre, point)), point)

    def test_explicit_placement_and_geojson_roundtrip(self):
        f = model.Facility(examples.example())
        survey = dict(f.doc["survey"])
        self.assertIsNone(spatial.features(f.site, survey))
        self.assertIn("OIL-01", f.view()["report"]["spatial"]["unplaced"])
        survey["origin"] = [0, 0, 50]
        v = spatial.features(f.site, survey)
        self.assertEqual(v["type"], "FeatureCollection")
        self.assertIn("LineString", {g["geometry"]["type"] for g in v["features"]})
        new = f.reframe(decode(encode(v)))
        self.assertEqual(new.doc["survey"], survey)
        self.assertEqual(f.site.hash, new.site.hash)
        self.assertNotEqual(f.head, new.head)
        self.assertFalse(new.view()["report"]["spatial"]["navigation"])
        old = deepcopy(v)
        old["features"][-1]["properties"]["relation"] = "controls"
        with self.assertRaisesRegex(ValueError, "derived-links"):
            f.reframe(old)
        with self.assertRaisesRegex(ValueError, "map-scope"):
            f.reframe(dict(v, site_sha256="c"*64))
        with self.assertRaisesRegex(ValueError, "map-point"):
            f.reframe(dict(v, features=v["features"]*2))
        f.append(f.head, "A", dict(kind="control", asset="TX-01"))
        with self.assertRaisesRegex(ValueError, "save-before-reframing"):
            f.reframe(v)

    def test_reject_unrepresentable_coordinates_and_unknown_assets(self):
        for p in ([True, 1, 1], [0, 86, 0], [0, 0], [None, 0, 0], [1, 2, 12001],
                  [.1, .1, 0], [0, 0, 301]):
            with self.assertRaises(ValueError):
                spatial.local([0, 0, 0], p)
        with self.assertRaisesRegex(ValueError, "antimeridian"):
            spatial.geographic([179.9999, 0, 0], [100000, 0, 0])
        d = examples.example()
        d["survey"]["positions"]["invented"] = [0, 0, 0]
        with self.assertRaisesRegex(ValueError, "unmapped-asset"):
            model.Facility(d)

class CoverageTests(unittest.TestCase):
    def test_scenery_requires_the_bound_illustration(self):
        for key in examples.SITES:
            doc = examples.example(key)
            self.assertEqual(model.Facility(doc).view()["report"]["illustration"], key)
            doc["survey"]["positions"]["TX-01"][0] += 1
            self.assertIsNone(model.Facility(doc).view()["report"]["illustration"])
        doc = examples.example()
        doc["site"]["links"] = [e for e in doc["site"]["links"] if e["from"] != "TWR-1"]
        self.assertIsNone(model.Facility(doc).view()["report"]["illustration"])

    def test_power_expiry_and_unbound_host(self):
        doc = examples.example()
        doc["power"]["minutes"] = 2
        short = model.Facility(doc).view()["report"]
        self.assertEqual(short["host"]["panel_loads"], ["CHILL", "HOST", "LAN"])
        self.assertTrue(all("power-window" in p["holds"] for p in short["proposals"]))
        doc["power"]["minutes"] = 3
        equal = model.Facility(doc).view()["report"]
        self.assertFalse(equal["proposals"][0]["holds"])
        doc["power"]["loads"] = doc["power"]["loads"][-1:]
        partial = model.Facility(doc).view()["report"]
        self.assertFalse(partial["host"]["covered"])
        self.assertNotIn("cooling-loss", partial["cases"])
        self.assertIn("platform-supply-unknown", partial["proposals"][0]["holds"])
        doc["power"] = None
        self.assertIn("platform-supply-unknown", model.Facility(doc).view()["report"]["proposals"][0]["holds"])

    def test_no_empty_export_and_no_implicit_placement(self):
        d = examples.example()
        d["survey"].update(origin=[0, 0, 0], positions={})
        f = model.Facility(d)
        with self.assertRaisesRegex(ValueError, "no-positions"):
            spatial.features(f.site, d["survey"])
        self.assertEqual(f.view()["report"]["spatial"]["placed"], 0)
