"""SQLite extension. Use the host's single-writer transaction, identity, rate limit and audit."""
from contextlib import closing
import os
from pathlib import Path
import re
import secrets
import sqlite3

from capacity.store import DDL, Deny, fingerprint, need
from lfe.catalog import ROOT, decode, encode, require
from review import core
from . import model, records, study

TABLES = (
    """CREATE TABLE energy_schema (
        singleton INTEGER PRIMARY KEY CHECK (singleton=1), version INTEGER NOT NULL)""",
    """CREATE TABLE energy_cases (
        tenant TEXT NOT NULL, id TEXT NOT NULL, created INTEGER NOT NULL,
        actor TEXT NOT NULL, artifact BLOB NOT NULL, checksum TEXT NOT NULL,
        PRIMARY KEY (tenant, id))""",
    """CREATE TABLE energy_revisions (
        tenant TEXT NOT NULL, id TEXT NOT NULL, seq INTEGER NOT NULL,
        actor TEXT NOT NULL, nonce TEXT NOT NULL, operation TEXT NOT NULL,
        entry BLOB NOT NULL, head TEXT NOT NULL, notification BLOB NOT NULL,
        PRIMARY KEY (tenant, id, seq), UNIQUE (tenant, actor, nonce),
        FOREIGN KEY (tenant,id) REFERENCES energy_cases(tenant,id))""",
)


def check_schema(db, *, allow_base=False):
    """Recognize a known schema before changing sessions or creating any extension."""
    require(db.execute("PRAGMA user_version").fetchone()[0] == 1, "version-mismatch")
    base = [s.strip().replace(" IF NOT EXISTS", "") for s in DDL.split(";") if s.strip()]
    actual = sorted(r[0] for r in db.execute("SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL"))
    if allow_base and actual == sorted(base):
        return
    require(actual == sorted(base + list(TABLES)), "schema-mismatch")
    require([tuple(r) for r in db.execute("SELECT * FROM energy_schema")] == [(1, 1)],
            "unsupported-energy-schema")


def workspace(path):
    """A dedicated, trusted local directory is a prerequisite. Reject ambiguous files."""
    path = Path(path).absolute()
    require(not path.is_symlink(), "workspace-link")
    path = path.resolve()
    require(not path.is_relative_to(ROOT) and path.parent.is_dir()
            and path.parent.stat().st_mode & 0o077 == 0, "workspace-directory")
    if hasattr(os, "geteuid"):
        require(path.parent.stat().st_uid == os.geteuid(), "workspace-owner")
    for ext in ("-wal", "-shm", "-journal"):
        other = Path(str(path) + ext)
        require(not other.is_symlink() and (not other.exists() or
                (path.is_file() and other.is_file() and other.stat().st_nlink == 1)),
                "workspace-sidecar")
    if path.exists():
        require(path.is_file() and path.stat().st_nlink == 1, "workspace-file")
        if path.stat().st_size:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA query_only=ON")
                check_schema(db, allow_base=True)
    return path


