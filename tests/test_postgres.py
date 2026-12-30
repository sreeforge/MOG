"""Driver boundary and offline policy checks. These never use a PostgreSQL instance."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from capacity import api, store, study
from postgres import backend, qualification as lab


class DatabaseError(Exception):
    pass


class TestConnection:
    """SQLite stand-in for API control flow only. No PostgreSQL semantics asserted."""
    info = SimpleNamespace(transaction_status="idle")
    ready = True
    fail = False
    grants = {("a", "one"): "analyst", ("a", "bot"): "advisor",
              ("a", "view"): "reader", ("b", "one"): "analyst"}

    def __init__(self, db):
        self.db = db
        self.commands = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    @contextmanager
    def transaction(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield
            if self.fail:
                raise DatabaseError("sensitive detail")

    def execute(self, sql, args=()):
        self.commands.append((sql, args))
        if sql.startswith(("SET ", "SELECT set_config", "SELECT pg_advisory_xact_lock")):
            return
        if sql == backend.CHECK:
            return SimpleNamespace(fetchone=lambda: {"ready": self.ready})
        if sql.startswith("SELECT role FROM mog.members"):
            role = self.grants.get(args)
            return SimpleNamespace(fetchone=lambda: {"role": role} if role else None)
        return self.db.execute(sql.replace("%s", "?"), args)


class Adapter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = store.connect(Path(tmp.name) / "mock.db")
        self.addCleanup(self.db.close)
        store.initialize(self.db)
        self.conn = TestConnection(self.db)
        self.app = backend.PostgresApplication(lab.ORIGIN, "a", lambda: self.conn, lambda: 12345)
        driver = SimpleNamespace(Error=DatabaseError, pq=SimpleNamespace(
            TransactionStatus=SimpleNamespace(IDLE="idle")))
        mock = patch.dict(sys.modules, {"psycopg": driver, "psycopg.rows": SimpleNamespace(
            dict_row="mapping")})
        mock.start()
        self.addCleanup(mock.stop)

    def test_shared_service_query_contract(self):
        token = lab.login(self.app, "one")
        data = study.defaults("headroom")
        code, saved, _ = lab.invoke(self.app, "one", "studies", data, token)
        self.assertEqual(code, 201)
        self.assertEqual(saved["report"], study.calculate(data))
        self.assertEqual(lab.invoke(self.app, "one", "studies", data, token)[:2], (200, saved))
        self.assertEqual(lab.invoke(self.app, "one", "studies", dict(data, district_kw=1), token)[0], 409)
        self.assertEqual(lab.invoke(self.app, "one", "studies", session=token)[1]["studies"][0]["id"],
                         saved["id"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM outbox").fetchone()[0], 1)
        self.assertEqual(lab.invoke(self.app, "one", "logout", {}, token)[0], 200)
        self.assertEqual(lab.invoke(self.app, "one", "studies", session=token)[0], 401)
        self.assertTrue(self.conn.closed)

    def test_named_row_witness(self):
        # dict_row iterates field names. sqlite3.Row iterates values.
        def row(cursor, values):
            return dict(zip((col[0] for col in cursor.description), values))
        self.db.row_factory = row
        token = lab.login(self.app, "one")
        payload = study.defaults("constrained")
        code, data, _ = lab.invoke(self.app, "one", "studies", payload, token)
        self.assertEqual(code, 201)
        self.assertEqual(lab.invoke(self.app, "one", "studies/" + data["id"], session=token)[1], data)
        self.assertEqual(lab.invoke(self.app, "one", "studies", payload, token)[0], 200)

    def test_transaction_is_scoped_before_membership_lookup(self):
        self.assertEqual(lab.invoke(self.app, "unknown", "session", {})[0], 401)
        cmds = self.conn.commands
        self.assertIn(("SELECT set_config('mog.tenant', %s, true)", ("a",)), cmds)
        self.assertIn(("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("a",)), cmds)
        self.assertEqual(cmds[-2][0], backend.CHECK)
        self.assertEqual(cmds[-1][1], ("a", "unknown"))
        self.assertNotIn("unknown", cmds[-1][0])
        self.assertEqual(lab.invoke(self.app, "bot", "session", {}, initiator="view")[0], 403)
        token = lab.login(self.app, "bot", "one")
        self.assertEqual(lab.invoke(self.app, "bot", "studies", study.defaults("constrained"),
                                    token, initiator="one")[1]["origin"], "proposal")
        self.assertEqual(lab.invoke(self.app, "bot", "studies", session=token, initiator="one")[0], 403)

    def test_fail_closed_if_wrong_role_no_driver_or_existing_transaction(self):
        self.conn.ready = False
        self.assertEqual(lab.invoke(self.app, "one", "session", {})[0], 503)
        self.conn.ready = True
        self.conn.info = SimpleNamespace(transaction_status="active")
        self.assertEqual(lab.invoke(self.app, "one", "session", {})[0], 503)
        with patch.dict(sys.modules, {"psycopg": None}):
            self.assertEqual(lab.invoke(self.app, "one", "session", {})[0], 503)
        self.assertEqual(self.db.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)

    def test_no_response_on_commit_failure(self):
        token = lab.login(self.app, "one")
        self.conn.fail = True
        code, reply, _ = lab.invoke(self.app, "one", "studies", study.defaults("low-supply"), token)
        self.assertEqual((code, reply), (503, {"error": "storage-unavailable"}))
        self.assertEqual(self.db.execute("SELECT count(*) FROM studies").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)

    def test_host_configuration(self):
        for origin, tenant in [(api.LOCAL, "a"), (lab.ORIGIN, ""), (lab.ORIGIN, "a/b")]:
            with self.assertRaises(ValueError):
                backend.PostgresApplication(origin, tenant, lambda: self.conn)
        with self.assertRaises(RuntimeError):
            self.app.replace_grant("one")
        with self.assertRaises(api.Unavailable):
            backend.Statements(self.conn).execute("SELECT ?", ())

    def test_lab_fails_before_process_creation(self):
        with patch.object(lab.sys, "platform", "darwin"), patch.object(lab.subprocess, "run") as call:
            with self.assertRaisesRegex(lab.Withheld, "non-root-linux-required"):
                lab.run()
            call.assert_not_called()
