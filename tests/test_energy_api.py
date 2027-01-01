"""No listener, no live identity. Real WSGI requests through the study transaction."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from pathlib import Path
import sqlite3
import tempfile
import unittest

from capacity import api as transfer, study as capacity
from energy import api, examples, model
from lfe.catalog import decode, encode
from review import readers

ORIGIN = "https://office.example.invalid"
GRANTS = {"author": ("north", "analyst"), "peer": ("north", "analyst"),
          "viewer": ("north", "reader"), "other": ("south", "analyst"),
          "advisor": ("north", "advisor")}
KEY = "independent-key-0001"


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "db.sqlite"
        self.now = examples.RECORDED + 1
        self.restart()
        self.user = "author"
        self.sessions = {}
        self.login()
        self.request = examples.example("home")

    def restart(self, limit=256):
        self.app = api.Application(self.db, ORIGIN, GRANTS, lambda: self.now, case_limit=limit)

    def sql(self, query, parameters=()):
        with closing(sqlite3.connect(self.db)) as db, db:
            return db.execute(query, parameters).fetchall()

    def hit(self, path, data=None, expected=200, key=KEY, **overrides):
        body = b"" if data is None else data if type(data) is bytes else encode(data)
        cookie, csrf = self.sessions.get(self.user, ("", ""))
        env = dict(PATH_INFO=path, REQUEST_METHOD="POST" if data is not None else "GET",
                   HTTP_HOST=ORIGIN[8:], HTTP_ORIGIN=ORIGIN, REMOTE_USER=self.user,
                   CONTENT_TYPE="application/json", CONTENT_LENGTH=str(len(body)),
                   HTTP_IDEMPOTENCY_KEY=key, HTTP_COOKIE=cookie, HTTP_X_CSRF_TOKEN=csrf)
        env.update({"wsgi.input": BytesIO(body), "wsgi.url_scheme": "https",
                    "mog.initiator": "author"})
        env.update(overrides)
        response = []
        raw, = self.app(env, lambda status, headers: response.extend([int(status[:3]), dict(headers)]))
        status, headers = response
        if expected is not None:
            self.assertEqual(expected, status, str(raw[:150]))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        result = decode(raw) if headers["Content-Type"].startswith("application/json") else raw
        return status, result, headers

    def login(self, name="author"):
        self.user = name
        _, obj, headers = self.hit("/v1/session", {}, 201)
        self.sessions[name] = (headers["Set-Cookie"].split(";")[0], obj["csrf"])
        return obj

    def create(self):
        saved = self.hit(api.CASES, self.request, 201)[1]
        return api.CASES + "/" + saved["id"], saved

    def test_two_people_recovery_and_exports(self):
        url, result = self.create()
        data = dict(head=result["brief"]["head"], action="propose", reason="retain-for-study")
        key = KEY + "note"
        one = self.hit(url + "/reviews", data, 201, key)[1]
        self.assertTrue(one["brief"]["response_pending"])
        self.assertEqual(self.hit(url + "/reviews", data, 200, key)[1], one)
        self.hit(url + "/reviews", dict(data, reason="dismiss"), 409, key)
        self.hit(url + "/reviews", data, 409, key + "new")
        response = dict(head=one["brief"]["head"], action="respond", reason="challenge")
        self.hit(url + "/reviews", response, 422, key + "response")
        self.login("peer")
        two = self.hit(url + "/reviews", response, 201)[1]
        self.assertFalse(two["brief"]["response_pending"])
        self.assertFalse(two["brief"]["engineering_signoff"])
        self.restart()
        self.assertEqual(self.hit(url)[1]["package"], two["package"])
        self.hit(url + "/export", expected=409, HTTP_X_MOG_HEAD=one["brief"]["head"])
        packet = self.hit(url + "/export", HTTP_X_MOG_HEAD=two["brief"]["head"])[1]
        self.assertEqual(readers.recover(encode(packet), two["acknowledged_head"]), two["package"])
        events = self.hit(url + "/events")[1]
        self.assertEqual(len(events), 3)
        self.assertEqual(events[-1]["id"], two["acknowledged_head"])
        lineage = self.hit(url + "/lineage", HTTP_X_MOG_HEAD=two["brief"]["head"])[1]
        self.assertEqual(len(lineage), 6)
        self.assertEqual(lineage[-1]["outputs"][0]["name"], "revision/" + events[-1]["id"])
        self.hit(url + "/lineage", expected=409, HTTP_X_MOG_HEAD=one["brief"]["head"])
        self.assertNotIn(b"author\x22", encode(events))
        csv = self.hit(url + "/intervals.csv")[1]
        self.assertTrue(csv.startswith(b"utc_start,minutes,requested_w"))
        self.assertEqual(len(csv.splitlines()), 9)
        self.assertEqual(self.sql("SELECT count(*) FROM energy_revisions"), [(3,)])

    def test_tenant_role_and_delegation(self):
        url, saved = self.create()
        self.assertTrue(self.login("viewer")["energy"])
        brief = self.hit(url + "/brief")[1]
        self.assertEqual(brief, saved["brief"])
        self.assertNotIn("package", brief)
        for suffix in ("", "/export", "/events", "/lineage", "/intervals.csv"):
            self.hit(url + suffix, expected=403)
        self.hit(api.CASES, self.request, 403)
        self.hit(url + "/reviews", {}, 403)
        self.login("other")
        self.assertEqual(self.hit(api.CASES)[1]["cases"], [])
        for suffix in ("", "/export", "/brief", "/events", "/lineage", "/intervals.csv"):
            self.hit(url + suffix, expected=404)
        self.hit(url + "/reviews", dict(head="x", action="note", reason="assumptions"), 404)
        self.assertFalse(self.login("advisor")["energy"])
        self.hit(api.CASES, expected=403)
        self.hit(api.CASES, self.request, 403)
        self.hit(url + "/reviews", {}, 403)

    def test_bounded_trusted_origin_and_csrf(self):
        self.hit(api.CASES, self.request, 403, HTTP_ORIGIN="https://other.example.invalid")
        self.hit(api.CASES, self.request, 403, HTTP_X_CSRF_TOKEN="bad")
        self.hit(api.CASES, self.request, 401, HTTP_COOKIE="", HTTP_X_USER="author")
        self.hit(api.CASES, self.request, 400, key="")
        self.hit(api.CASES, b" " * (model.MAX_INPUT + 1), 413)
        self.hit(api.CASES, b'{"mode":"synthetic","mode":"live"}', 422)
        self.hit(api.CASES, dict(self.request, tenant="south"), 422)
        self.hit("/v1/studies", self.request, 413)
        self.assertEqual(self.sql("SELECT count(*) FROM energy_cases"), [(0,)])
        self.app.replace_grant("author")
        self.hit(api.CASES, expected=401)

    def test_concurrent_idempotent_write_and_quota(self):
        self.restart(limit=1)
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda _: self.hit(api.CASES, self.request, None), range(2)))
        self.assertEqual(sorted(p[0] for p in replies), [200, 201])
        self.assertEqual(replies[0][1], replies[1][1])
        self.hit(api.CASES, dict(self.request, name="changed"), 409)
        self.hit(api.CASES, self.request, 409, KEY + "again")
        self.assertEqual(len(self.hit(api.CASES)[1]["cases"]), 1)
        self.login("other")
        self.create()

    def test_expired_and_withdrawn_do_not_erase_original(self):
        self.request["sources"][0]["expires"] = self.now + 3
        url, initial = self.create()
        self.now += 3
        self.assertEqual(self.hit(url)[1]["brief"]["current_holds"], [["inventory", "stale"]])
        data = dict(head=initial["brief"]["head"], action="propose", reason="retain-for-study")
        self.hit(url + "/reviews", data, 422, KEY + "a")
        data.update(action="withdraw", reason="prices")
        changed = self.hit(url + "/reviews", data, 201, KEY + "b")[1]
        self.assertEqual(changed["package"]["artifact"], initial["package"]["artifact"])
        self.assertIn(["prices", "withdrawn"], changed["brief"]["current_holds"])
        self.assertEqual(changed["brief"]["at_capture"], [])

    def test_abort_audit_and_outbox_rolls_back(self):
        for name, target in (("fail_audit", "audit"), ("fail_event", "energy_revisions")):
            self.sql(f"CREATE TRIGGER {name} BEFORE INSERT ON {target} "
                     "BEGIN SELECT RAISE(ABORT,'fixture'); END")
            self.hit(api.CASES, self.request, 503)
            self.sql("DROP TRIGGER " + name)
            for table in ("energy_cases", "energy_revisions"):
                self.assertEqual(self.sql("SELECT count(*) FROM " + table), [(0,)])
        self.create()

    def test_audit_corruption_blocks_read_and_duplicate(self):
        url, _ = self.create()
        self.sql("DELETE FROM audit WHERE event='energy-captured'")
        self.hit(url, expected=409)
        self.hit(api.CASES, self.request, 409)

    def test_corrupted_notification_blocks_export(self):
        url, _ = self.create()
        self.sql("UPDATE energy_revisions SET notification=x'7b7d'")
        self.hit(url + "/export", expected=409)

    def test_corrupted_artifact_and_unsupported_schema(self):
        url, _ = self.create()
        self.sql("UPDATE energy_cases SET artifact=x'7b7d'")
        self.hit(url + "/brief", expected=409)
        self.sql("UPDATE energy_schema SET version=99")
        with self.assertRaises(ValueError):
            self.restart()
        self.assertEqual(self.sql("SELECT version FROM energy_schema"), [(99,)])

    def test_admission_clock_and_legacy_compatibility(self):
        values = self.hit(api.PREFIX + "examples")[1]
        self.assertEqual(self.request, values["examples"]["home"])
        times = self.hit(api.PREFIX + "calendar", dict(time=self.request["time"], count=8))[1]
        self.assertEqual(times["periods"][0]["utc_start"], self.request["periods"][0]["utc_start"])
        self.assertEqual(self.hit(api.PREFIX + "validate", self.request)[1]["request"], self.request)
        self.hit(api.PREFIX + "calendar", dict(time=self.request["time"], count=9999), 422)
        self.hit("/v1/studies", capacity.defaults("constrained"), 201)
        self.app = transfer.Application(self.db, ORIGIN, GRANTS, lambda: self.now)
        self.hit(api.CASES, expected=404)
        self.assertNotIn("energy", self.login())
        self.restart()
        self.assertEqual(len(self.hit("/v1/studies")[1]["studies"]), 1)

    def test_saved_missing_data_has_no_csv(self):
        self.request["periods"][2]["import_per_mwh"] = None
        url, value = self.create()
        self.assertEqual(value["package"]["artifact"]["status"], "missing-data")
        self.assertIn(["prices", "missing-data"], value["brief"]["current_holds"])
        self.hit(url + "/intervals.csv", expected=422)
        change = dict(action="propose", reason="retain-for-study", head=value["brief"]["head"])
        self.hit(url + "/reviews", change, 422, KEY + "hold")

    def test_backup_restore_checks_receipt_and_retires_sessions(self):
        from energy import recovery
        url, saved = self.create()
        self.hit("/v1/studies", capacity.defaults("constrained"), 201)
        head = saved["brief"]["head"]
        reply = self.hit(url + "/reviews", dict(head=head, action="note", reason="limitations"),
                         201, KEY + "note")[1]
        backup = self.db.parent / "archive.db"
        clean = self.db.parent / "restored.db"
        old = self.db.read_bytes()
        receipt = recovery.copy(self.db, backup)
        self.assertEqual(self.db.read_bytes(), old)
        self.assertEqual((receipt["case_count"], receipt["study_count"], receipt["revision_count"]),
                         (1, 1, 2))
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            recovery.copy(backup, clean, receipt="1" * 64)
        self.assertFalse(clean.exists())
        self.assertEqual(receipt, recovery.copy(backup, clean, receipt=receipt["sha256"]))
        with self.assertRaises(ValueError):
            recovery.copy(backup, clean, receipt=receipt["sha256"])
        self.db = clean
        self.restart()
        self.hit(url, expected=401)
        self.login()
        self.assertEqual(self.hit(url)[1]["package"], reply["package"])

    def test_backup_refuses_corruption_and_leftover_files(self):
        from energy import recovery
        self.create()
        copy = self.db.parent / "copy"
        sidecar = self.db.parent / "copy-wal"
        sidecar.write_bytes(b"leftover")
        with self.assertRaises(ValueError):
            recovery.copy(self.db, copy)
        self.assertEqual(sidecar.read_bytes(), b"leftover")
        self.sql("UPDATE energy_revisions SET head='inconsistent'")
        dest = self.db.parent / "separate"
        from capacity.store import Deny
        with self.assertRaises(Deny):
            recovery.copy(self.db, dest)
        self.assertFalse(dest.exists())

    def economic(self):
        """A feasible user-supplied candidate. The web host never imports HiGHS."""
        from energy import optimization
        from review import core
        url, saved = self.create()
        baseline = saved["package"]["artifact"]
        steps = baseline["selected"]["intervals"]
        moves = [dict(charge_w=[s["charge_w"] for s in step["storage"]],
                      discharge_w=[s["discharge_w"] for s in step["storage"]],
                      solar_sale_w=sum(a["export_w"] for a in step["solar"])) for step in steps]
        candidate = optimization.assessment(baseline, moves)
        headers = dict(HTTP_X_MOG_RECEIPT=core.digest(candidate),
                       HTTP_X_MOG_HEAD=saved["brief"]["head"])
        return url, saved, candidate, headers

    def test_candidate_replayed_and_audited_without_overwriting_a_study(self):
        url, original, candidate, headers = self.economic()
        verified = self.hit(url + "/economic-check", candidate, **headers)[1]
        self.assertEqual(verified["delta_cost_micro"], 0)
        self.assertEqual(verified["head"], original["brief"]["head"])
        self.assertEqual(verified["exposure"], original["package"]["artifact"]["exposure"])
        self.assertEqual(verified["intervals"], candidate["intervals"])
        self.assertFalse(verified["execution_attested"] or verified["optimality_verified"])
        self.assertEqual(self.hit(url)[1]["package"], original["package"])
        self.assertEqual(self.sql("SELECT event,study_id FROM audit WHERE event LIKE 'energy-economic.%'"),
                         [("energy-economic." + headers["HTTP_X_MOG_RECEIPT"], original["id"])])

    def test_candidate_refuses_forged_cost_stale_head_missing_inputs_and_wrong_study(self):
        from review import core
        url, saved, candidate, headers = self.economic()
        path = url + "/economic-check"
        self.hit(path, candidate, 409)
        self.hit(path, candidate, 422, HTTP_X_MOG_HEAD=headers["HTTP_X_MOG_HEAD"])
        self.hit(path, b" " * (api.MAX_CHECK + 1), 413, **headers)
        for altered in (dict(candidate, delta_cost_micro=-100), dict(candidate, decisions=None),
                        dict(candidate, original_sha256="a"*64), dict(candidate, as_of=self.now+1)):
            with self.subTest(report=core.digest(altered)):
                self.hit(path, altered, 422, HTTP_X_MOG_HEAD=headers["HTTP_X_MOG_HEAD"],
                         HTTP_X_MOG_RECEIPT=core.digest(altered))
        self.assertEqual(self.sql("SELECT event FROM audit WHERE event LIKE 'energy-economic.%'"), [])
        change = dict(action="withdraw", reason="profiles", head=saved["brief"]["head"])
        new = self.hit(url + "/reviews", change, 201, KEY + "next")[1]
        self.hit(path, candidate, 409, **headers)
        headers["HTTP_X_MOG_HEAD"] = new["brief"]["head"]
        self.hit(path, candidate, 422, **headers)

    def test_candidate_requires_human_analyst_csrf_tenant_and_fresh_sources(self):
        self.request["sources"][0]["expires"] = self.now + 10
        url, _, candidate, headers = self.economic()
        path = url + "/economic-check"
        self.hit(path, candidate, 403, HTTP_X_CSRF_TOKEN="wrong", **headers)
        for name, status in (("viewer", 403), ("advisor", 403), ("other", 404)):
            self.login(name)
            self.hit(path, candidate, status, **headers)
        self.user = "author"
        self.now += 10
        self.assertEqual(self.hit(path, candidate, 422, **headers)[1]["error"], "evidence-held")

    def test_ac_checks_rebuild_boundaries_and_preserve_history(self):
        from energy import feeder
        from contingency import study as ac
        from review import core
        self.request = examples.example("compute")
        url, saved = self.create()
        original = saved["package"]["artifact"]
        value = feeder.verify(original, solver=lambda grid, plan: ac.reference(grid))
        path = url + "/ac-check"
        headers = dict(HTTP_X_MOG_HEAD=saved["brief"]["head"], HTTP_X_MOG_RECEIPT=core.digest(value))
        checked = self.hit(path, value, **headers)[1]
        self.assertEqual((checked["checked"], checked["flagged"]), (18, 3))
        self.assertFalse(checked["engineering_signoff"] or checked["execution_attested"])
        self.assertEqual(checked["head"], headers["HTTP_X_MOG_HEAD"])
        self.assertEqual(self.hit(url)[1]["package"], saved["package"])
        self.hit(path, value, 409)
        self.hit(path, value, 403, HTTP_X_CSRF_TOKEN="wrong", **headers)
        original_receipt = core.digest(value)
        value["measurements"][0]["values"]["31"]["p_from"] *= -1
        headers["HTTP_X_MOG_RECEIPT"] = core.digest(value)
        self.hit(path, value, 422, **headers)
        self.assertEqual(self.sql("SELECT event FROM audit WHERE event LIKE 'energy-ac.%'"),
                         [("energy-ac." + original_receipt,)])
        self.login("viewer")
        self.hit(path, value, 403, **headers)
        self.login("other")
        self.hit(path, value, 404, **headers)

    def test_schema_and_usage_are_tenant_local(self):
        from energy import schema
        schema_url = api.PREFIX + "schema"
        self.assertEqual(self.hit(schema_url)[1], schema.request())
        self.assertTrue(schema.request()["$schema"].endswith("2020-12/schema"))
        self.assertFalse(schema.request()["additionalProperties"])
        self.assertEqual(self.hit(api.CASES)[1]["usage"]["cases"], 0)
        _, saved = self.create()
        usage = self.hit(api.CASES)[1]["usage"]
        self.assertEqual((usage["cases"], usage["revisions"], usage["case_limit"]), (1, 1, 256))
        self.assertEqual(usage["artifact_bytes"], len(encode(saved["package"]["artifact"])))
        self.login("other")
        self.assertEqual(self.hit(api.CASES)[1]["usage"]["artifact_bytes"], 0)
        self.login("viewer")
        self.assertIsNone(self.hit(api.CASES)[1]["usage"])
        self.hit(schema_url, expected=403)

    def test_dedicated_directory_preserves_unknown_schema_links_and_sessions(self):
        self.create()
        link = self.db.parent / "linked"
        link.symlink_to(self.db)
        with self.assertRaisesRegex(ValueError, "workspace-link"):
            api.Application(link, ORIGIN, GRANTS)
        shared = self.db.parent / "shared"
        shared.mkdir()
        shared.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "workspace-directory"):
            api.Application(shared / "unsafe.db", ORIGIN, GRANTS)
        self.assertEqual(list(shared.iterdir()), [])
        self.sql("CREATE TABLE unrelated (key INTEGER)")
        prior = self.db.read_bytes()
        with self.assertRaisesRegex(ValueError, "schema-mismatch"):
            api.Application(self.db, ORIGIN, {})
        self.assertEqual(prior, self.db.read_bytes())
        self.assertEqual(self.sql("SELECT count(*) FROM sessions"), [(1,)])

    def test_adding_extension_to_a_recognized_transfer_workspace(self):
        self.db = self.db.parent / "legacy.db"
        self.app = transfer.Application(self.db, ORIGIN, GRANTS, lambda: self.now)
        self.login()
        old = self.hit("/v1/studies", capacity.defaults("constrained"), 201)[1]
        self.restart()
        self.create()
        self.assertEqual(self.hit("/v1/studies/" + old["id"])[1], old)

    def test_saved_case_differences_and_current_heads(self):
        from energy import alternatives
        from review.core import digest
        url, reference = self.create()
        self.request["policy"]["mode"] = "islanded"
        candidate = self.hit(api.CASES, self.request, 201, KEY + "new")[1]
        path = api.CASES + "/" + candidate["id"] + "/compare"
        body = dict(head=candidate["brief"]["head"], reference_id=reference["id"],
                    reference_head=reference["brief"]["head"])
        value = self.hit(path, body)[1]
        self.assertEqual(value["comparison"], alternatives.compare(
            reference["package"], candidate["package"], self.now))
        self.assertEqual(value["receipt"], digest(value["comparison"]))
        # This particular eight-hour island has enough solar and opening energy.
        self.assertTrue(value["comparison"]["same_load_service"])
        self.assertEqual(value["comparison"]["candidate"]["summary"]["energy_w_min"]["import"], 0)
        self.assertEqual(value["comparison"]["changed_request_sections"], ["policy"])
        events = ("energy-reference." + value["receipt"], "energy-candidate." + value["receipt"])
        self.assertEqual(self.sql("SELECT study_id FROM audit WHERE event IN (?,?) ORDER BY seq", events),
                         [(reference["id"],), (candidate["id"],)])
        self.hit(path, dict(body, head="0" * 64), 409)
        self.hit(path, dict(body, reference_id=candidate["id"]), 422)
        self.hit(path, body, 403, HTTP_X_CSRF_TOKEN="")
        self.login("viewer")
        self.hit(path, body, 403)
        self.login("peer")
        note = dict(action="withdraw", reason="prices", head=body["reference_head"])
        updated = self.hit(url + "/reviews", note, 201)[1]
        self.hit(path, body, 409)
        self.hit(path, dict(body, reference_head=updated["brief"]["head"]), 422)
        self.login("other")
        local = self.create()[1]
        self.hit(path, body, 404)
        self.hit(api.CASES + "/" + local["id"] + "/compare",
                 dict(body, head=local["brief"]["head"]), 404)

    def test_paginated_history_at_shared_timestamp(self):
        self.request["assets"] = self.request["assets"][:1]
        ids = [self.hit(api.CASES, self.request, 201, KEY + str(i))[1]["id"] for i in range(22)]
        page = self.hit(api.CASES)[1]
        self.assertEqual(page["before"], ids[2])
        self.assertEqual(len(page["cases"]), 20)
        path = api.CASES + "/before/" + page["before"]
        self.hit(api.CASES, self.request, 201, KEY + "later")
        more = self.hit(path)[1]
        self.assertIsNone(more["before"])
        self.assertEqual([x["id"] for x in page["cases"] + more["cases"]], ids[::-1])
        self.login("viewer")
        self.assertEqual(self.hit(path)[1]["cases"], more["cases"])
        self.login("other")
        self.hit(path, expected=404)

    def test_planning_mount_and_transfer_share_security_boundaries(self):
        # Origin, scheme, method and body handling must remain consistent at both mounts.
        for url in (api.CASES, "/v1/studies", "/energy.js", "/app.js"):
            self.hit(url, expected=403, HTTP_HOST="unknown.example.invalid")
            self.hit(url, expected=403, **{"wsgi.url_scheme": "http"})
            self.hit(url, expected=403, QUERY_STRING="extra=1")
            self.hit(url, expected=403, HTTP_ORIGIN="https://other.example.invalid")
            self.hit(url, expected=405, REQUEST_METHOD="DELETE")
        for url, data in ((api.CASES, self.request), (api.PREFIX + "validate", self.request),
                          (api.PREFIX + "calendar", {}), ("/v1/studies", {})):
            self.hit(url, data, 403, HTTP_ORIGIN=None)
            self.hit(url, data, 415, CONTENT_TYPE="text/plain")
            self.hit(url, data, 415, HTTP_TRANSFER_ENCODING="chunked")
            self.hit(url, data, 400, CONTENT_LENGTH=str(len(encode(data)) + 1))
        self.hit("/energy", {}, 405)
        self.hit("/energy.js", expected=200, REMOTE_USER=None)
        self.hit(api.CASES, expected=401, REMOTE_USER=None)
        self.assertEqual(self.hit(api.CASES)[1]["cases"], [])
        self.hit("/v1/logout", {})
        self.hit(api.CASES, expected=401)
        self.hit("/v1/studies", expected=401)

    def test_packet_retains_both_reports_and_the_original_review(self):
        from contingency import study as ac
        from energy import evidence, feeder, storage
        from review import core
        self.request = examples.example("compute")
        url, saved, candidate, headers = self.economic()
        base = saved["package"]["artifact"]
        measured = feeder.verify(base, solver=lambda grid, plan: ac.reference(grid))
        payload = {key: dict(content=encode(v).decode() + "\n", receipt=core.digest(v))
                   for key, v in (("economic", candidate), ("ac", measured))}
        proposal = dict(head=saved["brief"]["head"], action="propose", reason="request-evidence")
        active = self.hit(url + "/reviews", proposal, 201, KEY + "1")[1]
        self.login("peer")
        response = dict(head=active["brief"]["head"], action="respond", reason="challenge")
        reviewed = self.hit(url + "/reviews", response, 201, KEY + "2")[1]
        self.hit(url + "/packet", payload, 409, **headers)
        head = reviewed["brief"]["head"]
        _, bundle, meta = self.hit(url + "/packet", payload, HTTP_X_MOG_HEAD=head)
        self.assertIn("-packet.json", meta["Content-Disposition"])
        artifact, packet_head = bundle["artifact"], bundle["case"]["head"]
        self.assertEqual(artifact["revision"], evidence.REVISION)
        self.assertEqual(artifact["original"], reviewed["package"])
        self.assertEqual(artifact["original_head"], head)
        self.assertEqual(artifact["checks"]["economic"]["report"], candidate)
        self.assertEqual(artifact["checks"]["ac"]["report"], measured)
        self.assertEqual(bundle["case"]["base"]["actor"], storage.person("north", "peer"))
        self.assertEqual(readers.recover(encode(bundle), packet_head), bundle)
        f = artifact["findings"]
        self.assertEqual((f["original_notes"], f["original_challenges"]), (2, 1))
        self.assertEqual((f["original_ac_checked"], f["original_ac_flagged"]), (18, 3))
        self.assertEqual((f["candidate_screen_checked"], f["delta_cost_micro"]), (18, 0))
        self.assertFalse(any(artifact[k] for k in ("optimality_verified", "execution_attested",
                                                   "engineering_signoff", "operational_authority")))
        self.assertEqual(self.sql("SELECT event, study_id FROM audit WHERE event LIKE 'energy-packet.%'"),
                         [("energy-packet." + packet_head, saved["id"])])
        self.assertEqual(self.hit(url)[1]["package"], reviewed["package"])
        self.assertEqual(self.sql("SELECT count(*) FROM energy_revisions"), [(3,)])

    def test_packet_is_scoped_and_withheld_on_expiry_or_withdrawal(self):
        self.request["sources"][0]["expires"] = self.now + 10
        url, saved, record, headers = self.economic()
        target = url + "/packet"
        request = dict(economic=dict(content=encode(record).decode(), receipt=headers["HTTP_X_MOG_RECEIPT"]))
        headers = dict(HTTP_X_MOG_HEAD=saved["brief"]["head"])
        self.hit(target, request, 409)
        self.hit(target, request, 403, HTTP_X_CSRF_TOKEN="", **headers)
        for who, status in (("viewer", 403), ("advisor", 403), ("other", 404)):
            self.login(who)
            self.hit(target, request, status, **headers)
        self.user = "author"
        self.now += 10
        self.assertEqual(self.hit(target, request, 422, **headers)[1]["error"], "evidence-held")
        self.request["sources"][0]["expires"] += 100
        another = self.hit(api.CASES, self.request, 201, KEY + "new")[1]
        second = api.CASES + "/" + another["id"]
        self.hit(second + "/packet", request, 422, HTTP_X_MOG_HEAD=another["brief"]["head"])
        change = dict(head=another["brief"]["head"], action="withdraw", reason="inventory")
        newer = self.hit(second + "/reviews", change, 201, KEY + "remove")[1]
        self.assertEqual(self.hit(second + "/packet", request, 422,
                         HTTP_X_MOG_HEAD=newer["brief"]["head"])[1]["error"], "evidence-held")
        self.assertEqual(self.sql("SELECT count(*) FROM audit WHERE event LIKE 'energy-packet.%'"), [(0,)])

    def test_packet_requires_matching_bounded_files_and_atomic_audit(self):
        from energy import evidence
        from review.core import digest
        url, saved, candidate, headers = self.economic()
        path = url + "/packet"
        headers = dict(HTTP_X_MOG_HEAD=saved["brief"]["head"])
        altered = dict(candidate, delta_cost_micro=-1)
        file = dict(content=encode(candidate).decode(), receipt=digest(candidate))
        self.hit(path, b" " * (evidence.MAX_BODY + 1), 413, **headers)
        for obj in (None, {}, [], dict(other=file), dict(ac=file), dict(economic=[]),
                    dict(economic=dict(file, content=None)), dict(economic=dict(file, receipt="0"*64)),
                    dict(economic=dict(file, content=" " * (evidence.MAX_FILE + 1))),
                    dict(economic=dict(content=encode(altered).decode(), receipt=digest(altered))),
                    dict(economic=file, ac=dict(content='{"p":1,"p":2}', receipt="0"*64))):
            self.hit(path, encode(obj), 422, **headers)
        self.sql("CREATE TRIGGER fail_packet BEFORE INSERT ON audit WHEN new.event LIKE "
                 "'energy-packet.%' BEGIN SELECT RAISE(ABORT,'fixture'); END")
        self.hit(path, dict(economic=file), 503, **headers)
        self.sql("DROP TRIGGER fail_packet")
        self.assertEqual(self.sql("SELECT count(*) FROM audit WHERE event LIKE 'energy-packet.%'"), [(0,)])
        # The escaped transport may exceed the usual five-digit Content-Length.
        padded = b" " * 100_000 + encode(dict(economic=file))
        bundle = self.hit(path, padded, **headers)[1]
        self.assertEqual(bundle["artifact"]["checks"]["economic"]["report"], candidate)
        self.assertEqual(self.hit(url)[1], {k: saved[k] for k in saved if k != "acknowledged_head"})