def initialize(db):
    """Only add a complete, unambiguous extension. Never rewrite existing study tables."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT sql FROM sqlite_schema WHERE name GLOB 'energy_*'").fetchall()
        if not rows:
            for statement in TABLES:
                db.execute(statement)
            db.execute("INSERT INTO energy_schema VALUES(1,1)")
        elif (sorted(r[0] or "" for r in rows) != sorted(TABLES) or
              [tuple(r) for r in db.execute("SELECT * FROM energy_schema")] != [(1, 1)]):
            raise ValueError("unsupported-energy-schema")


def scope(tenant, uid):
    return core.digest(["energy", tenant, uid])


def person(tenant, actor):
    return core.digest(["actor", tenant, actor])


def _write(tx, uid, case, key, operation):
    entry = case["notes"][-1] if case["notes"] else case["base"]
    notice = list(core.events(case))[-1]
    tx.db.execute("INSERT INTO energy_revisions(tenant,id,seq,actor,nonce,operation,entry,head,"
                  "notification) VALUES(?,?,?,?,?,?,?,?,?)",
                  (tx.tenant, uid, len(case["notes"]), tx.actor, key, operation,
                   encode(entry), case["head"], encode(notice)))
    tx.audit("energy-annotated" if case["notes"] else "energy-captured", uid)


def _check(tx, row, artifact):
    uid = row["id"]
    tenant = tx.tenant
    package = records.capture(artifact, person(tenant, row["actor"]), scope(tenant, uid))
    case = package["case"]
    revisions = tx.db.execute("SELECT * FROM energy_revisions WHERE tenant=? AND id=? "
                              "ORDER BY seq LIMIT ?", (tenant, uid, core.MAX_NOTES + 2)).fetchall()
    audit = tx.db.execute("SELECT at,actor,role,initiator,event FROM audit WHERE tenant=? "
                          "AND study_id=? AND event IN ('energy-captured','energy-annotated') "
                          "ORDER BY seq LIMIT ?", (tenant, uid, core.MAX_NOTES + 2)).fetchall()
    need(0 < len(revisions) == len(audit) <= core.MAX_NOTES + 1, 409, "unverifiable-case")
    for i, (rev, event) in enumerate(zip(revisions, audit)):
        actor = rev["actor"]
        if i:
            note = decode(rev["entry"], 4096)
            change = dict(head=note["previous"], action=note["action"], reason=note["reason"])
            operation = core.digest([uid, change])
            case = core.annotate(case, note["previous"], person(tenant, actor),
                                 note["at"], note["action"], note["reason"])
            expected, at, name = case["notes"][-1], note["at"], "energy-annotated"
        else:
            expected, at, name = case["base"], row["created"], "energy-captured"
            need(actor == row["actor"] and at == artifact["as_of"], 409, "unverifiable-case")
            operation = core.digest(["new", artifact["request"]])
        columns = ("at", "actor", "role", "initiator", "event")
        need(tuple(event[k] for k in columns) == (at, actor, "analyst", actor, name)
             and rev["entry"] == encode(expected) and rev["seq"] == i
             and rev["head"] == case["head"] and rev["operation"] == operation,
             409, "unverifiable-case")
    for rev, notice in zip(revisions, core.events(case), strict=True):
        need(rev["notification"] == encode(notice), 409, "unverifiable-case")
    return dict(artifact=artifact, case=case)


def read(tx, uid):
    row = tx.db.execute("SELECT * FROM energy_cases WHERE tenant=? AND id=?",
                        (tx.tenant, uid)).fetchone()
    need(row, 404, "missing-case")
    try:
        artifact = study.replay(decode(row["artifact"], model.MAX_REPORT), row["checksum"])
        need(encode(artifact) == row["artifact"], 409, "unverifiable-case")
        package = _check(tx, row, artifact)
        core.briefing(package["case"], tx.now)
        return package
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, IndexError):
        raise Deny(409, "unverifiable-case") from None


def usage(tx, limit):
    """Cheap tenant-local counters only. Reading a case still requires a full replay."""
    totals = tx.db.execute("SELECT count(*) AS cases,coalesce(sum(length(artifact)),0) AS bytes "
                           "FROM energy_cases WHERE tenant=?", (tx.tenant,)).fetchone()
    entries = tx.db.execute("SELECT count(*) AS n FROM energy_revisions WHERE tenant=?",
                            (tx.tenant,)).fetchone()["n"]
    return dict(cases=totals["cases"], case_limit=limit, artifact_bytes=totals["bytes"],
                revisions=entries, verification="per-read")


def recent(tx, before=None):
    """Page by immutable creation order. Never expose cross-tenant row IDs."""
    where = "tenant=?"
    params = [tx.tenant]
    if before:
        row = tx.db.execute("SELECT created,rowid FROM energy_cases WHERE tenant=? AND id=?",
                            (tx.tenant, before)).fetchone()
        need(row, 404, "missing-case")
        where += " AND (created,rowid) < (?,?)"
        params.extend([row["created"], row["rowid"]])
    rows = [dict(r) for r in tx.db.execute("SELECT id,created FROM energy_cases WHERE " + where +
                                           " ORDER BY created DESC,rowid DESC LIMIT 21", params)]
    return dict(cases=rows[:20], before=rows[19]["id"] if len(rows) > 20 else None)


def write(tx, uid, payload, key, case_limit):
    need(tx.role == "analyst", 403, "analyst-required")
    need(type(key) is str and re.fullmatch(r"[a-zA-Z0-9_-]{16,80}", key), 400, "idempotency-key")
    nonce = fingerprint(key)
    operation = core.digest([uid or "new", payload])
    prior = tx.db.execute("SELECT id,operation,head FROM energy_revisions "
                          "WHERE tenant=? AND actor=? AND nonce=?",
                          (tx.tenant, tx.actor, nonce)).fetchone()
    if prior:
        need(prior["operation"] == operation, 409, "idempotency-conflict")
        package = read(tx, prior["id"])
        tx.audit("energy-replayed", prior["id"])
        return 200, prior["id"], package, prior["head"]
    identity = person(tx.tenant, tx.actor)
    if uid:
        model.fields(payload, "action reason head", "review")
        package = read(tx, uid)
        need(package["case"]["head"] == payload["head"], 409, "stale-head")
        package["case"] = core.annotate(package["case"], payload["head"], identity,
                                        tx.now, payload["action"], payload["reason"])
    else:
        count = tx.db.execute("SELECT count(*) AS n FROM energy_cases WHERE tenant=?",
                              (tx.tenant,)).fetchone()["n"]
        need(count < case_limit, 409, "case-quota")
        artifact = study.plan(payload, tx.now)
        uid = secrets.token_hex(16)
        package = records.capture(artifact, identity, scope(tx.tenant, uid))
        tx.db.execute("INSERT INTO energy_cases(tenant,id,created,actor,artifact,checksum) "
                      "VALUES(?,?,?,?,?,?)",
                      (tx.tenant, uid, tx.now, tx.actor, encode(artifact), core.digest(artifact)))
    _write(tx, uid, package["case"], nonce, operation)
    return 201, uid, package, package["case"]["head"]
