"""Transactional comparison outbox for SQLite and PostgreSQL, with a Kafka boundary."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import stat

from .catalog import HEX, ROOT, decode, encode, require
from .evidence import compose

TOPIC = "mog.lfe.synthetic.v1"
MAX_EVENT = 1024 * 1024
APPLICATION_ID = int.from_bytes(b"MOGL", "big")
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS mog_lfe_event (
        event_id TEXT PRIMARY KEY CHECK (length(event_id) = 64),
        payload TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS mog_lfe_outbox (
        event_id TEXT PRIMARY KEY REFERENCES mog_lfe_event(event_id),
        delivered INTEGER NOT NULL DEFAULT 0 CHECK (delivered IN (0, 1))
    )""",
    """CREATE TABLE IF NOT EXISTS mog_lfe_inbox (
        event_id TEXT PRIMARY KEY CHECK (length(event_id) = 64),
        payload TEXT NOT NULL
    )""",
)


def pack(names, records, *, study=None):
    records = list(records)
    report = compose(names, records, study=study)
    event = dict(revision="mog.lfe-event/v1", topic=TOPIC, comparison=report,
                 receipts=sorted(records, key=lambda r: r["project"]))
    if study is not None:
        event["study"] = study
    payload = encode(event)
    require(len(payload) <= MAX_EVENT, "event-too-large")
    return report["comparison_sha256"], payload


def unpack(key, payload):
    """Validate the entire envelope and every receipt, including upon redelivery."""
    require(type(key) is str and HEX.fullmatch(key), "event-key")
    event = decode(payload, MAX_EVENT)
    require(isinstance(event, dict) and type(event.get("receipts")) is list and
            0 < len(event["receipts"]) <= 128, "invalid-envelope")
    records = event["receipts"]
    require(all(isinstance(r, dict) and "project" in r for r in records), "invalid-event-record")
    expected = pack([r["project"] for r in records], records, study=event.get("study"))
    require(expected == (key, payload), "event-mismatch")
    return event


