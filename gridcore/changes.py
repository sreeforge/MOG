"""Authenticated pull and offline replay of minimal, ordered review notifications."""
from datetime import datetime, timezone
import sqlite3

from capacity.store import need
from energy import storage
from lfe.catalog import HEX, decode, encode, require, sha
from review import core

REVISION = "mog.review-page/v1"
LIMIT = 8
MAX_PAGE = 16 * 1024
ACTIONS = {"captured", "withdraw", *core.ACTIONS}


def token(value):
    return type(value) is str and HEX.fullmatch(value) is not None


def stream_id(tenant, generation):
    return core.digest(["mog.review-stream/v1", tenant, generation])


def page(tx, stream, after):
    """Called with the tenant's write lock. Never export a user ID or a scenario."""
    need(tx.role == "analyst", 403, "analyst-required")
    verified = set()

    def check(row):
        if row["id"] not in verified:
            storage.read(tx, row["id"])
            verified.add(row["id"])

    position = 0
    if after is not None:
        need(token(after), 400, "invalid-cursor")
        prior = tx.db.execute("SELECT id,rowid FROM energy_revisions WHERE tenant=? AND head=? "
                              "LIMIT 2", (tx.tenant, after)).fetchall()
        need(len(prior) == 1, 409, "unknown-cursor")
        check(prior[0])
        position = prior[0]["rowid"]
    # SQLite rowids and PostgreSQL identities are local ordering aids only.
    # The durable external cursor is a checked head, never a row number.
    rows = tx.db.execute("SELECT id,notification FROM energy_revisions WHERE tenant=? AND rowid>? "
                         "ORDER BY rowid LIMIT ?", (tx.tenant, position, LIMIT + 1)).fetchall()
    events = []
    for row in rows[:LIMIT]:
        check(row)
        events.append(decode(row["notification"], 2048))
    cursor = events[-1]["id"] if events else after
    data = dict(revision=REVISION, stream=stream, after=after, cursor=cursor,
                more=len(rows) > LIMIT, events=events)
    tx.audit("energy-page." + core.digest(data))
    return data


