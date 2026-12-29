"""Black-box arithmetic and WSGI tests. No socket or infrastructure required."""
import csv
import io
import itertools
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import unittest

from capacity import api, store, study

ORIGIN = "https://study.example.invalid"
GRANTS = {"sam": ("a", "analyst"), "lou": ("a", "reader"), "lee": ("b", "analyst"),
          "tool": ("a", "advisor")}
KEY = "one-request-0001"
PATH = "/v1/studies"


class Calculations(unittest.TestCase):
    def test_independent_cuts(self):
        # Enumerate every source-side partition of the 3 buses instead of finding flows.
        for name, demand, reserve in itertools.product(study.SCENARIOS, (0, 1, 25000, 100000),
                                                       (0, 4000, 5999, 6000)):
            req = dict(study.defaults(name), district_kw=demand, reserve_kwh=reserve)
            result = study.calculate(req)["result"]
            g1, g2, tx, dx = study.SCENARIOS[name]
            minimum = min((not plant)*g1 + (not j)*g2 + (not d)*(6000-reserve) +
                          (plant and not j)*tx + (j and not d)*dx + j*7000 + d*demand
                          for plant, j, d in itertools.product((0, 1), repeat=3))
            self.assertEqual(minimum, result["deliverable_upper_kw"])
            self.assertEqual(minimum, sum(x["capacity_kw"] for x in result["minimum_cut"]))
            self.assertEqual(result["shortfall_lower_kw"], result["supply_gap_kw"] +
                             result["transfer_gap_kw"])
            self.assertEqual(7000 + demand - minimum, result["shortfall_lower_kw"])

    def test_reverse_residual_and_parallel(self):
        # First augmentation A -> X must be revised so B can reach X.
        arcs = [(str(i), a, b, 1) for i, (a, b) in enumerate(
            ["+A", "+B", "AX", "AY", "BX", "X-", "Y-", "+C", "+C", "C-", "C-"])]
        self.assertEqual(study.bound(arcs)[0], 4)

    def test_three_distinct_constraints(self):
        for name, pair in [("constrained", (0, 2000)), ("headroom", (0, 0)),
                           ("low-supply", (12000, 0))]:
            r = study.calculate(study.defaults(name))
            self.assertEqual((r["result"]["supply_gap_kw"], r["result"]["transfer_gap_kw"]), pair)
            self.assertFalse(r["operational_authority"] or r["native_import_verified"] or r["telemetry"])

    def test_invalid_requests(self):
        for change in ({"scenario": []}, {"template_sha256": "stale"}, {"reserve_kwh": 6001},
                       {"reserve_kwh": -1}, {"district_kw": 2.5}, {"district_kw": False},
                       {"district_kw": 100001}, {"tenant": "other"}, {"units": "MW"}):
            with self.assertRaises(study.Invalid):
                study.calculate(dict(study.defaults("headroom"), **change))

    def test_csv_replays_before_export(self):
        report = study.calculate(study.defaults("constrained"))
        for key, expected in (("demand_kw", "32000"), ("deliverable_upper_kw", "30000"),
                              ("shortfall_lower_kw", "2000")):
            rows = list(csv.reader(io.StringIO(study.flex_csv(report, key).decode())))
            self.assertEqual(rows, [["event_start", "event_value"], ["2030-01-15T17:00:00Z", expected]])
        report["result"]["shortfall_lower_kw"] = 0
        with self.assertRaises(study.Invalid):
            study.flex_csv(report, "shortfall_lower_kw")