class Journal:
    """One trusted connection per caller. Use autocommit and a dedicated, pre-authorized database."""

    def __init__(self, connection, *, dialect):
        require(dialect in ("sqlite", "postgres"), "unsupported-database")
        self.sqlite = dialect == "sqlite"
        self.db = connection
        if self.sqlite:
            require(connection.isolation_level is None, "autocommit-required")
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA trusted_schema=OFF")
        else:
            require(connection.autocommit, "autocommit-required")

    def execute(self, sql, values=()):
        return self.db.execute(sql if self.sqlite else sql.replace("?", "%s"), values)

    @contextmanager
    def transaction(self):
        idle = not self.db.in_transaction if self.sqlite else self.db.info.transaction_status == 0
        require(idle, "already-in-transaction")
        self.execute("BEGIN IMMEDIATE" if self.sqlite else "BEGIN")
        try:
            yield
            self.execute("COMMIT")
        except BaseException:
            self.execute("ROLLBACK")
            raise

    def initialize(self, *, existing=False):
        with self.transaction():
            if self.sqlite:
                app, = self.execute("PRAGMA application_id").fetchone()
                version, = self.execute("PRAGMA user_version").fetchone()
                current = {row[0] for row in self.execute(
                    "SELECT sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
                if existing or current or app or version:
                    require(app == APPLICATION_ID and version == 1 and
                            current == {s.replace("IF NOT EXISTS ", "") for s in SCHEMA},
                            "unrecognized-journal")
                    return
                self.execute(f"PRAGMA application_id={APPLICATION_ID}")
                self.execute("PRAGMA user_version=1")
            for query in SCHEMA:
                self.execute(query)

    def enqueue(self, names, records, *, study=None):
        """Store a complete comparison and its outbox row in one transaction."""
        key, data = pack(names, records, study=study)
        text = data.decode("ascii")
        with self.transaction():
            added = self.execute(
                "INSERT INTO mog_lfe_event(event_id,payload) VALUES(?,?) ON CONFLICT(event_id) DO NOTHING",
                (key, text)).rowcount
            if added == 1:
                self.execute("INSERT INTO mog_lfe_outbox(event_id) VALUES(?)", (key,))
            else:
                row = self.execute(
                    "SELECT payload FROM mog_lfe_event JOIN mog_lfe_outbox USING(event_id) WHERE event_id=?",
                    (key,)).fetchone()
                require(row is not None and row[0] == text, "conflicting-event")
        return dict(event_id=key, inserted=added == 1)

    def lookup(self, key):
        """Take a verified copy for offline replay. Leave delivery state untouched."""
        require(type(key) is str and HEX.fullmatch(key), "event-key")
        row = self.execute(
            "SELECT payload FROM mog_lfe_event JOIN mog_lfe_outbox USING(event_id) WHERE event_id=?",
            (key,)).fetchone()
        require(row is not None, "unknown-event")
        payload = row[0].encode("ascii")
        unpack(key, payload)
        return payload

    def pending(self, limit=10):
        require(type(limit) is int and 1 <= limit <= 100, "invalid-limit")
        rows = self.execute(
            "SELECT event_id,payload FROM mog_lfe_event JOIN mog_lfe_outbox USING(event_id) "
            "WHERE delivered=0 ORDER BY event_id LIMIT ?", (limit,)).fetchall()
        output = []
        for key, text in rows:
            payload = text.encode("ascii")
            unpack(key, payload)
            output.append((key, payload))
        return output

    def _acknowledge(self, key, payload):
        with self.transaction():
            require(self.execute(
                "UPDATE mog_lfe_outbox SET delivered=1 WHERE event_id=? AND EXISTS "
                "(SELECT 1 FROM mog_lfe_event WHERE event_id=? AND payload=?)",
                (key, key, payload.decode("ascii"))).rowcount == 1, "event-changed")

    def relay(self, producer, limit=10):
        """Caller supplies a trusted confluent-kafka Producer configured with acks=all."""
        delivered = []
        for key, payload in self.pending(limit):
            acks = []

            def confirm(error, message, event_id=key, received=acks):
                received.append(error is None and message.topic() == TOPIC and
                                message.key() == event_id.encode("ascii") and message.offset() >= 0)

            producer.produce(TOPIC, key=key.encode("ascii"), value=payload, on_delivery=confirm)
            require(producer.flush(20) == 0 and acks == [True], "broker-unconfirmed")
            self._acknowledge(key, payload)
            delivered.append(key)
        return delivered

    def accept(self, topic, key, payload):
        """Commit a consumer offset only after this call succeeds, even on duplicate delivery."""
        require(topic == TOPIC, "unexpected-topic")
        unpack(key, payload)
        text = payload.decode("ascii")
        with self.transaction():
            inserted = self.execute(
                "INSERT INTO mog_lfe_inbox(event_id,payload) VALUES(?,?) ON CONFLICT(event_id) DO NOTHING",
                (key, text)).rowcount
            row = self.execute("SELECT payload FROM mog_lfe_inbox WHERE event_id=?", (key,)).fetchone()
            require(row is not None and row[0] == text, "conflicting-replay")
        return inserted == 1


@contextmanager
def local(path, *, existing=False):
    """Create or reopen a private SQLite journal outside the checkout."""
    path = Path(path).absolute()
    folder = path.parent
    require(path.resolve() == path and not path.is_relative_to(ROOT) and folder.is_dir()
            and folder.stat().st_uid == os.getuid() and not folder.stat().st_mode & 0o077,
            "private-folder-required")
    created = not path.exists()
    if created:
        require(not existing, "missing-database")
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    state = path.lstat()
    require(stat.S_ISREG(state.st_mode) and state.st_uid == os.getuid() and
            state.st_nlink == 1 and not state.st_mode & 0o077, "private-database-required")
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    try:
        journal = Journal(db, dialect="sqlite")
        journal.initialize(existing=not created)
        yield journal
    finally:
        db.close()
