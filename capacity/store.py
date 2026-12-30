"""Shared study transactions and the default single-writer SQLite backend."""
import hashlib
import json
import re
import secrets
import sqlite3

from . import study

IDLE = 900
LIFETIME = 28800
BUDGET = 60
DDL = """
CREATE TABLE IF NOT EXISTS sessions (
 token TEXT PRIMARY KEY, csrf TEXT NOT NULL, tenant TEXT NOT NULL, actor TEXT NOT NULL,
 role TEXT NOT NULL, initiator TEXT NOT NULL, started INTEGER NOT NULL, touched INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS budget (
 tenant TEXT NOT NULL, actor TEXT NOT NULL, window INTEGER NOT NULL, used INTEGER NOT NULL,
 PRIMARY KEY (tenant, actor));
CREATE TABLE IF NOT EXISTS studies (
 id TEXT PRIMARY KEY, tenant TEXT NOT NULL, actor TEXT NOT NULL, initiator TEXT NOT NULL,
 role TEXT NOT NULL, key_hash TEXT NOT NULL, created INTEGER NOT NULL,
 report BLOB NOT NULL, checksum TEXT NOT NULL,
 UNIQUE(tenant, actor, initiator, key_hash));
CREATE INDEX IF NOT EXISTS recent ON studies(tenant, created);
CREATE TABLE IF NOT EXISTS audit (
 seq INTEGER PRIMARY KEY, at INTEGER NOT NULL, tenant TEXT NOT NULL, actor TEXT NOT NULL,
 role TEXT NOT NULL, initiator TEXT NOT NULL, event TEXT NOT NULL, study_id TEXT);
CREATE INDEX IF NOT EXISTS audit_study ON audit(study_id);
CREATE TABLE IF NOT EXISTS outbox (
 study_id TEXT PRIMARY KEY REFERENCES studies(id), tenant TEXT NOT NULL,
 kind TEXT NOT NULL, report_sha256 TEXT NOT NULL, created INTEGER NOT NULL);
"""


class Deny(Exception):
    def __init__(self, code, reason):
        self.code, self.reason = code, reason


def need(value, code, reason):
    if not value:
        raise Deny(code, reason)


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def connect(path):
    db = sqlite3.connect(path, timeout=2)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA synchronous=FULL")
    return db


