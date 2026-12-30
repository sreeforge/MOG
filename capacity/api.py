"""Same-origin WSGI application. Only the hosting process may assign the identity."""
from contextlib import closing, contextmanager
from importlib.resources import files
import re
import sqlite3
import time
from threading import Lock
from http import HTTPStatus
from urllib.parse import urlsplit

from . import store, study
from .store import Deny, need

STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}
JSON = "application/json"
SECURITY = [
    ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"), ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
     "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"),
]
LOCAL = "http://127.0.0.1:8741"


def session_cookie(header, name):
    found = [x.strip().partition("=")[2] for x in header.split(";")
             if x.strip().partition("=")[0] == name]
    if len(found) == 1 and re.fullmatch("[a-f0-9]{64}", found[0]):
        return found[0]
    return ""


def read_body(env):
    need(env.get("CONTENT_TYPE") == JSON and not env.get("HTTP_TRANSFER_ENCODING"),
         415, "json-required")
    length = env.get("CONTENT_LENGTH", "")
    need(re.fullmatch("[0-9]{1,5}", length) and 0 < int(length) <= 2048, 413, "body-size")
    raw = env["wsgi.input"].read(int(length))
    need(len(raw) == int(length), 400, "truncated")
    return raw


class Unavailable(Exception):
    """Database refused the request or failed before commit."""


