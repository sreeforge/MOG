"""Observed-only SCADA windows with explicit evidence of clock uncertainty."""
from copy import deepcopy
import unittest

from hardware import onboard, series, training, workflow
from hardware.values import digest, iso
from lfe.catalog import ROOT, decode
from tests.test_hardware_import import envelope, history, snapshot, TAGS


def fixture(key):
    return decode((ROOT / f"examples/hardware-{key}.json").read_bytes())


def split(key):
    """Split an independently readable fixture at a known cutoff. Do not reset its source sequence."""
    first, last = fixture(key), fixture(key)
    if key == "history":
        head, *records = first["data"].splitlines()
        first["data"] = "\n".join([head] + records[:3])
        last["data"] = "\n".join([head] + records[3:])
        first["now"] -= 88_000
    else:
        name = "frames" if key == "pubsub" else "samples"
        first["data"][name].pop()
        del last["data"][name][:2]
        first["now"] -= 23_000 if key == "pubsub" else 15_000
    return dict(revision=series.REVISION, windows=[first, last])


def imported(package):
    return workflow.Trial(onboard.convert(package))


class Clocks(unittest.TestCase):
    def test_length_reading_requires_exact_source_units(self):
        doc = snapshot(UnitsAbbreviation="m", Value=7.23)
        doc["data"]["unit"] = "m"
        self.assertEqual(imported(doc).signals["Oil"]["latest"]["milli"], 7230)
        doc["data"]["unit"] = "mm"
        with self.assertRaisesRegex(ValueError, "historian-unit"):
            imported(doc)

    def test_missing_and_explicit_unknown_never_assume_exact_time(self):
        for doc in (history("sample,good,84"), snapshot(), split("pubsub")["windows"][0]):
            del doc["clock_error_ms"]
            for source in (doc, dict(doc, clock_error_ms=None)):
                trial = imported(source)
                self.assertEqual(trial.site.doc["source_sha256"], digest(source))
                for name, signal in trial.signals.items():
                    self.assertNotIn("uncertainty_ms", trial.site.bindings[name])
                    self.assertEqual(signal["state"], "clock-unverified")
                    self.assertFalse(signal["usable"])
                    self.assertIsNone(signal["alarm_seq"])
                    self.assertIsNotNone(signal["latest"]["milli"])
                self.assertTrue(all(c["milli"] is None for t in trial.timeline for c in t["changes"]))

    def test_expiry_on_age_plus_bound_and_no_weakening_of_bad_quality(self):
        source = snapshot()
        at = source["now"]
        source["clock_error_ms"] = 750
        before = imported(dict(source, now=at+4249))
        after = imported(dict(source, now=at+4250))
        self.assertTrue(before.signals["Oil"]["usable"])
        self.assertEqual(after.signals["Oil"]["state"], "stale")
        self.assertEqual(after.timeline[-1]["when"], at + 4250)
        self.assertEqual(after.timeline[-1]["kind"], "expiry")
        self.assertNotEqual(after.head, before.head)
        self.assertEqual(imported(dict(snapshot(Good=False), clock_error_ms=None)).signals["Oil"]["state"], "bad")
        self.assertIsNone(imported(dict(history("sample,good,85"), clock_error_ms=60000)).signals["Oil"]["alarm_seq"])

    def test_export_bound_is_integer_and_format_specific(self):
        for x in (0, -1, True, 1.0, "500", 86_400_001, {}, []):
            with self.subTest(x=x), self.assertRaisesRegex(ValueError, "export-clock-bound"):
                imported(dict(snapshot(), clock_error_ms=x))
        with self.assertRaisesRegex(ValueError, "export-clock-format"):
            imported(dict(envelope("tag-inventory", TAGS), clock_error_ms=1))
        self.assertEqual(imported(dict(snapshot(), clock_error_ms=86_400_000)).signals["Oil"]["state"], "stale")

    def test_explicit_prior_site_replays_without_modifying_its_declared_assumption(self):
        doc = onboard.convert(snapshot())
        port = doc["assets"][0]["ports"][0]
        port["uncertainty_ms"] = 0
        record = workflow.Trial(doc).record()
        self.assertEqual(workflow.restore(record).record(), record)
        self.assertFalse(workflow.restore(record).view()["report"]["authenticated_source"])


