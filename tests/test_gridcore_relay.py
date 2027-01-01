"""Uncertain delivery, database commit, offset failure, replay and independent checkpoints."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

from energy import examples
from gridcore import changes, relay, workspace
from lfe.catalog import decode, encode
from postgres import qualification as client


class Packet:
    def __init__(self, stream, raw, offset=0):
        self.stream, self.raw, self.number = stream, raw, offset

    def key(self):
        return self.stream.encode()

    def topic(self):
        return relay.topic(self.stream)

    def value(self):
        return self.raw

    def offset(self):
        return self.number

    def error(self):
        return None

    def partition(self):
        return 0


class Producer:
    def __init__(self, outcome="ok"):
        self.outcome = outcome
        self.sent = []

    def produce(self, topic, partition, key, value, on_delivery):
        if self.outcome == "backpressure":
            raise BufferError
        packet = Packet(key.decode(), value)
        if topic != packet.topic() or partition != 0:
            raise ValueError("wrong-topic")
        self.sent.append(packet)
        if self.outcome == "timeout":
            return
        if self.outcome == "wrong":
            packet.stream = "f" * 64
        on_delivery("failure" if self.outcome == "error" else None, packet)
        if self.outcome == "extra":
            on_delivery(None, packet)

    def flush(self, seconds):
        return int(self.outcome == "pending")


class Consumer:
    def __init__(self, failure=False):
        self.commits = 0
        self.failure = failure

    def commit(self, message, asynchronous):
        self.commits += 1
        if asynchronous:
            raise ValueError("async")
        return [SimpleNamespace(offset=message.offset() + 1, error=self.failure or None,
                                partition=message.partition(), topic=message.topic())]


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        app = workspace.Workspace(self.root / "source", client.ORIGIN, "a", "1" * 32,
                                   {"sam": ("a", "analyst")}, lambda: examples.RECORDED + 7)
        self.stream = app.stream
        token = client.login(app, "sam")
        case = examples.example("compute")

        def capture(i):
            code = client.invoke(app, "sam", "energy/cases", case, token, key=client.KEY + str(i))[0]
            self.assertEqual(code, 201)
            return encode(client.invoke(app, "sam", "energy/changes", session=token)[1])

        self.first, self.both = capture(1), capture(2)
        self.store = self.root / "checkpoint"
        self.db = sqlite3.connect(self.store)
        self.addCleanup(self.db.close)

    def test_negative_uncertain_and_lost_ack(self):
        for result in ("error", "wrong", "timeout", "pending", "extra", "backpressure"):
            with self.assertRaises((ValueError, BufferError)):
                relay.publish(self.db, self.stream, self.first, Producer(result))
            self.assertFalse(self.db.in_transaction)
            self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (0,))
        sender = Producer()
        relay.publish(self.db, self.stream, self.first, sender)
        with self.assertRaises(ValueError):
            relay.publish(self.db, self.stream, self.both, Producer("timeout"))
        with closing(sqlite3.connect(self.store)) as other:
            saved = changes.checkpoint(other, self.stream, "publish")
            self.assertEqual(saved["cursor"], decode(self.first)["cursor"])
            self.assertEqual(relay.publish(other, self.stream, self.both, sender)["added"], 1)
        self.assertEqual(relay.publish(self.db, self.stream, self.both, sender)["added"], 0)
        self.assertEqual(len(sender.sent), 2)

    def test_offset_after_commit_even_if_ack_fails(self):
        message = Packet(self.stream, self.first)
        with self.assertRaisesRegex(ValueError, "unconfirmed-offset"):
            relay.consume(self.db, self.stream, message, Consumer(failure=True))
        consumer = Consumer()
        with closing(sqlite3.connect(self.store)) as db:
            self.assertEqual(changes.checkpoint(db, self.stream, "consume")["total"], 1)
            self.assertEqual(relay.consume(db, self.stream, message, consumer)["added"], 0)
            ack = relay.consume(db, self.stream, Packet(self.stream, self.both, 1), consumer)
            self.assertEqual((ack["added"], ack["total"], ack["next_offset"]), (1, 2, 2))
            message.number = 2
            self.assertEqual(relay.consume(db, self.stream, message, consumer)["cursor"], ack["cursor"])
        self.assertEqual(consumer.commits, 3)

    def test_no_broker_acknowledgement_without_durable_commit_mode(self):
        msg = Packet(self.stream, self.first)
        consumer, producer = Consumer(), Producer()
        with closing(sqlite3.connect(":memory:")) as volatile:
            for db in (volatile, self.db):
                if db is self.db:
                    db.execute("PRAGMA journal_mode=OFF")
                with self.assertRaisesRegex(ValueError, "subscriber-file"):
                    relay.consume(db, self.stream, msg, consumer)
                with self.assertRaisesRegex(ValueError, "subscriber-file"):
                    relay.publish(db, self.stream, self.first, producer)
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("ATTACH DATABASE ':memory:' AS other")
        with self.assertRaisesRegex(ValueError, "subscriber-file"):
            relay.consume(self.db, self.stream, msg, consumer)
        self.db.execute("DETACH DATABASE other")
        if hasattr(self.db, "autocommit"):
            self.db.autocommit = True
            with self.assertRaisesRegex(ValueError, "transaction-mode"):
                relay.consume(self.db, self.stream, msg, consumer)
        self.assertEqual((consumer.commits, producer.sent), (0, []))
        self.assertFalse(self.db.in_transaction)

    def test_failed_sqlite_commit_prevents_offset_acknowledgement(self):
        consumer = Consumer()
        msg = Packet(self.stream, self.first)
        self.db.execute("PRAGMA busy_timeout=0")
        with closing(sqlite3.connect(self.store)) as reader:
            # A separate reader prevents a rollback-journal writer from committing.
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM sqlite_schema").fetchall()
            with self.assertRaises(sqlite3.OperationalError):
                relay.consume(self.db, self.stream, msg, consumer)
            self.assertEqual(consumer.commits, 0)
            self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (0,))
        self.assertEqual(relay.consume(self.db, self.stream, msg, consumer)["added"], 1)
        self.assertEqual(consumer.commits, 1)

    def test_wrong_subscription_and_poison_never_commit(self):
        consumer = Consumer()
        for msg in [Packet("f" * 64, self.first), Packet(self.stream, b"{}"),
                    Packet(self.stream, self.first, -1), None]:
            with self.assertRaises(ValueError):
                relay.consume(self.db, self.stream, msg, consumer)
        relay.publish(self.db, self.stream, self.first, Producer())
        with self.assertRaisesRegex(ValueError, "wrong-subscriber"):
            relay.consume(self.db, self.stream, Packet(self.stream, self.first), consumer)
        self.assertEqual(consumer.commits, 0)

    def test_corrupt_last_record(self):
        changes.project(self.db, self.stream, self.first)
        with self.db:
            self.db.execute("UPDATE inbox SET payload=?", (b'{}',))
        with self.assertRaises(ValueError):
            changes.checkpoint(self.db, self.stream)

    def test_receipts_span_page_boundaries_and_detect_old_damage(self):
        changes.project(self.db, self.stream, self.first)
        expected = changes.project(self.db, self.stream, self.both)
        with closing(sqlite3.connect(self.root / "resegmented")) as target:
            result = relay.consume(target, self.stream, Packet(self.stream, self.both), Consumer())
            self.assertEqual(result["receipt"], expected["receipt"])
            self.assertEqual(changes.checkpoint(target, self.stream, "consume")["total"], 2)
        old = decode(self.first)["events"][0]
        old["subject"] = "d" * 64
        with self.db:
            self.db.execute("UPDATE inbox SET payload=? WHERE position=1", (encode(old),))
        with self.assertRaisesRegex(ValueError, "invalid-prefix"):
            changes.checkpoint(self.db, self.stream)
        self.assertFalse(self.db.in_transaction)
        with self.db:
            self.db.execute("DELETE FROM inbox WHERE position=2")
        with self.assertRaisesRegex(ValueError, "invalid-checkpoint"):
            changes.project(self.db, self.stream, self.both)

    def test_new_inbox_survives_first_page_refusal(self):
        path = self.root / "initial"
        args = [sys.executable, "-B", "-S", "-m", "gridcore", "consume",
                "--new", "--stream", self.stream, "--inbox", str(path)]
        missing = decode(self.first)
        event = missing["events"][0]
        event["type"] = "org.mog.review.note.v1"
        event["data"].update(index=1, previous="f" * 64)
        result = subprocess.run(args, input=encode(missing), capture_output=True)
        self.assertEqual((result.returncode, result.stdout), (2, b""))
        self.assertFalse(path.exists())
        self.assertEqual(subprocess.run(args, input=self.first, capture_output=True).returncode, 0)

    def test_operational_cursor_command_and_no_overwrite(self):
        path = self.root / "operator.db"
        argv = [sys.executable, "-B", "-S", "-m", "gridcore"]
        args = ["--inbox", str(path), "--stream", self.stream]
        cmd = [*argv, "consume", "--new", *args]
        ack = decode(subprocess.run(cmd, input=self.first, capture_output=True, check=True).stdout)
        before = path.read_bytes()
        self.assertEqual(subprocess.run(cmd, input=self.both, capture_output=True).returncode, 2)
        self.assertEqual(path.read_bytes(), before)
        actual = subprocess.run([*argv, "checkpoint", *args], capture_output=True, check=True)
        self.assertEqual(decode(actual.stdout)["cursor"], ack["cursor"])
        for receipt, expected in [(ack["receipt"], 0), ("e" * 64, 2)]:
            checked = subprocess.run([*argv, "checkpoint", *args, "--receipt", receipt],
                                     capture_output=True)
            self.assertEqual(checked.returncode, expected)
        self.assertEqual(path.read_bytes(), before)