class Application:
    """Map gateway-authenticated subjects to (tenant, role). Never trust forwarded headers."""

    def __init__(self, path, origin, grants, clock=time.time):
        self.configure(origin, clock)
        self.path = path
        self._lock = Lock()
        self._grants = dict(grants)
        with closing(store.connect(path)) as db:
            store.initialize(db)
            with db:
                db.execute("BEGIN IMMEDIATE")
                for row in db.execute("SELECT DISTINCT tenant,actor,role,initiator FROM sessions").fetchall():
                    tenant, actor, role, initiator = row
                    if (self._grants.get(actor) != (tenant, role) or
                            (role == "advisor" and self._grants.get(initiator) != (tenant, "analyst"))):
                        db.execute("DELETE FROM sessions WHERE actor=? AND initiator=?", (actor, initiator))

    def configure(self, origin, clock):
        self.origin, self.clock = origin, clock
        self.local = origin == LOCAL
        if not self.local and not re.fullmatch(r"https://[a-z0-9.-]+(?::[0-9]{1,5})?", origin):
            raise ValueError("one HTTPS origin required")
        self.cookie = "mog-lab" if self.local else "__Host-mog"

    @contextmanager
    def transaction(self, env):
        with self._lock, closing(store.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield store.Transaction(db, self.principal(env), int(self.clock()))

    def replace_grant(self, subject, grant=None):
        """Single application instance only. Revoke active and delegated sessions before regrant."""
        with self._lock, closing(store.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM sessions WHERE actor=? OR initiator=?", (subject, subject))
            old = self._grants.get(subject)
            if old:
                store.Transaction(db, (old[0], subject, old[1], subject), int(self.clock())).audit(
                    "host-invalidated-sessions")
            db.commit()
            if grant is None:
                self._grants.pop(subject, None)
            else:
                self._grants[subject] = grant

    def principal(self, env):
        # REMOTE_USER and mog.initiator are trusted server context, never HTTP_*.
        actor = env.get("REMOTE_USER")
        grant = self._grants.get(actor)
        need(grant and grant[1] in {"reader", "analyst", "advisor"}, 401, "identity-required")
        tenant, role = grant
        initiator = actor
        if role == "advisor":
            initiator = env.get("mog.initiator")
            need(self._grants.get(initiator) == (tenant, "analyst"), 403, "delegation-required")
        return tenant, actor, role, initiator

    def handle(self, tx, env, path, method, payload):
        post = method == "POST"
        raw = session_cookie(env.get("HTTP_COOKIE", ""), self.cookie)
        attr = "; Path=/; HttpOnly; SameSite=Strict" + ("" if self.local else "; Secure")
        if post:
            need(env.get("HTTP_ORIGIN") == self.origin, 403, "origin")
        if path == "/v1/session" and post:
            need(study.decode(payload) == {}, 400, "empty-object-required")
            token, csrf = tx.login(raw)
            reply = dict(csrf=csrf, role=tx.role, mode="synthetic", local=self.local,
                         scenarios=[study.defaults(case) for case in study.SCENARIOS])
            return 201, reply, [("Set-Cookie", self.cookie + "=" + token + attr)]
        tx.authenticate(raw, env.get("HTTP_X_CSRF_TOKEN", ""), post)
        if path == "/v1/logout" and post:
            need(study.decode(payload) == {}, 400, "empty-object-required")
            tx.logout(raw)
            return 200, {"status": "closed"}, [("Set-Cookie", self.cookie + "=; Max-Age=0" + attr)]
        need(tx.role != "advisor" or post, 403, "proposal-only")
        if path == "/v1/studies":
            if post:
                status, reply = tx.submit(env.get("HTTP_IDEMPOTENCY_KEY", ""), study.decode(payload))
                return status, reply, []
            tx.audit("history-read")
            return 200, {"studies": tx.recent()}, []
        match = re.fullmatch(r"/v1/studies/([a-f0-9]{32})(?:/(demand_kw|deliverable_upper_kw|"
                             r"shortfall_lower_kw)\.csv)?", path)
        need(method == "GET" and match, 404, "unknown-route")
        uid, series = match.groups()
        saved = tx.read(uid)
        tx.audit("series-exported" if series else "study-read", uid)
        if series:
            stream = study.flex_csv(saved["report"], series)
            return 200, stream, [("Content-Disposition", 'attachment; filename="' + uid + '-' +
                                  series + '.csv"')]
        return 200, saved, []

    def dispatch(self, env):
        path, method = env.get("PATH_INFO", ""), env.get("REQUEST_METHOD", "")
        expected = urlsplit(self.origin)
        need(env.get("HTTP_HOST") == expected.netloc and env.get("wsgi.url_scheme") == expected.scheme,
             403, "origin")
        need(not env.get("QUERY_STRING") and env.get("HTTP_ORIGIN", self.origin) == self.origin,
             403, "origin")
        need(method in ("GET", "POST"), 405, "method")
        if path in STATIC and method == "GET":
            filename, mime = STATIC[path]
            return 200, files("capacity").joinpath(filename).read_bytes(), mime, []
        # Never wait for an HTTP request body while holding the SQLite writer lock.
        payload = read_body(env) if method == "POST" else b""
        with self.transaction(env) as tx:
            db = tx.db
            if path != "/v1/logout" or method != "POST":
                tx.permit()
            db.execute("SAVEPOINT request")
            try:
                code, value, headers = self.handle(tx, env, path, method, payload)
                mime = "text/csv" if isinstance(value, bytes) else JSON
                content = value if isinstance(value, bytes) else study.encoded(value)
            except (Deny, study.Invalid) as exc:
                db.execute("ROLLBACK TO request")
                code, reason = ((exc.code, exc.reason) if isinstance(exc, Deny)
                                else (422, str(exc)))
                tx.audit("denied." + reason)
                return code, study.encoded({"error": reason}), JSON, []
            return code, content, mime, headers

    def __call__(self, env, respond):
        try:
            code, data, mime, headers = self.dispatch(env)
        except Deny as exc:
            code, data, mime = exc.code, study.encoded({"error": exc.reason}), JSON
            headers = [("Retry-After", "60")] if code == 429 else []
        except (OSError, sqlite3.Error, Unavailable):
            code, data, mime, headers = 503, b'{"error":"storage-unavailable"}', JSON, []
        respond(str(code) + " " + HTTPStatus(code).phrase,
                SECURITY + headers + [("Content-Type", mime + "; charset=utf-8"),
                                      ("Content-Length", str(len(data)))])
        return [data]