def initialize(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        if db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            raise ValueError("requires an empty database")
        db.executescript("BEGIN IMMEDIATE;" + DDL + "PRAGMA user_version=1; COMMIT;")
    elif version != 1:
        raise ValueError("unsupported schema")


class Transaction:
    """Caller owns one BEGIN IMMEDIATE transaction across request, log and response."""

    def __init__(self, db, principal, now):
        self.db = db
        self.tenant, self.actor, self.role, self.initiator = principal
        self.identity = principal
        self.now = now

    def audit(self, event, study_id=None):
        self.db.execute("INSERT INTO audit(at,tenant,actor,role,initiator,event,study_id) "
                        "VALUES(?,?,?,?,?,?,?)", (self.now, *self.identity, event, study_id))

    def permit(self):
        minute = self.now // 60
        key = self.tenant, self.actor
        row = self.db.execute('SELECT "window",used FROM budget WHERE tenant=? AND actor=?',
                              key).fetchone()
        count = 1 if not row or row["window"] < minute else row["used"] + 1
        need(not row or row["window"] <= minute, 503, "clock-regressed")
        need(count <= BUDGET, 429, "rate-limited")
        self.db.execute('INSERT INTO budget(tenant,actor,"window",used) VALUES(?,?,?,?) '
                        'ON CONFLICT(tenant,actor) DO UPDATE SET "window"=excluded."window",'
                        'used=excluded.used', (*key, minute, count))
        if count == BUDGET:
            self.audit("budget-exhausted")

    def login(self, previous):
        self.db.execute("DELETE FROM sessions WHERE token=? OR started<=? OR touched<=?",
                        (fingerprint(previous), self.now - LIFETIME, self.now - IDLE))
        token, csrf = secrets.token_hex(32), secrets.token_hex(32)
        self.db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?)",
                        (fingerprint(token), fingerprint(csrf), *self.identity, self.now, self.now))
        self.audit("session-opened")
        return token, csrf

    def authenticate(self, token, csrf, write):
        row = self.db.execute("SELECT * FROM sessions WHERE token=?", (fingerprint(token),)).fetchone()
        need(row and tuple(row[k] for k in ("tenant", "actor", "role", "initiator")) == self.identity,
             401, "session-required")
        need(row["started"] <= row["touched"] <= self.now and self.now - row["touched"] < IDLE
             and self.now - row["started"] < LIFETIME, 401, "session-expired")
        need(not write or secrets.compare_digest(row["csrf"], fingerprint(csrf)), 403, "csrf")
        self.db.execute("UPDATE sessions SET touched=? WHERE token=?", (self.now, row["token"]))

    def logout(self, token):
        self.db.execute("DELETE FROM sessions WHERE token=?", (fingerprint(token),))
        self.audit("session-ended")

    def saved(self, row):
        need(row, 404, "missing-study")
        try:
            data = row["report"]
            need(isinstance(data, bytes), 409, "unverifiable-study")
            content = json.loads(data)
            valid = (study.encoded(study.calculate(content["request"])) == data
                     and fingerprint(data.decode()) == row["checksum"])
        except (KeyError, TypeError, ValueError, RecursionError):
            valid = False
        witness = self.db.execute(
            "SELECT 1 FROM outbox WHERE kind='synthetic.study.saved.v1' AND study_id=? "
            "AND tenant=? AND report_sha256=? AND created=?",
            (row["id"], self.tenant, row["checksum"], row["created"])).fetchone()
        identity = (row["tenant"], row["actor"], row["role"], row["initiator"])
        created = self.db.execute(
            "SELECT at,tenant,actor,role,initiator,event FROM audit WHERE study_id=? "
            "AND event IN ('study-saved','proposal-saved')", (row["id"],)).fetchall()
        proposal = row["role"] == "advisor"
        kind = "proposal-saved" if proposal else "study-saved"
        fields = ("at", "tenant", "actor", "role", "initiator", "event")
        consistent = (row["role"] in ("advisor", "analyst") and
                      proposal == (row["actor"] != row["initiator"]) and
                      len(created) == 1 and tuple(created[0][k] for k in fields) ==
                      (row["created"], *identity, kind))
        need(valid and witness and consistent, 409, "unverifiable-study")
        return {"id": row["id"], "created_unix": row["created"],
                "origin": "proposal" if row["role"] == "advisor" else "manual",
                "report_sha256": row["checksum"], "report": content}

    def read(self, uid):
        row = self.db.execute("SELECT * FROM studies WHERE tenant=? AND id=?",
                              (self.tenant, uid)).fetchone()
        return self.saved(row)

    def recent(self):
        return [dict(x) for x in self.db.execute(
            "SELECT id,created AS created_unix FROM studies WHERE tenant=? "
            "ORDER BY created DESC, rowid DESC LIMIT 20", (self.tenant,))]

    def submit(self, key, request):
        need(self.role in ("analyst", "advisor"), 403, "read-only")
        need(re.fullmatch("[a-zA-Z0-9_-]{16,80}", key), 400, "idempotency-key")
        data = study.encoded(study.calculate(request))
        sha = fingerprint(data.decode())
        hashed = fingerprint(key)
        prev = self.db.execute(
            "SELECT * FROM studies WHERE tenant=? AND actor=? AND initiator=? AND key_hash=?",
            (self.tenant, self.actor, self.initiator, hashed)).fetchone()
        if prev:
            reply = self.saved(prev)
            need(prev["checksum"] == sha and prev["role"] == self.role, 409, "key-conflict")
            self.audit("study-replayed", prev["id"])
            return 200, reply
        uid = secrets.token_hex(16)
        self.db.execute("INSERT INTO studies(id,tenant,actor,role,initiator,key_hash,created,report,"
                        "checksum) VALUES(?,?,?,?,?,?,?,?,?)",
                        (uid, *self.identity, hashed, self.now, data, sha))
        self.db.execute("INSERT INTO outbox VALUES(?,?,?,?,?)",
                        (uid, self.tenant, "synthetic.study.saved.v1", sha, self.now))
        self.audit("proposal-saved" if self.role == "advisor" else "study-saved", uid)
        return 201, self.read(uid)
