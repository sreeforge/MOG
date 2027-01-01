"""Small offline FIFO for evidence. There is no network sender or equipment work queue."""
from contextlib import closing, contextmanager
import os
from pathlib import Path
import re
import sqlite3

from lfe.catalog import ROOT, decode, encode, require, sha
from .values import (LANES, MAX_INPUT, RECORD, choice, code, digest, fields, hash_value,
                     integer, items)
from .workflow import restore

STREAM = "mog.hardware-edge/v1"
DELIVERY = "mog.hardware-delivery/v1"
RECEIPT = "mog.hardware-ack/v1"
BACKUP = "mog.hardware-backup/v1"
MAX_DEPTH = 16
MAX_BACKUP = 2 * 1024 * 1024
LIMIT = MAX_INPUT + 1024
DDL = ("CREATE TABLE state (single INTEGER PRIMARY KEY CHECK(single=1), data BLOB NOT NULL, "
       "checksum TEXT NOT NULL)",
       "CREATE TABLE packets (position INTEGER PRIMARY KEY, data BLOB NOT NULL)")
START = dict(position=0, receipt=None, record=None, now=0)


def config(stream, owner, site, lane, role, depth=8):
    require(type(stream) is str and re.fullmatch("[0-9a-f]{32}", stream), "stream-identity")
    return dict(revision=STREAM, stream=stream, owner=code(owner), site=code(site),
                lane=choice(lane, LANES, "stream-lane"), role=choice(role, ("outbox", "inbox"),
                "stream-role"), depth=integer(depth, 1, MAX_DEPTH, "queue-depth"))


def _scope(settings):
    return digest({k: settings[k] for k in ("revision", "stream", "owner", "site", "lane")})


def _cursor(entry):
    return dict(position=entry["position"], receipt=entry["sha256"],
                record=entry["record"]["head"], now=entry["record"]["site"]["now"])


def _receipt(scope, cursor):
    return dict(revision=RECEIPT, scope=scope, position=cursor["position"], sha256=cursor["receipt"])


def _validated_record(settings, record):
    require(type(record) is dict and record.get("revision") == RECORD, "edge-record")
    doc = record.get("site")
    require(type(doc) is dict and doc.get("owner") == settings["owner"]
            and doc.get("id") == settings["site"] and doc.get("lane") == settings["lane"],
            "edge-scope")
    return restore(record).record()


def _packet(settings, cursor, record):
    return _delivery(settings, cursor, _validated_record(settings, record))


def _delivery(settings, cursor, record):
    require(record["site"]["now"] >= cursor["now"], "edge-clock-regression")
    require(cursor["position"] < 2**53 - 1, "edge-position-exhausted")
    body = dict(revision=DELIVERY, scope=_scope(settings), position=cursor["position"] + 1,
                previous=cursor["receipt"], record=record)
    require(len(encode(body)) <= MAX_INPUT, "packet-size")
    return dict(body, sha256=digest(body))


def _validate(meta, packets):
    fields(meta, "config base", "edge-metadata")
    cfg = fields(meta["config"], "revision stream owner site lane role depth", "edge-settings")
    require(config(**{k: v for k, v in cfg.items() if k != "revision"}) == cfg, "edge-revision")
    cursor = fields(meta["base"], "position receipt record now", "edge-base")
    integer(cursor["position"], 0, 2**53-1, "edge-offset")
    integer(cursor["now"], 0, 4102444799999, "edge-clock")
    if cursor["position"]:
        hash_value(cursor["receipt"])
        hash_value(cursor["record"])
    else:
        require(cursor == START, "edge-initial")
    for entry in items(packets, cfg["depth"], "edge-capacity"):
        require(type(entry) is dict and encode(entry) == encode(_packet(cfg, cursor, entry.get("record"))),
                "edge-chain")
        cursor = _cursor(entry)
    return cursor


def _path(name, new):
    path = Path(name).absolute()
    require(path.parent.is_dir() and not path.is_relative_to(ROOT) and
            not path.is_symlink() and path.parent.resolve() == path.parent
            and path.parent.stat().st_uid == os.geteuid() and path.parent.stat().st_mode & 0o077 == 0,
            "edge-private-directory")
    require(not path.exists() if new else path.is_file(), "edge-new-path" if new else "edge-path")
    for suffix in ("", "-journal", "-wal", "-shm"):
        p = Path(str(path) + suffix)
        require(not p.is_symlink(), "edge-link")
        if p.exists():
            st = p.stat()
            require(not new and p.is_file() and st.st_nlink == 1 and st.st_uid == os.geteuid() and
                    st.st_mode & 0o077 == 0 and st.st_size <= 8*MAX_BACKUP, "edge-permissions")
    return path


@contextmanager
def _transaction(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=2)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete", "edge-journal")
        require(db.execute("PRAGMA synchronous").fetchone()[0] == 2, "edge-durability")
        db.execute("PRAGMA max_page_count=2048")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise


def _save(db, meta, tip):
    raw = encode(dict(meta=meta, tip=tip))
    db.execute("INSERT OR REPLACE INTO state VALUES (1,?,?)", (raw, sha(raw)))


def _load(db):
    ddl = db.execute("SELECT sql FROM sqlite_schema ORDER BY sql LIMIT 3").fetchall()
    require(ddl == [(s,) for s in sorted(DDL)], "edge-schema")
    rows = db.execute("SELECT data,checksum FROM state LIMIT 2").fetchall()
    require(len(rows) == 1 and type(rows[0][0]) is bytes and sha(rows[0][0]) == rows[0][1],
            "edge-metadata")
    state = fields(decode(rows[0][0], 4096), "meta tip", "edge-state")
    meta = state["meta"]
    packets = []
    for n, raw in db.execute("SELECT position,data FROM packets ORDER BY position LIMIT ?",
                             (MAX_DEPTH + 1,)):
        obj = decode(raw, LIMIT)
        require(type(obj) is dict and obj.get("position") == n and encode(obj) == raw, "edge-row")
        packets.append(obj)
    cursor = _validate(meta, packets)
    require(encode(cursor) == encode(state["tip"]), "edge-tip")
    return meta, packets, cursor


def create(name, settings, *, backup=None, expected=None):
    """Restore only into an unused path and check an independently retained receipt first."""
    meta, packets = dict(config=settings, base=START), []
    if backup is not None:
        fields(backup, "revision meta packets", "backup-fields")
        require(hash_value(expected) == digest(backup) and backup["revision"] == BACKUP,
                "backup-receipt")
        meta, packets = backup["meta"], backup["packets"]
    tip = _validate(meta, packets)
    require(encode(meta["config"]) == encode(settings), "restore-scope")
    path = _path(name, True)
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with _transaction(path) as db:
        for sql in DDL:
            db.execute(sql)
        _save(db, meta, tip)
        db.executemany("INSERT INTO packets VALUES (?,?)", [(p["position"], encode(p)) for p in packets])
        _load(db)
    return operate(name, "status")


def operate(name, op, body=None):
    """Exactly one transaction. A gap, lost receipt, full store or corrupt chain never drops data."""
    with _transaction(_path(name, False)) as db:
        meta, packets, tip = _load(db)
        cfg, base = meta["config"], meta["base"]
        scope, role = _scope(cfg), cfg["role"]
        if op == "status":
            return dict(scope=scope, role=role, depth=cfg["depth"], pending=len(packets),
                        position=tip["position"], through=base["position"], tip=tip["receipt"],
                        payload_bytes=sum(len(encode(x)) for x in packets))
        if op in ("backup", "archive"):
            snapshot = dict(revision=BACKUP, meta=meta, packets=packets)
            if op == "backup":
                return dict(backup=snapshot, sha256=digest(snapshot))
            require(role == "inbox" and packets and hash_value(body) == digest(snapshot),
                    "archive-receipt")
            _save(db, dict(meta, base=tip), tip)
            db.execute("DELETE FROM packets WHERE position <= ?", (tip["position"],))
            return dict(through=tip["position"], archived=body)
        if op == "next":
            require(role == "outbox", "outbox-only")
            return packets[0] if packets else None
        if op == "ack":
            require(role == "outbox", "outbox-only")
            if base["position"] and encode(body) == encode(_receipt(scope, base)):
                return dict(through=base["position"], duplicate=True)
            require(bool(packets), "no-pending-receipt")
            head = _cursor(packets[0])
            require(encode(body) == encode(_receipt(scope, head)), "receipt-mismatch")
            _save(db, dict(meta, base=head), tip)
            db.execute("DELETE FROM packets WHERE position=?", (head["position"],))
            return dict(through=head["position"], duplicate=False)
        if op == "enqueue":
            require(role == "outbox", "outbox-only")
            record = _validated_record(cfg, body)
            for cursor in [base] + [_cursor(x) for x in packets]:
                if cursor["record"] == record["head"]:
                    return dict(position=cursor["position"], duplicate=True)
            entry = _delivery(cfg, tip, record)
        else:
            require(role == "inbox" and op == "receive", "inbox-only")
            fields(body, "revision scope position previous record sha256", "delivery-fields")
            require(body["scope"] == scope and body["revision"] == DELIVERY, "delivery-scope")
            require(body["sha256"] == digest({k: v for k, v in body.items() if k != "sha256"}),
                    "packet-receipt")
            for cursor in [base] + [_cursor(x) for x in packets]:
                if cursor["position"] == body["position"] and cursor["receipt"] == body["sha256"]:
                    return _receipt(scope, cursor)
            entry = _packet(cfg, tip, body["record"])
            require(encode(body) == encode(entry), "delivery-order")
        require(len(packets) < cfg["depth"], "edge-full")
        db.execute("INSERT INTO packets VALUES (?,?)", (entry["position"], encode(entry)))
        _save(db, meta, _cursor(entry))
        if op == "receive":
            return _receipt(scope, _cursor(entry))
        return dict(position=entry["position"], duplicate=False)
