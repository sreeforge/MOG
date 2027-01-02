"""Direct analyst, origin and replay checks over the real workspace adapter."""
from copy import deepcopy
from unittest.mock import patch
import unittest

from energy.storage import person
from gridcore import inventory, selfcheck
from hardware.twin import connectors, examples, model, renderer, service
from hardware.values import digest
from lfe.catalog import decode, encode, sha
from tests import test_energy_api as base
from tests.test_hardware_codecs import vectors

ROOT = service.ROOT


def bind(reader, concept=False):
    return dict(option=connectors.CONCEPT if concept else reader["id"], reader=reader["id"],
                id="Reader", name="Imported monitor", family="unclassified" if concept else "generator-set",
                reference="Capture-42", authorized=True, file=encode(reader["sample"]).decode())


class Mapping(unittest.TestCase):
    def test_each_offline_reader_reuses_the_checked_codec(self):
        directory = connectors.directory()
        seen = set()
        for r in directory["readers"]:
            key = r["id"]
            with self.subTest(key):
                seen.add(key)
                self.assertFalse(r["hardware_tested"] or r["transport"] or r["writes"])
                request = bind(r)
                view = connectors.bind(request, "c"*64)
                receipt = view["receipt"]
                self.assertEqual(receipt["file_sha256"], sha(request["file"].encode()))
                self.assertFalse(receipt["connected"] or receipt["operational_authority"])
                s, = view["report"]["signals"]
                self.assertEqual(s["latest"]["milli"], vectors()[key][3])
                self.assertTrue(receipt["usable_at_file_time"])
                self.assertEqual(view["report"]["proposals"], [])
                doc = view["record"]["facility"]["site"]
                self.assertEqual(doc["assets"][1]["id"], "Monitor")
                self.assertEqual(doc["assets"][0]["stage"], "unverified")
                self.assertFalse(doc["assets"][0]["commissioned"])
                self.assertEqual(doc["lane"], "simulated")
                self.assertEqual(doc["points"][0]["via"], "Monitor")
        self.assertEqual(seen, set(vectors()) - {"study/v1", "cim/v1"})

    def test_concept_uses_the_same_real_reader_without_implying_a_driver(self):
        reader = connectors.directory()["readers"][0]
        request = bind(reader, True)
        receipt = connectors.bind(request, "e"*64)["receipt"]
        self.assertTrue(receipt["fictional"])
        self.assertEqual(receipt["reader"], reader["id"])
        self.assertFalse(receipt["commands"] or receipt["connected"])
        for patching in (dict(reader="imaginary"), dict(family="generator-set"),
                         dict(family="nuclear-grid-boundary"), dict(option="invented"),
                         dict(authorized=False), dict(authorized=1), dict(reference="file://test"),
                         dict(token="never"), dict(id="<bad>"), dict(file='{"revision":1,"revision":2}'),
                         dict(file="x"*32769), dict(file="{}"), dict(file="\ud800")):
            with self.assertRaises(ValueError):
                connectors.bind(dict(request, **patching), "f"*64)

    def test_independent_monitors_preserve_prior_inputs_and_calculations(self):
        actor = "f"*64
        base = model.Facility(examples.example())
        original = base.record()
        for reader in connectors.directory()["readers"]:
            with self.subTest(reader["id"]):
                mapping = bind(reader)
                mapped = connectors.bind(mapping, actor)
                data = dict(record=base.record(), before=base.head, confirmed=True, mapping=mapping,
                            mode="new-asset", expected=mapped["receipt"]["sha256"])
                sealed = deepcopy(data)
                merged = connectors.incorporate(data, actor)
                receipt = merged["receipt"]
                self.assertEqual(receipt["before"], base.head)
                self.assertEqual(receipt["mapping"], mapped["receipt"]["sha256"])
                self.assertEqual(receipt["file_sha256"], sha(mapping["file"].encode()))
                self.assertEqual(receipt["state"], "fresh")
                self.assertFalse(receipt["operational_authority"] or receipt["connected"])
                self.assertEqual(data, sealed)
                study = model.restore(merged["record"])
                self.assertEqual(study.power, base.power)
                self.assertEqual(study.site.assets[receipt["via"]]["source"], "sha256-"+receipt["file_sha256"])
                self.assertNotIn(receipt["via"], study.doc["survey"]["positions"])
                self.assertEqual(study.site.assets["Reader"]["stage"], "unverified")
                self.assertEqual(merged["report"], study.view()["report"])
                self.assertEqual(merged["report"]["illustration"], "ridge")
                placed = deepcopy(study.doc)
                placed["survey"]["positions"]["Reader"] = [0, 0, 0]
                self.assertIsNone(model.Facility(placed).view()["report"]["illustration"])
                with self.assertRaisesRegex(ValueError, "file-already-mapped"):
                    connectors.incorporate(dict(data, record=study.record(), before=study.head,
                                                 mode="additional-point"), actor)
        self.assertEqual(base.record(), original)

    def test_explicit_association_and_stale_at_site_time(self):
        site = examples.example()
        site["case"] = "panel-loss"
        base = model.Facility(site)
        target = base.site.assets["HOST"]
        r = next(r for r in connectors.directory()["readers"] if r["id"] == "register/v1")
        file = deepcopy(r["sample"])
        file["as_of"] -= file["ttl_ms"]
        file["samples"][0].update(at=file["as_of"], received=file["as_of"])
        actor = "a"*64
        mapping = dict(bind(r), id=target["id"], family=target["kind"], name=target["name"],
                       file=encode(file).decode())
        reviewed = connectors.bind(mapping, actor)["receipt"]
        self.assertTrue(reviewed["usable_at_file_time"])
        body = dict(record=base.record(), before=base.head, mapping=mapping, expected=reviewed["sha256"],
                    mode="additional-point", confirmed=True)
        result = connectors.incorporate(body, actor)
        self.assertFalse(result["receipt"]["usable_at_site_time"])
        self.assertEqual(result["receipt"]["state"], "stale")
        self.assertEqual(result["report"]["power"], base.power)
        self.assertEqual(result["record"]["facility"]["site"]["assets"][:-1], site["site"]["assets"])
        for bad,reason in [({"confirmed":False}, "confirmation-required"), ({"mode":"new-asset"}, "duplicate-asset"),
                           ({"before":"e"*64}, "stale-record"), ({"expected":"c"*64}, "mapping-changed"),
                           ({"mode":"replace"}, "addition-mode"), ({"credential":"invalid"}, "addition-fields")]:
            with self.assertRaisesRegex(ValueError, reason):
                connectors.incorporate(dict(body, **bad), actor)
        with self.assertRaisesRegex(ValueError, "mapping-changed"):
            connectors.incorporate(body, "b"*64)
        for altered,reason in [(dict(mapping, name="Other"), "asset-mismatch"),
                               (dict(mapping, family="smart-meter"), "asset-mismatch"),
                               (dict(mapping, file=encode(dict(file, lane="observed-export")).decode()), "different-lanes"),
                               (dict(mapping, file=encode(dict(file, as_of=base.site.now+1)).decode()), "later-source"),
                               (bind(r, True), "separate-inventory-required")]:
            pin = connectors.bind(altered, actor)["receipt"]["sha256"]
            with self.assertRaisesRegex(ValueError, reason):
                connectors.incorporate(dict(body, mapping=altered, expected=pin), actor)
        base.append(base.head, "deny", dict(kind="control", asset="HOST"))
        with self.assertRaisesRegex(ValueError, "preserve-history"):
            connectors.incorporate(dict(body, record=base.record(), before=base.head), actor)

    def test_missing_fields_time_boundaries_and_conflicts(self):
        reader = connectors.directory()["readers"][0]
        data = bind(reader)
        def send(obj):
            return connectors.bind(dict(data, file=encode(obj).decode()), "f"*64)
        sample = dict(reader["sample"], lane="observed-export")
        for patching in (dict(version="other"), dict(protocol="other"), dict(lane="live"),
                         dict(reader="study/v1"), dict(mapping=None), dict(samples=[]),
                         dict(samples=[dict(sample["samples"][0], seq=True)]),
                         dict(samples=[dict(sample["samples"][0], command=True)]),
                         dict(uncertainty_ms=None), dict(uncertainty_ms=-1)):
            with self.assertRaises(ValueError):
                send(dict(sample, **patching))
        sample.pop("uncertainty_ms")
        with self.assertRaisesRegex(ValueError, "reader-fields"):
            send(sample)
        sample.update(uncertainty_ms=sample["ttl_ms"])
        receipt = send(sample)["receipt"]
        self.assertEqual(receipt["state"], "stale")
        self.assertFalse(receipt["usable_at_file_time"])
        sample["samples"].append(dict(sample["samples"][0], quality="bad"))
        self.assertEqual(send(sample)["receipt"]["state"], "conflict")