def validate(event):
    """Check syntax and fixed semantics. Only the authenticated source verifies evidence."""
    require(type(event) is dict and event.keys() == {
        "specversion", "source", "id", "type", "subject", "time", "datacontenttype", "data"},
        "event-fields")
    data = event["data"]
    require(event["specversion"] == "1.0" and event["source"] == "urn:mog:review:v1"
            and event["datacontenttype"] == "application/json"
            and token(event["id"]) and token(event["subject"])
            and type(event["time"]) is str and len(event["time"]) == 20, "event-envelope")
    instant = datetime.strptime(event["time"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    core.instant(int(instant.timestamp()))
    require(type(data) is dict and data.keys() == {"mode", "operational_authority", "index", "previous"}
            and data["mode"] == "synthetic" and data["operational_authority"] is False
            and type(data["index"]) is int and 0 <= data["index"] <= core.MAX_NOTES,
            "event-data")
    require(event["type"] in {"org.mog.review." + k + ".v1" for k in ACTIONS}, "event-type")
    action = event["type"].split(".")[3]
    require((data["index"] == 0 and action == "captured" and data["previous"] is None) or
            (data["index"] > 0 and action != "captured" and token(data["previous"])),
            "event-position")
    return action


def parse(raw, stream):
    data = decode(raw, MAX_PAGE)
    require(type(data) is dict and data.keys() == {
        "revision", "stream", "after", "cursor", "more", "events"}
        and data["revision"] == REVISION and token(stream) and data["stream"] == stream
        and (data["after"] is None or token(data["after"]))
        and type(data["more"]) is bool and type(data["events"]) is list, "page-fields")
    events = data["events"]
    require(len(events) <= LIMIT and (not data["more"] or len(events) == LIMIT), "page-size")
    for event in events:
        validate(event)
    require(len({e["id"] for e in events}) == len(events)
            and data["cursor"] == (events[-1]["id"] if events else data["after"]), "page-order")
    return data


# Separate, rebuildable subscriber store. Never add tables to a study database.
APPLICATION = 0x4D4F4752
MAX_EVENTS = 2048 * (1 + core.MAX_NOTES)
DDL = (
    """CREATE TABLE stream (
        id TEXT PRIMARY KEY, purpose TEXT NOT NULL, total INTEGER NOT NULL,
        cursor TEXT, receipt TEXT NOT NULL)""",
    """CREATE TABLE inbox (
        position INTEGER PRIMARY KEY, head TEXT NOT NULL UNIQUE, payload BLOB NOT NULL,
        parent TEXT UNIQUE REFERENCES inbox(head))""",
)


def project(db, stream, raw):
    """Commit the supplied page and local checkpoint together. Caller owns a private SQLite file."""
    return accept(db, stream, raw, "offline")


def existing(db, stream, purpose):
    app = db.execute("PRAGMA application_id").fetchone()[0]
    version = db.execute("PRAGMA user_version").fetchone()[0]
    schema = sorted(row[0] for row in db.execute(
        "SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL"))
    if not schema and not app and not version:
        return False
    require(app == APPLICATION and version == 1 and schema == sorted(DDL)
            and list(db.execute("SELECT id,purpose FROM stream")) == [(stream, purpose)],
            "wrong-subscriber")
    return True


def starting(stream):
    # Independent workers can reconcile the same prefix even with different page boundaries.
    return core.digest(["mog.review-prefix/v1", stream])


def state(db, stream, purpose):
    size, cursor, receipt = db.execute("SELECT total,cursor,receipt FROM stream").fetchone()
    require(type(size) is int and 0 <= size <= MAX_EVENTS and token(receipt), "checkpoint-size")
    end = db.execute("SELECT position,head,payload FROM inbox ORDER BY position DESC LIMIT 1").fetchone()
    if end:
        last = decode(end[2], 2048)
        validate(last)
        require(end[:2] == (size, cursor) and last["id"] == cursor and encode(last) == end[2],
                "invalid-checkpoint")
    else:
        require(size == 0 and cursor is None and receipt == starting(stream), "empty-checkpoint")
    return dict(revision="mog.review-checkpoint/v1", stream=stream, purpose=purpose,
                cursor=cursor, total=size, receipt=receipt,
                authenticated_by_record=False, operational_authority=False)


def lineage(db, event, pos):
    parent = event["data"]["previous"]
    if parent is not None:
        row = db.execute("SELECT payload FROM inbox WHERE head=? AND position<?",
                         (parent, pos)).fetchone()
        require(row is not None, "missing-parent")
        prior = decode(row[0], 2048)
        validate(prior)
        require(prior["id"] == parent and prior["subject"] == event["subject"] and
                prior["data"]["index"] + 1 == event["data"]["index"] and
                prior["time"] <= event["time"], "broken-review")
    return parent


def subscriber(db):
    """Require the transaction model used by sqlite3's connection context manager."""
    # In Python 3.12+ autocommit=True turns context manager commit/rollback into
    # no-ops, even after an explicit BEGIN. Never acknowledge an open transaction.
    require(db.row_factory is None and getattr(db, "autocommit", None) is not True,
            "subscriber-transaction-mode")
    main = list(db.execute("PRAGMA database_list"))
    require(len(main) == 1 and main[0][1] == "main" and main[0][2]
            and db.execute("PRAGMA main.journal_mode").fetchone() == ("delete",),
            "private-subscriber-file")


def checkpoint(db, stream, purpose="offline"):
    """Audit every record in one snapshot. The prefix digest needs an independent anchor."""
    require(token(stream), "subscriber-stream")
    subscriber(db)
    owns = not db.in_transaction
    try:
        if owns:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
        require(existing(db, stream, purpose), "missing-subscriber")
        result = state(db, stream, purpose)
        receipt = starting(stream)
        size = 0
        for pos, uid, raw, parent in db.execute(
                "SELECT position,head,payload,parent FROM inbox ORDER BY position"):
            size += 1
            event = decode(raw, 2048)
            validate(event)
            require(pos == size and uid == event["id"] and raw == encode(event)
                    and parent == lineage(db, event, pos), "invalid-record")
            receipt = core.digest([receipt, event])
        require(size == result["total"] and receipt == result["receipt"], "invalid-prefix")
        return result
    finally:
        if owns and db.in_transaction:
            db.rollback()


def accept(db, stream, raw, purpose, deliver=None):
    """Only the separate publisher checkpoint may wait for a bounded broker acknowledgement."""
    require(purpose in ("offline", "publish", "consume") and
            (purpose == "publish") == (deliver is not None), "subscriber-purpose")
    data = parse(raw, stream)
    require(not db.in_transaction, "idle-subscriber-required")
    subscriber(db)
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA synchronous=FULL")
    require(db.execute("PRAGMA synchronous").fetchone() == (2,)
            and db.execute("PRAGMA foreign_keys").fetchone() == (1,), "subscriber-pragmas")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not existing(db, stream, purpose):
            for statement in DDL:
                db.execute(statement)
            db.execute("INSERT INTO stream VALUES(?,?,0,NULL,?)", (stream, purpose, starting(stream)))
            db.execute(f"PRAGMA application_id={APPLICATION}")
            db.execute("PRAGMA user_version=1")
        result = state(db, stream, purpose)
        size, receipt = result["total"], result["receipt"]
        pos = 0
        if data["after"]:
            row = db.execute("SELECT position FROM inbox WHERE head=?", (data["after"],)).fetchone()
            require(row is not None, "missing-page")
            pos = row[0]
        added = 0
        for event in data["events"]:
            pos += 1
            uid, content = event["id"], encode(event)
            known = db.execute("SELECT head,payload FROM inbox WHERE position=?", (pos,)).fetchone()
            if known:
                require(known == (uid, content), "divergent-replay")
                continue
            require(pos == size + 1 and pos <= MAX_EVENTS, "invalid-position")
            parent = lineage(db, event, pos)
            try:
                db.execute("INSERT INTO inbox VALUES(?,?,?,?)", (pos, uid, content, parent))
            except sqlite3.IntegrityError as exc:
                raise ValueError("conflicting-event") from exc
            size = pos
            receipt = core.digest([receipt, event])
            added += 1
        if added:
            db.execute("UPDATE stream SET total=?,cursor=?,receipt=?",
                       (size, data["cursor"], receipt))
            result = state(db, stream, purpose)
        # Reconsuming a prior offset is harmless only after byte-for-byte agreement.
        require(data["more"] or pos == result["total"] or (purpose == "consume" and added == 0),
                "source-behind-subscriber")
        content = encode(data)
        if deliver is not None and added:
            deliver(content)
    require(not db.in_transaction, "uncommitted-page")
    return dict(result, received=len(data["events"]), added=added, page_sha256=sha(content),
                more=data["more"])
