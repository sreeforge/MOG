"""Single-writer, interrupted-transaction and recovery tests on real temporary files."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from capacity import api
from energy import examples
from gridcore import local, settings
from lfe.catalog import encode, sha
from postgres import qualification as client


def config():
    return dict(revision=settings.REVISION, tenant="a", generation="a" * 32, case_limit=32,
                backend="sqlite", database=None, origin=client.ORIGIN,
                clients=[dict(sha256="b" * 64, subject="author", role="analyst")])


class Volume(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.doc = config()
        self.volume = self.root / "current"
        self.path = self.volume / local.NAME
        self.snapshot = self.root / "snapshot"
        self.recovered = self.root / "recovered"
        local.provision(self.volume, self.doc)

    def seed(self, app):
        session = client.login(app, "author")
        code, saved, _ = client.invoke(app, "author", "energy/cases",
                                        examples.example("home"), session)
        self.assertEqual(code, 201)
        return session, saved

    def test_no_second_owner_backup_or_in_place_init(self):
        with local.lease(self.volume, self.doc) as path:
            self.seed(local.Local(path, self.doc))
            with self.assertRaises(BlockingIOError):
                local.backup(self.volume, self.doc, self.snapshot)
            self.assertFalse(self.snapshot.exists())
            with self.assertRaises(ValueError):
                local.provision(self.volume, self.doc)
            with self.assertRaises(BlockingIOError), local.lease(self.volume, self.doc):
                self.fail("second writer")
        with self.assertRaisesRegex(ValueError, "different-volume"), local.lease(
                self.volume, dict(self.doc, generation="c" * 32)):
            self.fail("different deployment")

    def test_actual_uncommitted_crash_and_restart(self):
        with local.lease(self.volume, self.doc) as path:
            session, saved = self.seed(local.Local(path, self.doc))
        code = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA cache_size=3")
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE energy_revisions SET entry=x'00'")
db.executemany("INSERT INTO audit(at,tenant,actor,role,initiator,event) VALUES(0,'a','a','a','a',?)",
               [('abandoned-' + 'x' * 2000,)] * 100)
os._exit(23)
"""
        child = subprocess.run([sys.executable, "-IBS", "-c", code, str(self.path)],
                               timeout=15, capture_output=True)
        self.assertEqual(child.returncode, 23, child.stderr)
        self.assertTrue(Path(str(self.path) + "-journal").exists())
        with local.lease(self.volume, self.doc) as path:
            app = local.Local(path, self.doc)
            route = "energy/cases/" + saved["id"] + "/export"
            self.assertEqual(client.invoke(app, "author", route, session=session)[:2],
                             (200, saved["package"]))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute(
                    "SELECT count(*) FROM audit WHERE event LIKE 'abandoned-%'").fetchone(), (0,))

    def test_disappearance_never_autocreates_or_switches_to_another_volume(self):
        with local.lease(self.volume, self.doc) as path:
            app = local.Local(path, self.doc)
            app.ready()
            with self.assertRaises(RuntimeError):
                app.replace_grant("author")
            other = self.root / "other"
            local.provision(other, self.doc)
            path.rename(self.root / "old")
            self.assertEqual(client.invoke(app, "author", "session", {})[0], 503)
            self.assertFalse(path.exists())
            (other / local.NAME).rename(path)
            with self.assertRaises(api.Unavailable):
                app.ready()

    def test_existing_only_and_grant_reconciliation(self):
        with local.lease(self.volume, self.doc) as path:
            session, _ = self.seed(local.Local(path, self.doc))
        reader = dict(self.doc, clients=[dict(self.doc["clients"][0], role="reader")])
        with local.lease(self.volume, reader) as path:
            app = local.Local(path, reader)
            result = app.ready()
            self.assertGreater(result["workspace_bytes"], 0)
            self.assertGreaterEqual(result["free_bytes"], local.LOW_WATER)
        with local.lease(self.volume, self.doc) as path:
            app = local.Local(path, self.doc)
            self.assertEqual(client.invoke(app, "author", "energy/cases", session=session)[0], 401)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute(
                    "SELECT count(*) FROM audit WHERE event='host-invalidated-sessions'").fetchone(), (1,))
        with local.lease(self.volume, self.doc) as path:
            # Simulate a failed mount between lease acquisition and first transaction.
            moved = self.root / "detached"
            path.rename(moved)
            with self.assertRaises(FileNotFoundError):
                local.Local(path, self.doc)
            self.assertFalse(path.exists())

    def test_disk_watermarks_and_recovery(self):
        with local.lease(self.volume, self.doc) as path:
            app = local.Local(path, self.doc)
            with patch("gridcore.local.shutil.disk_usage") as usage:
                usage.return_value.free = local.LOW_WATER - 1
                self.assertEqual(client.invoke(app, "author", "session", {})[0], 503)
                usage.return_value.free = local.LOW_WATER
                app.ready()
            with patch.object(local, "HIGH_WATER", path.stat().st_size):
                with self.assertRaises(api.Unavailable):
                    app.ready()
            self.assertEqual(client.invoke(app, "author", "session", {})[0], 201)

    def test_offline_restore_stale_session_and_wrong_receipt(self):
        with local.lease(self.volume, self.doc) as path:
            session, saved = self.seed(local.Local(path, self.doc))
        receipt = local.backup(self.volume, self.doc, self.snapshot)["receipt"]
        for doc, key in [(dict(self.doc, tenant="b"), receipt), (self.doc, "a" * 64)]:
            with self.assertRaises(ValueError):
                local.provision(self.recovered, doc, source=self.snapshot, receipt=key)
            self.assertFalse(self.recovered.exists())
        local.provision(self.recovered, self.doc, source=self.snapshot, receipt=receipt)
        with local.lease(self.recovered, self.doc) as path:
            app = local.Local(path, self.doc)
            route = "energy/cases/" + saved["id"] + "/export"
            self.assertEqual(client.invoke(app, "author", route, session=session)[0], 401)
            new = client.login(app, "author")
            self.assertEqual(client.invoke(app, "author", route, session=new)[:2],
                             (200, saved["package"]))
        with self.snapshot.open("ab") as f:
            f.write(b"changed")
        with self.assertRaises(ValueError):
            local.provision(self.root / "third", self.doc, source=self.snapshot, receipt=receipt)

    def test_directory_and_schema(self):
        link = self.root / "link"
        link.symlink_to(self.volume, target_is_directory=True)
        with self.assertRaises(ValueError), local.lease(link, self.doc):
            self.fail("symlink")
        self.path.chmod(0o644)
        with self.assertRaises(ValueError), local.lease(self.volume, self.doc):
            self.fail("permissions")
        self.path.chmod(0o600)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO budget VALUES('other','a',0,1)")
        with self.assertRaisesRegex(ValueError, "foreign-tenant"), local.lease(self.volume, self.doc):
            self.fail("wrong tenant")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE extra (id INTEGER)")
        with self.assertRaisesRegex(ValueError, "schema-mismatch"), local.lease(self.volume, self.doc):
            self.fail("wrong schema")


