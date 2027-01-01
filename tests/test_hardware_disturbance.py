"""Independent recorder vectors. These are synthetic primary and secondary indications."""
from copy import deepcopy
import unittest

from hardware import assurance, disturbance, onboard
from hardware.values import digest, timestamp
from hardware.workflow import Trial, restore
from lfe.catalog import ROOT, decode


def event(trigger="000749", error=125):
    cfg = "\n".join(["North,MeterA,1999", "2,1A,1D",
                     "1,Bus,A,F1,V,0.5,-1,0,-100,100,115000,120,S", "1,Aux,,F1,1",
                     "60", "1", "4000,4", "31/12/2026,18:59:59.999999",
                     "31/12/2026,19:00:00." + trigger, "ASCII", "1"])
    dat = "1,0,8,1\n2,250,-4,0\n3,500,8,0\n4,750,-4,1\n"
    return dict(revision=onboard.REVISION, id="demo", owner="analyst", reference="Bench training",
                format=disturbance.FORMAT, name="Test", now=timestamp("2027-01-01T00:00:01Z"),
                data=dict(cfg=cfg, dat=dat, utc_offset="-05:00", clock_error_us=error))


def capture(*args):
    return Trial(onboard.convert(event(*args)))


class Disturbance(unittest.TestCase):
    def test_submillisecond_secondary_and_contact(self):
        trial = capture("000249")
        view = trial.view()
        self.assertEqual(view, restore(view["record"]).view())
        self.assertFalse(trial.signals)
        self.assertEqual(view["report"]["proposals"], [])
        d = view["report"]["disturbance"]
        self.assertEqual(d["start_us"], 1798761599999999)
        self.assertEqual(d["trigger_us"] - d["start_us"], 250)
        self.assertEqual(d["offsets_us"], [0, 250, 500, 750])
        v, s = d["channels"]
        self.assertEqual(v["side"], "S")
        self.assertEqual((v["primary"], v["secondary"]), ("115000", "120"))
        self.assertEqual(v["values_milli"], [3000, -3000, 3000, -3000])
        self.assertEqual((v["min_milli"], v["max_milli"], v["rms_milli"]), (-3000, 3000, 3000))
        self.assertEqual(s["transitions"], [2, 4])
        self.assertEqual(s["values_milli"], [1000, 0, 0, 1000])
        self.assertFalse(d["operational_authority"])
        self.assertEqual(d["source_sha256"], digest(event("000249")["data"]))

    def test_public_example_preserves_gap_and_side(self):
        doc = decode((ROOT/"examples/hardware-disturbance.json").read_bytes())
        d = Trial(onboard.convert(doc)).view()["report"]["disturbance"]
        self.assertEqual(d["start_us"], timestamp("2027-01-15T08:00:00Z")*1000 + 125)
        self.assertEqual(d["trigger_us"]-d["start_us"], 16250)
        a, v, contact = d["channels"]
        self.assertEqual((a["side"], a["max_milli"]), ("P", 40000))
        self.assertEqual((v["missing"], v["values_milli"][31], v["rms_milli"]), (1, None, None))
        self.assertEqual(contact["transitions"], [49])

    def test_missing_extrema_and_no_assumed_zeros(self):
        doc = event("000749")
        doc["data"]["dat"] = "\n".join(f"{i+1},{i*250},99999,0" for i in range(4))
        d = Trial(onboard.convert(doc)).site.disturbance
        v, binary = d["channels"]
        self.assertEqual(v["missing"], 4)
        self.assertTrue(all(v[k] is None for k in ("min_milli", "max_milli", "rms_milli")))
        self.assertEqual(binary["transitions"], [])

    def test_uniform_rate_allows_only_submicrosecond_rounding(self):
        doc = event("000499")
        doc["data"]["cfg"] = doc["data"]["cfg"].replace("4000,4", "3840.0,4")
        doc["data"]["dat"] = "1,0,8,1\n2,260,0,1\n3,521,-4,1\n4,781,0,1\n"
        d = Trial(onboard.convert(doc)).site.disturbance
        self.assertEqual(d["channels"][0]["rms_milli"], 2236)
        doc["data"]["dat"] = doc["data"]["dat"].replace("521", "522")
        with self.assertRaisesRegex(ValueError, "time-grid"):
            onboard.convert(doc)

    def test_clock_uncertainty_can_prevent_ordering(self):
        previous = capture("000249")
        for instant, error, status in [("000499", 125, "overlap"), ("000500", 125, "later"),
                                       ("000000", 10, "earlier"), ("000749", None, "unknown")]:
            result = assurance.compare(previous, capture(instant, error))
            self.assertEqual(result["receipt"], digest(result["summary"]))
            timing = result["summary"]["trigger_comparison"]
            self.assertEqual(timing["candidate_trigger"], status)
            self.assertEqual(timing["delta_us"], int(instant)-249)
        shifted = event("000124")
        shifted["data"]["cfg"] = shifted["data"]["cfg"].replace("North", "Other")
        with self.assertRaisesRegex(ValueError, "capture-station"):
            assurance.compare(previous, Trial(onboard.convert(shifted)))

    def test_changed_document_and_live_semantics_rejected(self):
        original = capture("000249").site.doc
        for key, value in (("lane", "simulated"), ("lane", "modeled"), ("owner", "Other"),
                           ("source_sha256", "a"*64), ("reference", "Changed")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                Trial(dict(original, **{key:value}))
        edited = deepcopy(original)
        edited["disturbance"]["clock_error_us"] = 0
        with self.assertRaisesRegex(ValueError, "capture-source"):
            Trial(edited)
        edited = deepcopy(original)
        edited["assets"][0]["kind"] = "protection-relay"
        with self.assertRaisesRegex(ValueError, "capture-recorder"):
            Trial(edited)

    def test_bad_pairs_rejected_as_a_unit(self):
        for field, edits in (
            ("cfg", [("1999", "2013"), ("ASCII", "BINARY"), ("4000,4", "4000,5"),
                     ("1A,1D", "1A,2D"), ("Aux", "Bus"), ("F1,V", "F1,kV"),
                     ("-1,0,-100", "-1,1,-100"), (",120,S", ",0,S"), ("0.5", "0"),
                     ("-100", "200"), ("-100", "-3"), ("4000", "4000.5"),
                     ("North", "../North"), ("31/12", "31/02"), ("000249", "001000"),
                     ("ASCII\n1", "ASCII\n2"), ("1\n4000", "2\n4000")]),
            ("dat", [("2,250", "3,250"), ("250", "500"), (",8,1", ",8,2"),
                     (",8,1", ",,1"), ("-4,0", "101,0"), (",8,1", ",8,1,0"),
                     ("3,500", "\n3,500"), ("1,0", "1,1")])):
            for old, new in edits:
                doc = event("000249")
                self.assertIn(old, doc["data"][field])
                doc["data"][field] = doc["data"][field].replace(old, new)
                with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                    onboard.convert(doc)

    def test_explicit_offset_and_bounds_required(self):
        for bad in (dict(utc_offset=None), dict(utc_offset="-00:00"), dict(utc_offset="+14:30"),
                    dict(clock_error_us=-1), dict(clock_error_us=True), dict(dat="0"*48001),
                    dict(cfg=["x"]), dict(options="auto"), dict(dat=""), dict(cfg="x\r")):
            doc = event("000249")
            doc["data"].update(bad)
            with self.subTest(fields=list(bad)), self.assertRaises(ValueError):
                onboard.convert(doc)
        doc = event("000249")
        doc["now"] -= 1000
        with self.assertRaisesRegex(ValueError, "capture-window"):
            onboard.convert(doc)