class Web(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "demo.db"
        self.now = 50000
        self.grants = GRANTS.copy()
        self.app = api.Application(self.db, ORIGIN, self.grants, lambda: self.now)
        self.data = study.defaults("constrained")
        self.cookie = self.csrf = ""
        self.login()

    def sql(self, sql):
        db = sqlite3.connect(self.db)
        try:
            with db:
                return db.execute(sql).fetchall()
        finally:
            db.close()

    def hit(self, path=PATH, data=None, expected=200, actor="sam", **extra):
        reply = []
        raw = data if isinstance(data, bytes) else b"" if data is None else study.encoded(data)
        env = dict(REQUEST_METHOD="GET" if data is None else "POST", PATH_INFO=path,
                   REMOTE_USER=actor, HTTP_HOST=ORIGIN[8:], HTTP_ORIGIN=ORIGIN,
                   CONTENT_TYPE="application/json", CONTENT_LENGTH=str(len(raw)),
                   HTTP_IDEMPOTENCY_KEY=KEY, HTTP_COOKIE=self.cookie, HTTP_X_CSRF_TOKEN=self.csrf)
        env.update({"wsgi.url_scheme": "https", "wsgi.input": io.BytesIO(raw)})
        env.update(extra)
        value, = self.app(env, lambda code, headers: reply.extend([int(code[:3]), dict(headers)]))
        code, headers = reply
        self.assertEqual(headers["Cache-Control"], "no-store")
        if expected:
            self.assertEqual(code, expected, str(value[:160]))
        if headers["Content-Type"].startswith("application/json"):
            value = json.loads(value)
        return code, value, headers

    def login(self, actor="sam", **kw):
        _, data, headers = self.hit("/v1/session", {}, 201, actor=actor, **kw)
        for flag in ("__Host-mog=", "Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(flag, headers["Set-Cookie"])
        self.cookie = headers["Set-Cookie"].split(";")[0]
        self.csrf = data["csrf"]

    def test_create_replay_restart_export_and_conflict(self):
        _, saved, _ = self.hit(data=self.data, expected=201)
        self.app = api.Application(self.db, ORIGIN, self.grants, lambda: self.now)
        self.assertEqual(self.hit(data=self.data)[1], saved)
        self.hit(data=dict(self.data, district_kw=2), expected=409)
        path = PATH + "/" + saved["id"]
        self.assertEqual(self.hit(path)[1], saved)
        self.assertEqual(self.hit(path + "/shortfall_lower_kw.csv")[1],
                         b"event_start,event_value\r\n2030-01-15T17:00:00Z,2000\r\n")
        self.assertEqual(self.sql("SELECT count(*) FROM outbox"), [(1,)])
        self.assertEqual(self.sql("SELECT event FROM audit WHERE event LIKE 'study-%'"),
                         [("study-saved",), ("study-replayed",), ("study-read",)])

    def test_reader_and_site_isolation(self):
        rid = self.hit(data=self.data, expected=201)[1]["id"]
        self.hit(actor="lou", expected=401)
        self.login("lou")
        self.hit(PATH + "/" + rid, actor="lou")
        self.hit(data=self.data, actor="lou", expected=403)
        self.login("lee")
        self.assertEqual(self.hit(actor="lee")[1], {"studies": []})
        self.hit(PATH + "/" + rid, actor="lee", expected=404)
        self.hit(PATH + "/" + rid + "/demand_kw.csv", actor="lee", expected=404)
        self.hit(data=self.data, actor="lee", expected=201)

    def test_delegation(self):
        ctx = {"actor": "tool", "mog.initiator": "sam"}
        self.hit("/v1/session", {}, 403, actor="tool", HTTP_MOG_INITIATOR="sam")
        self.hit("/v1/session", {}, 403, actor="tool", **{"mog.initiator": "lee"})
        self.login(**ctx)
        reply = self.hit(data=self.data, expected=201, **ctx)[1]
        self.assertEqual(reply["origin"], "proposal")
        self.assertEqual(reply["report"], study.calculate(self.data))
        self.hit(expected=403, **ctx)
        self.assertEqual(self.sql("SELECT actor,initiator FROM audit WHERE event='proposal-saved'"),
                         [("tool", "sam")])
        self.app.replace_grant("sam")
        self.hit(data=self.data, expected=403, **ctx)

    def test_untrusted_identity_and_csrf(self):
        self.hit(actor="", expected=401, HTTP_REMOTE_USER="sam")
        self.hit(data=self.data, HTTP_ORIGIN="https://else.invalid", expected=403)
        self.hit(data=self.data, HTTP_HOST="else.invalid", expected=403)
        self.hit(data=self.data, HTTP_X_CSRF_TOKEN="missing", expected=403)
        self.hit(HTTP_COOKIE=self.cookie + "; " + self.cookie, expected=401)
        self.hit(data=self.data, HTTP_IDEMPOTENCY_KEY="", expected=400)
        self.hit(data=self.data, HTTP_TRANSFER_ENCODING="chunked", expected=415)
        self.hit(data=self.data, CONTENT_LENGTH="9999", expected=413)
        self.hit(data=b'{"scenario":1,"scenario":2}', expected=422)
        self.hit(data=b'{"token":"sensitive-value"}', expected=422)
        self.assertNotIn("sensitive-value", str(self.sql("SELECT * FROM audit")))
        self.assertFalse(self.sql("SELECT * FROM studies"))

    def test_logout_rotation_expiry_and_revocation(self):
        old = self.cookie
        self.login()
        self.hit(HTTP_COOKIE=old, expected=401)
        self.hit("/v1/logout", {})
        self.hit(expected=401)
        self.login()
        self.now += store.IDLE
        self.hit(expected=401)
        self.login()
        for _ in range(35):
            self.now += 800
            self.hit()
        self.now += 800
        self.hit(expected=401)
        self.login()
        self.app.replace_grant("sam", ("b", "analyst"))
        self.hit(expected=401)

    def test_rate_limit_and_clock_regression(self):
        self.now -= 100
        self.hit(expected=503)
        self.now += 100
        for _ in range(store.BUDGET - 1):
            self.hit()
        self.assertEqual(self.hit(expected=429)[2]["Retry-After"], "60")
        self.now += 60
        self.hit()

    def test_concurrent_duplicate(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: self.hit(data=self.data, expected=None), range(4)))
        self.assertEqual(sorted(x[0] for x in replies), [200, 200, 200, 201])
        self.assertEqual(len({x[1]["id"] for x in replies}), 1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM outbox"), [(1,)])

    def test_transaction_blocks_on_audit_failure(self):
        self.sql("CREATE TRIGGER fail BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT,'stop'); END")
        self.hit(data=self.data, expected=503)
        for table in ("outbox", "studies"):
            self.assertFalse(self.sql("SELECT * FROM " + table))

    def test_corrupt_evidence(self):
        rid = self.hit(data=self.data, expected=201)[1]["id"]
        self.sql("UPDATE studies SET report=x'ff'")
        self.hit(PATH + "/" + rid, expected=409)
        self.hit(PATH + "/" + rid + "/demand_kw.csv", expected=409)
        self.hit(data=self.data, expected=409)

    def test_revocation_survives_regrant(self):
        self.app.replace_grant("sam")
        self.hit(expected=401)
        self.app.replace_grant("sam", GRANTS["sam"])
        self.hit(expected=401)
        ctx = {"actor": "tool", "mog.initiator": "sam"}
        self.login(**ctx)
        self.app.replace_grant("sam")
        self.app.replace_grant("sam", GRANTS["sam"])
        self.hit(data=self.data, expected=401, **ctx)
        self.login()
        api.Application(self.db, ORIGIN, {}, lambda: self.now)
        self.hit(expected=401)

    def test_logout_after_exhaustion(self):
        self.sql("UPDATE budget SET used=60")
        self.hit(expected=429)
        self.hit("/v1/logout", {}, 403, HTTP_X_CSRF_TOKEN="bad")
        self.hit("/v1/logout", {})
        self.now += 61
        self.hit(expected=401)

    def test_proposal_evidence_drift(self):
        ctx = {"actor": "tool", "mog.initiator": "sam"}
        self.login(**ctx)
        record = self.hit(data=self.data, expected=201, **ctx)[1]
        self.login()
        route = PATH + "/" + record["id"]
        self.assertEqual(self.hit(route)[1]["origin"], "proposal")
        self.sql("UPDATE studies SET role='analyst'")
        self.hit(route, expected=409)
        self.sql("UPDATE studies SET role='advisor'")
        self.sql("UPDATE outbox SET kind='other'")
        self.hit(route, expected=409)
        self.sql("UPDATE outbox SET kind='synthetic.study.saved.v1'")
        self.sql("INSERT INTO audit(at,tenant,actor,role,initiator,event,study_id) "
                 "SELECT at,tenant,actor,role,initiator,'study-saved',study_id "
                 "FROM audit WHERE event='proposal-saved'")
        self.hit(route, expected=409)
        self.sql("DELETE FROM audit WHERE event IN ('proposal-saved','study-saved')")
        self.hit(route + "/demand_kw.csv", expected=409)
        self.login(**ctx)
        self.hit(data=self.data, expected=409, **ctx)