class Series(unittest.TestCase):
    def test_one_file_and_two_windows_have_same_signal_history(self):
        for k in ("history", "stream", "pubsub"):
            whole = workflow.Trial(training.load(k))
            exports = split(k)
            original = deepcopy(exports)
            joined = imported(exports)
            self.assertEqual(exports, original)
            self.assertEqual(joined.signals, whole.signals)
            self.assertEqual(joined.timeline, whole.timeline)
            self.assertNotEqual(joined.head, whole.head)
            doc = joined.site.doc
            self.assertEqual(doc["source_sha256"], digest(original))
            self.assertEqual([w["source_sha256"] for w in doc["series"]["windows"]],
                             [digest(w) for w in original["windows"]])
            self.assertEqual(workflow.restore(joined.record()).view(), joined.view())
            self.assertEqual(joined.site.lane, "observed-export")
            self.assertFalse(joined.view()["report"]["operational_authority"])

    def test_disconnected_window_and_low_quality_recovery_cannot_clear_alarm(self):
        exports = split("history")
        start, end = exports["windows"]
        self.assertEqual(imported(start).signals["Temp"]["state"], "disconnected")
        self.assertIsNone(imported(end).signals["Temp"]["alarm_seq"])
        joint = imported(exports)
        self.assertEqual(joint.signals["Temp"]["alarm_seq"], 2)
        self.assertEqual(joint.signals["Temp"]["state"], "uncertain")
        joint.append(joint.head, "Ack", dict(kind="acknowledge", point="Temp"))
        self.assertEqual(joint.audit[-1]["outcome"], "read-only-lane")
        self.assertFalse(joint.ack)
        end["data"] = end["data"].replace("uncertain,72", "good,72")
        self.assertEqual([e["state"] for e in imported(exports).signals["Temp"]["transitions"]],
                         ["raised", "cleared"])

    def test_gaps_quarantine_later_samples_across_cutoff(self):
        exports = split("stream")
        first, last = exports["windows"]
        first["data"]["samples"].pop()
        trial = imported(exports)
        self.assertEqual(trial.signals["Air"]["state"], "sequence-gap")
        self.assertFalse(trial.signals["Air"]["usable"])
        first["clock_error_ms"] = None
        with self.assertRaisesRegex(ValueError, "series-clock"):
            imported(exports)
        last["clock_error_ms"] = None
        self.assertEqual(imported(exports).signals["Air"]["state"], "sequence-gap")

    def test_pubsub_message_identity_and_writer_sequence_span_files(self):
        exports = split("pubsub")
        first, last = exports["windows"]
        packet = last["data"]["frames"][0]
        earlier = deepcopy(first["data"]["frames"][-1])
        earlier["received"] = packet["received"]
        last["data"]["frames"].insert(0, earlier)
        trial = imported(exports)
        self.assertEqual([e["status"] for e in trial.receipts[4:6]], ["duplicate"]*2)
        self.assertEqual(len(trial.signals["Return"]["history"]), 3)
        self.assertEqual(trial.signals["Return"]["alarm_seq"], 2)
        earlier["message"]["Messages"][0]["Payload"]["Return"]["Value"] = 23
        with self.assertRaisesRegex(ValueError, "ua-conflicting-frame"):
            imported(exports)
        del last["data"]["frames"][0]
        packet["message"]["Messages"][0]["SequenceNumber"] += 1
        self.assertEqual({s["state"] for s in imported(exports).signals.values()}, {"sequence-gap"})

    def test_contract_drift_cannot_silently_rebind_points(self):
        for key, patch, reason in (("id", "Elsewhere", "series-scope"), ("owner", "Other", "series-scope"),
                                   ("name", "Other", "series-scope"), ("reference", "Other", "series-scope"),
                                   ("clock_error_ms", 101, "series-clock")):
            exports = split("history")
            exports["windows"][1][key] = patch
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, reason):
                imported(exports)
        for k in ("stream", "pubsub", "history"):
            exports = split(k)
            last = exports["windows"][-1]
            if k == "stream":
                last["data"]["ttl_ms"] += 1
            elif k == "pubsub":
                last["data"]["points"].reverse()
            else:
                last["data"] = last["data"].replace(",73,", ",72,")
            with self.subTest(k=k), self.assertRaisesRegex(ValueError, "series-map"):
                imported(exports)

    def test_reviewed_receipt_cutoffs_require_new_arrivals(self):
        exports = split("history")
        a, b = exports["windows"]
        for change in (-1, 60_000):
            with self.subTest(delta=change), self.assertRaisesRegex(ValueError, "series-receipt"):
                imported(dict(exports, windows=[dict(a, now=a["now"]+change), b]))
        b["now"] = a["now"]
        with self.assertRaisesRegex(ValueError, "series-order"):
            imported(exports)

    def test_delivery_identity_not_receipt_time_determines_duplicates(self):
        windows = []
        for i in range(8):
            export = snapshot()
            export["now"] += 1000*i
            export["data"]["samples"][0]["received"] = iso(export["now"])
            windows.append(export)
        exports = dict(revision=series.REVISION, windows=windows)
        trial = imported(exports)
        self.assertEqual([r["status"] for r in trial.receipts], ["fresh"] + ["duplicate"]*7)
        self.assertEqual(trial.signals["Oil"]["state"], "stale")
        self.assertEqual(trial.signals["Oil"]["latest"]["received"], windows[0]["now"])
        windows[2]["data"]["samples"][0]["value"]["Value"] = 60
        self.assertEqual(imported(exports).signals["Oil"]["state"], "conflict")

    def test_changed_records_and_malformed_series_cannot_hide_a_window(self):
        exports = split("pubsub")
        site = onboard.convert(exports)
        for key, val in (("through", site["now"]), ("events", 0), ("source_sha256", "0"*64)):
            edited = deepcopy(site)
            edited["series"]["windows"][0][key] = val
            with self.subTest(field=key), self.assertRaises(ValueError):
                workflow.Trial(edited)
        no_bound = deepcopy(site)
        no_bound["assets"][0]["ports"][0]["uncertainty_ms"] = 0
        with self.assertRaisesRegex(ValueError, "series-clock"):
            workflow.Trial(no_bound)
        with self.assertRaisesRegex(ValueError, "series-source"):
            workflow.Trial(dict(site, lane="simulated"))
        with self.assertRaisesRegex(ValueError, "series-binding"):
            workflow.Trial(dict(site, owner="Elsewhere"))
        for value in (None, [], [fixture("stream")], [fixture("stream")]*9, [None, None],
                      [fixture("components")]*2, [exports, exports]):
            with self.assertRaises(ValueError):
                imported(dict(exports, windows=value))
        with self.assertRaisesRegex(ValueError, "series-fields"):
            imported(dict(exports, extra=True))
        with self.assertRaisesRegex(ValueError, "series-size"):
            imported(dict(exports, windows=["x"*96_000, "y"]))