class TwinAPI(unittest.TestCase):
    setUp = base.Workspace.setUp
    restart = base.Workspace.restart
    hit = base.Workspace.hit
    login = base.Workspace.login
    sql = base.Workspace.sql

    def test_hosted_modules_only_and_integrity(self):
        self.assertTrue(set(renderer.FILES) <= set(inventory.FILES))
        for path in renderer.STATIC:
            _, raw, headers = self.hit(path)
            self.assertGreater(len(raw), 50)
            self.assertNotIn("unsafe-", headers["Content-Security-Policy"])
            if path.endswith(".js"):
                self.assertTrue(headers["Content-Type"].startswith("text/javascript"))
        self.assertIn(b"MIT", self.hit("/three.LICENSE")[1])
        with patch.object(renderer, "_read", return_value=b"invalid"):
            self.hit("/three.core.js", expected=503)
        with self.assertRaises(ValueError):
            renderer.module("/other")
        self.hit("/twin", {}, 405)
        self.hit("/twin", expected=403, HTTP_HOST="wrong")
        self.hit(ROOT+"directory", expected=401, HTTP_COOKIE="")
        self.hit(ROOT+"directory", expected=403, HTTP_ORIGIN="https://wrong.invalid")
        self.hit(ROOT+"examples/unknown", expected=404)
        self.hit(ROOT+"launch", {}, 404)
        self.hit(ROOT+"actions", {}, 403, HTTP_X_CSRF_TOKEN="")
        self.hit(ROOT+"replay", b"x"*(service.MAX_BYTES+1), 413)
        for actor in ("viewer", "advisor"):
            self.login(actor)
            self.hit(ROOT+"directory", expected=403)
            for route in service.WRITES:
                self.hit(route, {}, 403)

    def test_exercise_history_replay_and_no_tenant_authority_in_export(self):
        start = self.hit(ROOT+"examples/ridge")[1]
        r = start["record"]
        self.assertEqual(start, self.hit(ROOT+"replay", r)[1])
        p = start["report"]["proposals"][0]
        step = dict(kind="simulate", profile=p["profile"], proposal=p["sha256"], fault="none", confirmed=True)
        request = dict(record=r, action=step)
        self.hit(ROOT+"actions", request, 400)
        self.hit(ROOT+"actions", dict(request, role="analyst"), 422, HTTP_X_MOG_HEAD=r["head"])
        self.hit(ROOT+"actions", request, 409, HTTP_X_MOG_HEAD="d"*64)
        view = self.hit(ROOT+"actions", request, HTTP_X_MOG_HEAD=r["head"])[1]
        event, = view["report"]["audit"]
        self.assertEqual(event["actor"], person("north", "author"))
        self.assertEqual(event["outcome"], "recorded")
        scoped = dict(request, record=view["record"])
        self.assertEqual(view, self.hit(ROOT+"actions", scoped, HTTP_X_MOG_HEAD=r["head"])[1])
        job, = view["report"]["jobs"]
        packet = dict(record=view["record"], job=job["id"], photo=job["photo"]["sha256"])
        result = self.hit(ROOT+"photo", packet)[1]
        self.assertTrue(result["synthetic"])
        self.hit(ROOT+"photo", dict(packet, photo="c"*64), 422)
        self.assertEqual(self.hit(ROOT+"hardware", view["record"])[1]["revision"], "mog.hardware-record/v1")
        self.login("other")
        self.hit(ROOT+"actions", scoped, 409, HTTP_X_MOG_HEAD=r["head"])
        replayed = self.hit(ROOT+"replay", view["record"])[1]
        self.assertFalse(replayed["report"]["authenticated_history"])
        self.assertEqual(replayed["report_sha256"], view["report_sha256"])
        self.assertEqual(self.sql("SELECT count(*) FROM audit WHERE tenant='south' AND "
                                  "event LIKE 'twin-recorded.%'"), [(0,)])

    def test_measured_pairs_are_relative_and_replay_bound(self):
        r = self.hit(ROOT+"examples/compute")[1]["record"]
        survey = r["facility"]["survey"]
        survey["positions"].update({"TX-01": [0, 0, 0], "BUS": [3000, -4000, 12000]})
        request = dict(record=r, start="TX-01", end="BUS")
        self.hit(ROOT+"distance", request, 422)
        request["record"] = self.hit(ROOT+"replay", r["facility"])[1]["record"]
        measured = self.hit(ROOT+"distance", request)[1]
        self.assertFalse(measured["navigation"] or measured["clearance"])
        self.assertEqual(measured["delta_mm"], [3000, -4000, 12000])
        self.assertEqual((measured["horizontal_mm"], measured["straight_mm"]), (5000, 13000))
        for bad in ("OIL-01", "TX-01", "unknown"):
            self.hit(ROOT+"distance", dict(request, end=bad), 422)

    def test_denied_control_audited_and_recoverable_without_body(self):
        r = self.hit(ROOT+"examples/aviation")[1]["record"]
        request = dict(record=r, action=dict(kind="control", asset="HELI"))
        result = self.hit(ROOT+"actions", request, HTTP_X_MOG_HEAD=r["head"])[1]
        event, = result["report"]["audit"]
        self.assertEqual(event["outcome"], "no-device-channel")
        self.assertFalse(event["accepted"])
        rows = self.sql("SELECT event FROM audit WHERE event LIKE 'twin-no-device-channel.%'")
        self.assertEqual(rows, [("twin-no-device-channel."+digest(event),)])
        self.restart()
        self.assertEqual(self.hit(ROOT+"replay", result["record"])[1], result)

    def test_reader_authorization_is_audited_without_field_contents(self):
        info = self.hit(ROOT+"directory")[1]
        reader = info["connectors"]["readers"][2]
        data = bind(reader, True)
        self.hit(ROOT+"mapping", data, 403, HTTP_X_CSRF_TOKEN="other")
        self.hit(ROOT+"mapping", dict(data, authorized=False), 422)
        view = self.hit(ROOT+"mapping", data)[1]
        self.assertEqual(view["receipt"]["actor"], person("north", "author"))
        self.assertEqual(view["receipt"]["basis"], view["record"]["head"])
        result = self.hit(ROOT+"replay", view["record"])[1]
        self.assertEqual(result["report"], view["report"])
        log = self.sql("SELECT event FROM audit WHERE event LIKE 'twin-mapping.%'")
        self.assertEqual(log, [("twin-mapping."+digest(view),)])
        self.assertNotIn("Capture-42", str(self.sql("SELECT * FROM audit")))

    def test_authorized_join_is_scoped_to_the_mapping_and_record(self):
        info = self.hit(ROOT+"directory")[1]
        first,second = [bind(r) for r in info["connectors"]["readers"][:2]]
        for data in (first, second):
            data["file"] = encode(dict(decode(data["file"].encode()), lane="observed-export")).decode()
        one = self.hit(ROOT+"mapping", first)[1]
        two = self.hit(ROOT+"mapping", second)[1]
        body = dict(record=one["record"], before=one["record"]["head"], mode="additional-point",
                    mapping=second, expected=two["receipt"]["sha256"], confirmed=True)
        self.hit(ROOT+"incorporate", body, 403, HTTP_X_CSRF_TOKEN="bad")
        self.hit(ROOT+"incorporate", dict(body, confirmed=False), 422)
        ok = self.hit(ROOT+"incorporate", body)[1]
        self.assertEqual(len(ok["report"]["signals"]), 2)
        self.assertEqual(ok["report"]["lane"], "observed-export")
        self.assertEqual(ok["receipt"]["actor"], person("north", "author"))
        self.assertEqual(ok["report"]["proposals"], [])
        self.assertEqual(self.hit(ROOT+"replay", ok["record"])[1]["report"], ok["report"])
        log = self.sql("SELECT event FROM audit WHERE event LIKE 'twin-incorporate.%'")
        self.assertEqual(log, [("twin-incorporate."+digest(ok),)])
        self.assertNotIn("Capture-42", str(self.sql("SELECT * FROM audit")))

    def test_exact_trace_is_available_only_for_declared_supply(self):
        src = self.hit(ROOT+"examples/ridge")[1]
        exported = self.hit(ROOT+"trace", src["record"])[1]
        self.assertFalse(exported["operational_authority"])
        self.assertEqual(exported["basis"], src["report"]["head"])
        self.assertEqual(sha(exported["text"].encode("ascii")), exported["sha256"])
        rows = exported["text"].splitlines()
        self.assertIn("minute 0 20000 0 standby 420000000 0 91200000000 1600 0 0 0 0 0", rows)
        self.assertEqual(rows[-1], "total 0 0 0")
        unpowered = self.hit(ROOT+"examples/station")[1]["record"]
        self.hit(ROOT+"trace", unpowered, 422)

    def test_observed_asset_note_binds_review_without_upload(self):
        reader = connectors.directory()["readers"][0]
        src = bind(reader)
        src["file"] = encode(dict(reader["sample"], lane="observed-export")).decode()
        view = self.hit(ROOT+"mapping", src)[1]
        key = view["receipt"]["asset"]
        record = view["record"]
        item = dict(kind="index-image", asset=key, sha256="b"*64, media="image/png", width=300,
                    height=250, bytes=6012, reference="Training", confirmed=True,
                    captured_at=reader["sample"]["as_of"], uncertainty_ms=0)
        self.hit(ROOT+"actions", dict(record=record, action=dict(item, url="private")), 422,
                 HTTP_X_MOG_HEAD=record["head"])
        value = self.hit(ROOT+"actions", dict(record=record, action=item),
                         HTTP_X_MOG_HEAD=record["head"])[1]
        info, = value["report"]["inspections"]
        self.assertFalse(info["content_verified_by_server"])
        events = self.sql("SELECT event FROM audit WHERE event LIKE 'twin-recorded.%'")
        self.assertEqual(len(events), 1)
        self.assertNotIn("Training", str(events))
        self.assertNotIn("b"*64, str(events))
        ack = dict(kind="assess-image", job=info["id"], evidence=info["evidence"], sha256=info["sha256"],
                   decision="inconclusive", confirmed=True)
        marker = dict(cue="obscured-area", x=120, y=110, width=250, height=300, frame_sha256="e"*64)
        ack.update(marker=marker)
        held = self.hit(ROOT+"actions", dict(record=value["record"], action=dict(ack, marker=dict(marker, width=255))),
                        HTTP_IDEMPOTENCY_KEY="Other", HTTP_X_MOG_HEAD=value["record"]["head"])[1]
        self.assertEqual(held["report"]["audit"][-1]["outcome"], "marker-frame-mismatch")
        self.assertEqual(held["report"]["inspections"][0]["state"], "review-required")
        review = self.hit(ROOT+"actions", dict(record=value["record"], action=ack),
                          HTTP_IDEMPOTENCY_KEY="Review", HTTP_X_MOG_HEAD=value["record"]["head"])[1]
        assessed = review["report"]["inspections"][0]
        self.assertEqual(assessed["state"], "inconclusive")
        self.assertEqual(assessed["marker"], marker)
        self.assertEqual(assessed["assessment_sha256"],digest({k:v for k,v in assessed.items()
                                                              if k!="assessment_sha256"}))
        self.assertEqual(self.hit(ROOT+"replay", review["record"])[1], review)

    def test_dense_survey_roundtrip_within_the_existing_request_limit(self):
        from hardware import examples as bench

        for length in (18, 32):
            site = bench.empty()
            keys = [f"Equipment{i:0{length - 9}}" for i in range(100)]
            site["assets"] = [bench.asset(k, f"Equipment {i}", "transformer") for i, k in enumerate(keys)]
            site["links"] = [bench.link(keys[i], keys[j], "depends-on")
                             for i in range(3) for j in range(i+1, 100)][:240]
            doc = model.from_hardware(site)
            doc["survey"].update(origin=[127.775505, -37.5655, 3754.1234],
                                 positions={k: [i*1502-52000, i*811-8940, 231793] for i, k in enumerate(keys)})
            original = self.hit(ROOT+"replay", doc)[1]
            record = original["record"]
            full = self.hit(ROOT+"map", record)[1]
            points = self.hit(ROOT+"points", record)[1]
            self.assertEqual(len(full["features"]), 340)
            self.assertEqual(len(points["features"]), 100)
            self.assertEqual(points, dict(full, features=full["features"][:100]))
            self.assertEqual(len(encode(full)) > 96000, length == 32)
            self.hit(ROOT+"place", dict(record=record, map=encode(full).decode()), 413)
            compact = dict(record=record, map=encode(points).decode())
            self.assertLess(len(encode(compact)), service.MAX_BYTES)
            self.assertEqual(self.hit(ROOT+"place", compact)[1], original)
            self.hit(ROOT+"place", dict(compact, map=dict(points, site_sha256="c"*64)), 422)
            # Supplied lines are still validated. A truncated set must never replace the graph.
            partial = dict(points, features=[*points["features"], full["features"][-1]])
            self.hit(ROOT+"place", dict(compact, map=partial), 422)

    def test_3d_gis_attachment_reproducible_only_for_placed_survey(self):
        import base64
        from hardware.twin import model, tiles

        site = self.hit(ROOT+"examples/ridge")[1]["record"]["facility"]
        self.hit(ROOT+"tiles", site, 422)
        site["survey"]["origin"] = [0, 0, 0]
        scene = self.hit(ROOT+"tiles", site)[1]
        raw = base64.b64decode(scene["archive"], validate=True)
        self.assertEqual(scene["sha256"], sha(raw))
        self.assertEqual(raw, tiles.package(model.Facility(site)))
        self.assertFalse(scene["operational_authority"])

    def test_platform_binding_fails_closed_and_emits_no_source_manifest(self):
        pin = inventory.fingerprint()
        raw = encode(selfcheck.file_index(pin)).decode()
        for wrong in (None, "b"*64):
            self.hit(ROOT+"platform", dict(baseline=wrong, reference=raw), 422)
        self.hit(ROOT+"platform", dict(baseline=pin, reference='{"a":0,"a":0}'),422)
        reply = self.hit(ROOT+"platform", dict(baseline=pin, reference=raw))[1]
        self.assertEqual(reply["comparison"]["groups"]["renderer"]["matched"],4)
        self.assertNotIn("three.module.js", str(reply))
        self.assertNotIn("three.module.js", str(self.sql("SELECT * FROM audit")))

    def test_platform_checks_and_placement(self):
        expected = inventory.fingerprint()
        check = self.hit(ROOT+"platform", dict(baseline=expected))[1]
        self.assertEqual(check["holds"], [])
        self.assertIsNone(check["startup_match"])
        self.assertIsNone(check["process"])
        self.assertFalse(check["physical_host_verified"])
        self.assertEqual(check["code_sha256"], expected)
        self.assertIn("baseline-mismatch", self.hit(ROOT+"platform", dict(baseline="c"*64))[1]["holds"])
        self.hit(ROOT+"platform", dict(baseline="INVALID"), 422)
        r = self.hit(ROOT+"examples/warehouse")[1]["record"]
        v = self.hit(ROOT+"power", r)[1]
        self.assertEqual(len(v["comparisons"]), 6)
        loss = next(c for c in v["comparisons"] if c["case"] == "grid-loss")
        # A 27 kW panel for 15 minutes needs 6750 Wh. Two minutes of start
        # delay, one at 12 kW and twelve at 24 kW deliver 5000 Wh. The
        # available 1200 Wh of UPS energy delivers another 1140 Wh at 95%.
        self.assertEqual(loss["demand_w"], 27000)
        self.assertEqual(sum(r["generator_w"] for r in loss["rows"]), 5000 * 60)
        self.assertEqual(sum(r["ups_w"] for r in loss["rows"]), 1140 * 60)
        self.assertEqual(loss["unserved_wh"], 6750 - 5000 - 1140)
        self.assertEqual(loss["first_interruption"], {"STORE": 0, "BELT": 0})
        self.hit(ROOT+"map", r, 422)
        placed = deepcopy(r["facility"])
        placed["survey"]["origin"] = [0, 0, 0]
        features = self.hit(ROOT+"map", placed)[1]
        restored = self.hit(ROOT+"place", dict(record=r, map=encode(features).decode()))[1]
        self.assertEqual(restored["record"]["facility"], placed)
        self.hit(ROOT+"place", dict(record=r,map='{"type":0,"type":0}'), 422)
