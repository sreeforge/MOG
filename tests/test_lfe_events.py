"""Exercise transaction and retry semantics with SQLite and a deterministic broker double."""
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from lfe import events, study
from lfe.catalog import decode, encode
from tests.lfe_fixtures import fixed, observations

PAIR = ["cds-customer-data", "rtdip"]


class Ack:
    def __init__(self, topic, key, offset):
        self._topic = topic
        self._key = key
        self._offset = offset

    def topic(self):
        return self._topic

    def key(self):
        return self._key

    def offset(self):
        return self._offset


class Broker:
    def __init__(self, fail=None):
        self.fail = fail
        self.messages = []

    def produce(self, topic, *, key, value, on_delivery):
        offset = len(self.messages)
        self.messages.append((topic, key.decode("ascii"), value))
        if self.fail == "timeout":
            return
        ack = Ack("unrelated" if self.fail == "topic" else topic,
                  b"other" if self.fail == "key" else key, -1 if self.fail == "offset" else offset)
        on_delivery(self.fail == "error" or None, ack)
        if self.fail == "duplicate":
            on_delivery(None, ack)

    def flush(self, timeout):
        return int(self.fail == "timeout")


class OutboxTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.db = self.base / "test.sqlite"
        self.rows = fixed(PAIR)
        self.doc = study.template(PAIR, alternate=True)
        self.custom = observations(self.doc)

    def test_restart_retry_and_redelivery(self):
        with events.local(self.db) as sender:
            first = sender.enqueue(PAIR, self.rows)
            second = sender.enqueue(PAIR, self.custom, study=self.doc)
            self.assertNotEqual(first["event_id"], second["event_id"])
            self.assertEqual(len(sender.pending(1)), 1)
        self.assertEqual(self.db.stat().st_mode & 0o077, 0)
        with events.local(self.db) as sender:
            self.assertEqual(sender.enqueue(PAIR[::-1], self.rows[::-1]), dict(first, inserted=False))
            self.assertFalse(sender.enqueue(PAIR, self.custom, study=self.doc)["inserted"])
            self.assertEqual(len(sender.pending()), 2)
            broker = Broker()
            self.assertEqual(sender.relay(broker), sorted([first["event_id"], second["event_id"]]))
            self.assertFalse(sender.pending())
            self.assertEqual(sender.relay(broker), [])
        with events.local(self.base / "inbox.sqlite") as inbox:
            self.assertEqual([inbox.accept(*m) for m in broker.messages * 2], [True, True, False, False])
            self.assertEqual(inbox.execute("SELECT COUNT(*) FROM mog_lfe_inbox").fetchone(), (2,))
        with events.local(self.db, existing=True) as sender:
            self.assertFalse(sender.pending())

    def test_failed_delivery_retains_intent(self):
        with events.local(self.db) as sender:
            key = sender.enqueue(PAIR, self.rows)["event_id"]
            for issue in ("key", "topic", "duplicate", "offset", "timeout", "error"):
                with self.subTest(issue=issue), self.assertRaises(ValueError):
                    sender.relay(Broker(fail=issue))
                self.assertEqual(sender.pending()[0][0], key)
            self.assertEqual(sender.relay(Broker()), [key])

    def test_rollback_on_second_write_or_incomplete_transaction(self):
        with events.local(self.db) as journal:
            journal.execute("CREATE TEMP TRIGGER stop_insert BEFORE INSERT ON mog_lfe_outbox "
                            "BEGIN SELECT RAISE(ABORT, 'abort'); END")
            with self.assertRaises(sqlite3.IntegrityError):
                journal.enqueue(PAIR, self.rows)
            self.assertEqual(journal.execute("SELECT COUNT(*) FROM mog_lfe_event").fetchone(), (0,))
            self.assertFalse(journal.pending())
            with journal.transaction():
                with self.assertRaises(ValueError):
                    journal.enqueue(PAIR, self.rows)
            self.assertFalse(journal.db.in_transaction)

    def test_corrupt_envelope_conflicting_replay_and_unexpected_topic(self):
        key, data = events.pack(PAIR, self.custom, study=self.doc)
        envelope = decode(data)
        envelope["study"]["parameters"]["readings_kwh"][0] += 1
        with events.local(self.db) as journal:
            for bad in [b"{}", data + b" ", encode(envelope), data + b"0"*events.MAX_EVENT,
                        b'{"receipts":[null]}', b'{"receipts":[{"project":1}]}']:
                with self.assertRaises(ValueError):
                    journal.accept(events.TOPIC, key, bad)
            with self.assertRaises(ValueError):
                journal.accept(events.TOPIC + ".other", key, data)
            with self.assertRaises(ValueError):
                journal.accept(events.TOPIC, "a"*64, data)
            self.assertTrue(journal.accept(events.TOPIC, key, data))
            journal.execute("UPDATE mog_lfe_inbox SET payload='{}'")
            with self.assertRaises(ValueError):
                journal.accept(events.TOPIC, key, data)

    def test_conflicting_pending_bytes_never_relayed(self):
        with events.local(self.db) as journal:
            journal.enqueue(PAIR, self.rows)
            journal.execute("UPDATE mog_lfe_event SET payload='{}'")
            with self.assertRaises(ValueError):
                journal.enqueue(PAIR, self.rows)
            broker = Broker()
            with self.assertRaises(ValueError):
                journal.relay(broker)
            self.assertEqual(broker.messages, [])
            for invalid in (False, -1, 0, 101, 1.0):
                with self.assertRaises(ValueError):
                    journal.pending(invalid)

    def test_refuse_an_existing_unrelated_or_changed_database(self):
        db = sqlite3.connect(self.db, isolation_level=None)
        db.execute("CREATE TABLE independent (x INTEGER)")
        db.close()
        self.db.chmod(0o600)
        before = self.db.read_bytes()
        with self.assertRaises(ValueError), events.local(self.db):
            self.fail("unrelated file admitted")
        self.assertEqual(self.db.read_bytes(), before)
        other = self.base / "trusted.db"
        with events.local(other) as journal:
            journal.execute("DROP TABLE mog_lfe_inbox")
        with self.assertRaises(ValueError), events.local(other):
            self.fail("incomplete file admitted")

    def test_private_folder_paths_only(self):
        with self.assertRaises(ValueError), events.local(self.db, existing=True):
            self.fail("missing file admitted")
        self.assertFalse(self.db.exists())
        self.base.chmod(0o755)
        with self.assertRaises(ValueError), events.local(self.db):
            self.fail("readable folder admitted")
        self.base.chmod(0o700)
        self.assertFalse(self.db.exists())
        with events.local(self.db):
            pass
        link = self.base / "alias"
        link.symlink_to(self.db)
        with self.assertRaises(ValueError), events.local(link):
            self.fail("symlink admitted")
        link.unlink()
        os.link(self.db, link)
        with self.assertRaises(ValueError), events.local(self.db):
            self.fail("hard link admitted")
        link.unlink()
        self.db.chmod(0o644)
        with self.assertRaises(ValueError), events.local(self.db):
            self.fail("readable file admitted")

    def test_unsupported_database_state(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        for dialect in ("sqlite", "unknown"):
            with self.assertRaises(ValueError):
                events.Journal(db, dialect=dialect)


if __name__ == "__main__":
    unittest.main()
