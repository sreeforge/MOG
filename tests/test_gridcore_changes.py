"""End-to-end pull, review and transactional subscriber under a synthetic tenant."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
import sqlite3
import tempfile
import unittest

from energy import examples
from gridcore import changes, workspace
from lfe.catalog import decode, encode
from postgres import qualification as client


class ReviewStream(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "private.db"
        self.inbox = self.root / "inbox.db"
        self.now = examples.RECORDED + 10
        self.grants = {"sam": ("a", "analyst"), "pat": ("a", "analyst"), "op": ("a", "reader")}
        self.open()
        self.case = examples.example("home")
        self.session = client.login(self.app, "sam")

    def open(self):
        self.app = workspace.Workspace(self.db, client.ORIGIN, "a", "a" * 32, self.grants,
                                       lambda: self.now)

    def create(self, n=0):
        code, result, _ = client.invoke(self.app, "sam", "energy/cases", self.case, self.session,
                                        key=client.KEY + str(n))
        self.assertEqual(code, 201, result.get("error"))
        return result

    def pull(self, after=None, status=200):
        env = dict(HTTP_HOST=client.ORIGIN[8:], REMOTE_USER="sam", PATH_INFO="/v1/energy/changes",
                   REQUEST_METHOD="GET", HTTP_COOKIE=self.session[0])
        env.update({"wsgi.input": BytesIO(), "wsgi.url_scheme": "https"})
        if after is not None:
            env["HTTP_X_MOG_HEAD"] = after
        result = []
        data, = self.app(env, lambda code, headers: result.append(int(code[:3])))
        self.assertEqual(result, [status])
        return decode(data)

    def import_page(self, page):
        with closing(sqlite3.connect(self.inbox)) as db:
            return changes.project(db, self.app.stream, encode(page))

    def test_access_scope_and_empty(self):
        self.assertEqual(self.import_page(self.pull())["total"], 0)
        self.assertEqual(self.pull("1", 400)["error"], "invalid-cursor")
        self.assertEqual(self.pull("a" * 64, 409)["error"], "unknown-cursor")
        for actor, token, error in [("sam", None, 401), ("op", client.login(self.app, "op"), 403)]:
            self.assertEqual(client.invoke(self.app, actor, "energy/changes", session=token)[0], error)
        self.assertEqual(client.invoke(self.app, "sam", "energy/changes", {}, self.session)[0], 404)
        for tenant, generation, grants in [("two", "a" * 32, self.grants), ("a", "1", self.grants),
                                           ("a", "a" * 32, {"bot": ("a", "advisor")})]:
            with self.assertRaises(ValueError):
                workspace.Workspace(self.db, client.ORIGIN, tenant, generation, grants)

    def test_same_second_order_restart_and_redelivery(self):
        self.create()
        first = self.pull()
        self.assertEqual(self.import_page(first)["added"], 1)
        self.open()
        for i in range(1, changes.LIMIT + 2):
            self.create(i)
        page = self.pull()
        self.assertTrue(page["more"])
        self.assertNotIn(b"sam", encode(page))
        self.assertNotIn(b"profile_w", encode(page))
        self.assertEqual(self.import_page(page)["added"], changes.LIMIT - 1)
        self.assertEqual(self.import_page(page)["added"], 0)
        tail = self.pull(page["cursor"])
        self.assertFalse(tail["more"])
        self.assertEqual(self.import_page(tail)["total"], changes.LIMIT + 2)
        self.assertEqual(self.import_page(self.pull(tail["cursor"]))["received"], 0)
        with self.assertRaisesRegex(ValueError, "source-behind"):
            self.import_page(first)
        self.inbox = self.root / "other.db"
        with self.assertRaisesRegex(ValueError, "missing-page"):
            self.import_page(tail)

    def test_review_chain_failure_is_atomic(self):
        case = self.create()
        route = "energy/cases/" + case["id"] + "/reviews"
        note = dict(action="propose", reason="request-evidence", head=case["acknowledged_head"])
        code, saved, _ = client.invoke(self.app, "sam", route, note, self.session, key=client.KEY + "p")
        self.assertEqual(code, 201)
        reply = dict(action="respond", reason="challenge", head=saved["acknowledged_head"])
        code, _, _ = client.invoke(self.app, "pat", route, reply, client.login(self.app, "pat"))
        self.assertEqual(code, 201)
        original = self.pull()
        self.assertEqual(len(original["events"]), 3)
        for kind in ("subject", "previous", "index", "id", "time", "branch"):
            page = decode(encode(original))
            first, middle, last = page["events"]
            if kind == "subject":
                last[kind] = "c" * 64
            elif kind == "previous":
                last["data"][kind] = "d" * 64
            elif kind == "index":
                last["data"][kind] = 3
            elif kind == "time":
                last[kind] = "1970-01-01T00:00:00Z"
            elif kind == "id":
                last["id"] = first["id"]
            else:
                last["data"].update(previous=first["id"], index=1)
            with self.assertRaises(ValueError):
                self.import_page(page)
        self.assertEqual(self.import_page(original)["added"], 3)
        self.assertEqual(self.import_page(original)["added"], 0)
        changed = decode(encode(original))
        changed["events"][0]["subject"] = "1" * 64
        with self.assertRaisesRegex(ValueError, "divergent-replay"):
            self.import_page(changed)
        with closing(sqlite3.connect(self.inbox)) as db:
            other = "1" * 64
            with self.assertRaisesRegex(ValueError, "wrong-subscriber"):
                changes.project(db, other, encode(dict(original, stream=other)))
            self.assertEqual(db.execute("SELECT count(*) FROM inbox").fetchone()[0], 3)

    def test_fail_closed_on_source_damage_or_client_confusion(self):
        self.create()
        page = self.pull()
        with closing(sqlite3.connect(self.db)) as db:
            with self.assertRaisesRegex(ValueError, "wrong-subscriber"):
                changes.project(db, self.app.stream, encode(page))
            with db:
                db.execute("UPDATE energy_revisions SET notification=?", (b"{}",))
        self.assertEqual(self.pull(status=409)["error"], "unverifiable-case")
        self.assertEqual(self.pull(page["cursor"], 409)["error"], "unverifiable-case")

    def test_page_contract(self):
        self.create()
        page = self.pull()
        for fields in [dict(stream="1" * 64), dict(events=[{}]), dict(more=1), dict(more=True),
                       dict(unknown="field"), dict(cursor=None), dict(revision="next")]:
            with self.assertRaises(ValueError):
                self.import_page(dict(page, **fields))
        for fields in [dict(extra=True), dict(operational_authority=True),
                       dict(mode="real"), dict(index=False), dict(previous="a" * 64)]:
            changed = decode(encode(page))
            changed["events"][0]["data"].update(fields)
            with self.assertRaises(ValueError):
                self.import_page(changed)
        for raw in [b"{}", b"[]" * changes.MAX_PAGE, b'{"revision":0,"revision":1}']:
            with self.assertRaises(ValueError):
                changes.parse(raw, self.app.stream)