class Settings(unittest.TestCase):
    def test_typed_bindings(self):
        doc = config()
        a = doc["clients"][0]
        for fields in [dict(revision="dev"), dict(tenant="a.b"), dict(tenant="a-"),
                       dict(tenant="0a"), dict(case_limit=False), dict(origin="https://127.0x1"),
                       dict(generation="a" * 31), dict(extra=1), dict(clients=[]),
                       dict(origin="http://127.0.0.1:8741"), dict(origin=client.ORIGIN + "/"),
                       dict(origin="https://127.0.0.1"), dict(origin="https://bad.name:wrong"),
                       dict(clients=[dict(a, role="advisor")]), dict(clients=[a, a]),
                       dict(clients=[dict(a, role="reader", sha256="d" * 64), a]),
                       dict(clients=[dict(a, subject="a b")]), dict(backend="other"),
                       dict(database={"host": "unsafe"}), dict(backend="postgres")]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                settings.validate(dict(doc, **fields))
        db = dict(host="writer.private.invalid", name="studies", durability="single")
        hosted = dict(doc, backend="postgres", database=db,
                      clients=[dict(sha256="c" * 64, subject="sam")])
        self.assertEqual(settings.validate(hosted), hosted)
        self.assertFalse(settings.identity(hosted)["standby_required"])
        for change in [dict(database=dict(db, durability="auto")),
                       dict(clients=doc["clients"]), dict(database=dict(db, name="db password=1")),
                       dict(database=dict(db, host="/tmp/socket")), dict(database=dict(db, port=5432))]:
            with self.assertRaises(ValueError):
                settings.validate(dict(hosted, **change))

    def test_immutable_projected_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mount = root / "mount"
            mount.mkdir()
            release = mount / "..release"
            release.mkdir()
            (mount / "..data").symlink_to("..release")
            (mount / "settings.json").symlink_to("..data/settings.json")
            content = release / "settings.json"
            content.write_bytes(encode(config()) + b"\n")
            content.chmod(0o440)
            self.assertEqual(settings.read(mount, sha(encode(config()))), config())
            with self.assertRaises(ValueError):
                settings.read(mount, "a" * 64)
            content.chmod(0o644)
            with self.assertRaises(ValueError):
                settings.read(mount)
            content.chmod(0o400)
            content.rename(root / "external")
            content.symlink_to(root / "external")
            with self.assertRaises(ValueError):
                settings.read(mount)
