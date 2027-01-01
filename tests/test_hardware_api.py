"""Real application sessions and audit transactions. No listener or hardware."""
from copy import deepcopy
import unittest

from energy.storage import person
from hardware import service
from hardware.values import MAX_INPUT, digest
from tests import test_energy_api as fixture
from tests.test_hardware_import import history
from tests.test_hardware_series import split

BASE = service.ROOT


class API(unittest.TestCase):
    setUp = fixture.Workspace.setUp
    restart = fixture.Workspace.restart
    hit = fixture.Workspace.hit
    login = fixture.Workspace.login
    create = fixture.Workspace.create
    sql = fixture.Workspace.sql

    def test_catalog_and_permissions(self):
        data = self.hit(BASE + "catalog")[1]
        self.assertIn("control-center", data["zones"])
        self.assertTrue(all(not p["writes"] for p in data["codecs"].values()))
        for path in ("example", "catalog"):
            self.hit(BASE + path, expected=403, HTTP_ORIGIN="https://unexpected.invalid")
            self.hit(BASE + path, expected=401, HTTP_COOKIE="")
        for name in ("viewer", "advisor"):
            self.login(name)
            self.hit(BASE + "example", expected=403)
            self.hit(BASE + "actions", {}, 403)

    def test_rehearse_recover_and_pin_actor(self):
        data = self.hit(BASE + "example")[1]
        head = data["record"]["head"]
        p = data["report"]["proposals"][0]
        action = dict(kind="inspect", proposal=p["sha256"], point=p["point"], confirmed=True,
                      fault="none", robot=p["recommended"])
        args = dict(record=data["record"], action=action)
        self.hit(BASE + "actions", args, 403, HTTP_X_CSRF_TOKEN="")
        self.hit(BASE + "actions", args, 400)
        self.hit(BASE + "actions", args, 409, HTTP_X_MOG_HEAD="a"*64)
        self.hit(BASE + "actions", dict(args, actor="another"), 422, HTTP_X_MOG_HEAD=head)
        view = self.hit(BASE + "actions", args, HTTP_X_MOG_HEAD=head)[1]
        event = view["report"]["audit"][0]
        self.assertEqual(event["actor"], person("north", "author"))
        self.assertEqual(event["outcome"], "recorded")
        self.assertEqual(view["report_sha256"], digest(view["report"]))
        self.assertIn("automatic-takeoff", view["report"]["jobs"][0]["steps"])
        self.assertEqual(self.hit(BASE + "replay", view["record"])[1], view)
        after = dict(args, record=view["record"])
        self.assertEqual(self.hit(BASE + "actions", after, HTTP_X_MOG_HEAD=head)[1], view)
        self.hit(BASE + "actions", dict(after, action=dict(action, confirmed=False)),
                 409, HTTP_X_MOG_HEAD=head)
        self.login("peer")
        self.hit(BASE + "actions", after, 409, HTTP_X_MOG_HEAD=head)
        restored = deepcopy(view["record"])
        restored["steps"][0]["actor"] = "1"*64
        self.hit(BASE + "replay", restored, 422)

    def test_refused_command_audited_without_payload(self):
        doc = self.hit(BASE + "example")[1]["record"]
        args = dict(record=doc, action=dict(kind="control", asset="TX-01"))
        data = self.hit(BASE + "actions", args, HTTP_X_MOG_HEAD=doc["head"])[1]
        report = data["report"]
        self.assertFalse(report["jobs"])
        self.assertFalse(report["audit"][-1]["accepted"])
        events = self.sql("SELECT tenant,actor,event FROM audit WHERE event LIKE 'hardware-%'")
        self.assertIn(("north", "author", "hardware-no-device-channel." +
                       digest(report["audit"][-1])), events)
        self.assertNotIn("TX-01", str(events))
        self.assertEqual(self.sql("SELECT count(*) FROM energy_cases"), [(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM outbox"), [(0,)])

    def test_read_only_history_and_size(self):
        view = self.hit(BASE + "import", history("sample,good,82"))[1]
        doc = view["record"]
        self.assertEqual(doc["site"]["lane"], "observed-export")
        self.assertEqual(view["report"]["proposals"][0]["reason"], "no-inspection-profile")
        data = self.hit(BASE+"actions", dict(record=doc, action=dict(kind="acknowledge",
                        point="Oil")), HTTP_X_MOG_HEAD=doc["head"])[1]
        self.assertEqual(data["report"]["audit"][0]["outcome"], "read-only-lane")
        self.hit(BASE + "replay", b"x"*(MAX_INPUT+1), 413)
        self.hit(BASE + "replay", b'{"id":"A","id":"B"}', 422)
        self.hit(BASE + "replay", {"url": "not-accepted"}, 422)
        self.hit(BASE + "replay", doc, 415, CONTENT_TYPE="text/plain")
        self.hit(BASE + "live", {}, 404)

    def test_export_series_uses_analyst_session_and_audits_only_digests(self):
        exports = split("history")
        policy = self.hit(BASE+"catalog")[1]["series"]
        self.assertEqual(policy["revision"], exports["revision"])
        self.assertIn("history-csv/v1", policy["formats"])
        self.hit(BASE+"import", exports, 403, HTTP_X_CSRF_TOKEN="")
        view = self.hit(BASE+"import", exports)[1]
        self.assertEqual(view["report"]["signals"][0]["alarm_seq"], 2)
        self.assertEqual(view["record"]["site"]["source_sha256"], digest(exports))
        self.assertEqual(view, self.hit(BASE+"replay", view["record"])[1])
        events = self.sql("SELECT tenant,actor,event FROM audit WHERE event LIKE 'hardware-import.%'")
        self.assertEqual(events, [("north", "author", "hardware-import."+view["report_sha256"])])
        self.assertNotIn("Temp", str(events))
        exports["windows"].reverse()
        self.hit(BASE+"import", exports, 422)
        self.login("viewer")
        self.hit(BASE+"import", split("history"), 403)

    def test_history_without_bound_is_unusable_and_retains_reading(self):
        doc = history("sample,good,82")
        del doc["clock_error_ms"]
        view = self.hit(BASE+"import", doc)[1]
        signal, = view["report"]["signals"]
        self.assertEqual(signal["latest"]["milli"], 82000)
        self.assertFalse(signal["usable"])
        self.assertEqual(signal["state"], "clock-unverified")
        self.assertFalse(view["report"]["proposals"])
        self.hit(BASE+"import", dict(doc, clock_error_ms=0), 422)

    def test_studies_replay_only_in_actor_tenant(self):
        path, value = self.create()
        use = dict(id=value["id"], head=value["brief"]["head"], end=None)
        reply = self.hit(BASE + "study", use)[1]
        self.assertEqual(reply["report"]["lane"], "modeled")
        self.assertEqual(reply["record"]["site"]["study_sha256"], digest(value["package"]["artifact"]))
        self.hit(BASE + "study", dict(use, head="0"*64), 409)
        self.hit(BASE + "study", dict(use, end=99), 422)
        self.hit(path + "/reviews", dict(head=use["head"], action="propose",
                 reason="retain-for-study"), 201, key="review-key-000011")
        self.hit(BASE + "study", use, 409)
        self.login("other")
        self.hit(BASE + "study", use, 404)

    def test_config_review_is_read_only_and_scope_matched(self):
        baseline = self.hit(BASE+"example")[1]["record"]
        altered = deepcopy(baseline["site"])
        altered["assets"][1]["firmware"] = "lab-b"
        altered["assets"][6]["assurance"]["exposure"] = "open"
        altered["response"]["removal_w"] += 1
        del altered["links"][0]
        pair = dict(baseline=baseline, candidate=altered)
        diff = self.hit(BASE+"compare", pair)[1]
        self.assertEqual(digest(diff["summary"]), diff["receipt"])
        self.assertTrue(diff["summary"]["response_changed"])
        self.assertFalse(diff["summary"]["inspection_changed"])
        self.assertEqual(diff["summary"]["removed_links"], [["GRID", "TX-01", "feeds"]])
        rows = {item["id"]: item for item in diff["summary"]["changes"]}
        self.assertEqual(set(rows), {"DR-07", "RY-02"})
        self.assertIn("binding", rows["RY-02"]["changed"])
        self.assertIn("exposure-open", rows["DR-07"]["holds"])
        self.assertEqual(rows["DR-07"]["dependent_assets"], ["CAM-07"])
        self.assertEqual(self.hit(BASE+"example")[1]["record"], baseline)
        altered["lane"] = "observed-export"
        self.hit(BASE+"compare", pair, 422)
        self.hit(BASE+"compare", b" "*(service.MAX_PAIR+1), 413)

    def test_disturbance_replays_and_compares_without_signal_authority(self):
        from tests.test_hardware_disturbance import event
        left = self.hit(BASE+"import", event("000249"))[1]
        right = self.hit(BASE+"import", event("000500"))[1]
        self.assertEqual(left["report"]["signals"], [])
        self.assertEqual(left, self.hit(BASE+"replay", left["record"])[1])
        timing = self.hit(BASE+"compare", dict(baseline=left["record"], candidate=right["record"]))[1]
        self.assertEqual(timing["summary"]["trigger_comparison"]["candidate_trigger"], "later")
        self.hit(BASE+"import", event("000750"), 422)
        self.hit(BASE+"import", event(), 403, HTTP_X_CSRF_TOKEN="")

    def test_water_station_replays_selected_values_and_refuses_address_drift(self):
        view = self.hit(BASE+"examples/water")[1]
        depth, pressure = view["report"]["signals"]
        self.assertEqual([s["milli"] for s in depth["history"]], [3900, 4125])
        self.assertTrue(depth["usable"])
        self.assertEqual([s["milli"] for s in pressure["history"]], [123400, None])
        self.assertEqual(pressure["state"], "bad")
        self.assertFalse(pressure["usable"])
        self.assertEqual(view["report"]["proposals"], [])
        sensors = [a["ports"][0] for a in view["report"]["inventory"] if a["ports"]]
        self.assertIn("register-block/v1", sensors[0]["candidates"])
        self.assertIn("serial-group/v1", sensors[1]["candidates"])
        doc = view["record"]["site"]
        self.assertEqual(view, self.hit(BASE+"replay", view["record"])[1])
        doc["points"][1]["map"]["layout"][-1] += 1
        self.hit(BASE+"replay", view["record"], 422)

    def test_allowlisted_walkthroughs_use_real_readers(self):
        from gridcore.inventory import FILES
        from hardware import training
        directory = self.hit(BASE+"catalog")[1]
        formats = {lesson["format"] for lesson in directory["lessons"]}
        self.assertEqual(set(directory["imports"]), formats - {directory["revision"]})
        self.assertTrue(set(training.FILES) <= set(FILES))
        for lesson in directory["lessons"]:
            self.assertFalse(lesson["writes"] or lesson["transport"] or lesson["hardware_tested"])
            key = lesson["id"]
            value = self.hit(BASE+"examples/"+key)[1]
            self.assertFalse(value["report"]["operational_authority"])
            self.assertEqual(value, self.hit(BASE+"replay", value["record"])[1])
            self.assertEqual(training.load(key), value["record"]["site"])
        for name in ("unknown", "station", "components.json", "cim/other"):
            self.hit(BASE+"examples/"+name, expected=404)
        self.login("viewer")
        self.hit(BASE+"examples/exchange", expected=403)
