"""Restart between transfers. All files live in fresh, private test directories."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from copy import deepcopy
from io import BytesIO, StringIO
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from hardware import __main__ as command, edge, examples as ex, workflow
from lfe.catalog import decode, encode
from tests.test_hardware_series import split


def fixture(n=0):
    return workflow.Trial(dict(ex.station(), now=ex.NOW + n)).record()


def cli(args, value=None, expected=0, binary=False):
    output = BytesIO()
    with redirect_stderr(StringIO()):
        assert command.main(args, BytesIO(encode(value)), output) == expected
    return output.getvalue() if expected or binary else decode(output.getvalue())


class Edge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.sender, self.receiver = self.root / "outbox", self.root / "inbox"
        self.config = edge.config("c"*32, "station", "north", "simulated", "outbox", 2)
        edge.create(self.sender, self.config)
        edge.create(self.receiver, dict(self.config, role="inbox"))

    def send(self, op, body=None):
        return edge.operate(self.sender, op, body)

    def receive(self, op, body=None):
        return edge.operate(self.receiver, op, body)

    def test_consecutive_history_is_scoped_and_survives_offline_handoff(self):
        doc = cli(["import"], split("history"))
        view = cli(["replay"], doc)
        record = view["record"]
        with self.assertRaises(ValueError):
            self.send("enqueue", record)
        path, inbox = self.root / "export", self.root / "arrival"
        cfg = edge.config("a"*32, doc["owner"], doc["id"], "observed-export", "outbox", 1)
        edge.create(path, cfg)
        edge.create(inbox, dict(cfg, role="inbox"))
        edge.operate(path, "enqueue", record)
        packet = edge.operate(path, "next")
        ack = edge.operate(inbox, "receive", packet)
        self.assertEqual(edge.operate(inbox, "receive", packet), ack)
        restored = edge.operate(inbox, "backup")["backup"]["packets"][0]["record"]
        self.assertEqual(cli(["replay"], restored), view)
        self.assertEqual(view["report"]["signals"][0]["alarm_seq"], 2)
        self.assertEqual(restored["site"]["series"]["windows"], doc["series"]["windows"])

    def test_dropped_receipt_and_reopen(self):
        doc = fixture()
        self.assertFalse(self.send("enqueue", doc)["duplicate"])
        self.assertTrue(self.send("enqueue", doc)["duplicate"])
        msg = self.send("next")
        receipt = self.receive("receive", msg)
        self.assertEqual(self.receive("receive", self.send("next")), receipt)
        self.assertEqual(self.receive("status")["pending"], 1)
        self.assertEqual(self.send("next"), msg)
        self.assertFalse(self.send("ack", receipt)["duplicate"])
        self.assertTrue(self.send("ack", receipt)["duplicate"])
        self.assertEqual(self.send("status")["through"], 1)
        self.assertIsNone(self.send("next"))

    def test_replay_older_pending_and_recently_acked_record(self):
        earlier = fixture(1)
        self.send("enqueue", earlier)
        self.send("enqueue", fixture(2))
        expected = dict(position=1, duplicate=True)
        self.assertEqual(self.send("enqueue", earlier), expected)
        self.send("ack", self.receive("receive", self.send("next")))
        self.assertEqual(self.send("enqueue", earlier), expected)
        self.assertEqual(self.send("status")["pending"], 1)
        with self.assertRaisesRegex(ValueError, "clock-regression"):
            self.send("enqueue", fixture(0))
        with self.assertRaises(ValueError):
            self.send("enqueue", dict(earlier, site=fixture(0)["site"]))

    def test_no_eviction_or_silent_resequence(self):
        for n in range(2):
            self.send("enqueue", fixture(n))
        with self.assertRaisesRegex(ValueError, "edge-full"):
            self.send("enqueue", fixture(2))
        first, second = self.send("backup")["backup"]["packets"]
        with self.assertRaisesRegex(ValueError, "delivery-order"):
            self.receive("receive", second)
        ack = self.receive("receive", first)
        self.receive("receive", second)
        with self.assertRaisesRegex(ValueError, "receipt-mismatch"):
            self.send("ack", dict(ack, position=2))
        self.assertEqual(self.send("next"), first)
        self.send("ack", ack)
        self.send("ack", self.receive("receive", second))
        self.send("enqueue", fixture(2))
        with self.assertRaisesRegex(ValueError, "edge-full"):
            self.receive("receive", self.send("next"))
        backup = self.receive("backup")
        with self.assertRaisesRegex(ValueError, "archive-receipt"):
            self.receive("archive", "f"*64)
        self.receive("archive", backup["sha256"])
        self.assertEqual(self.receive("status")["through"], 2)
        self.send("ack", self.receive("receive", self.send("next")))
        self.assertEqual(self.receive("status")["position"], 3)

    def test_scope_tampering_and_clock_regression(self):
        self.send("enqueue", fixture(1))
        with self.assertRaisesRegex(ValueError, "clock-regression"):
            self.send("enqueue", fixture(0))
        msg = self.send("next")
        wrong = deepcopy(msg)
        wrong["record"]["head"] = "1"*64
        with self.assertRaisesRegex(ValueError, "packet-receipt"):
            self.receive("receive", wrong)
        with self.assertRaisesRegex(ValueError, "delivery-scope"):
            self.receive("receive", dict(msg, scope="outside"))
        for key, value in (("owner", "other"), ("lane", "modeled"), ("id", "site")):
            failed = fixture()
            failed["site"][key] = value
            with self.assertRaisesRegex(ValueError, "edge-scope"):
                self.send("enqueue", failed)
        self.assertEqual(self.receive("status")["pending"], 0)

    def test_tail_loss_and_atomic_recovery_from_separate_backup(self):
        self.send("enqueue", fixture())
        packet = self.send("next")
        old = self.send("backup")
        with closing(sqlite3.connect(self.sender)) as db, db:
            db.execute("DELETE FROM packets")
        with self.assertRaisesRegex(ValueError, "edge-tip"):
            self.send("status")
        with self.assertRaisesRegex(ValueError, "backup-receipt"):
            edge.create(self.root/"other", self.config, backup=old["backup"], expected="b"*64)
        self.assertFalse((self.root/"other").exists())
        path = self.root / "restored"
        edge.create(path, self.config, backup=old["backup"], expected=old["sha256"])
        self.assertEqual(edge.operate(path, "next"), packet)
        with self.assertRaises(ValueError):
            edge.create(path, self.config)
        self.assertEqual(edge.operate(path, "next"), packet)

    def test_rollback_after_insert_and_during_ack(self):
        with patch("hardware.edge._save", side_effect=sqlite3.OperationalError("full")):
            with self.assertRaises(sqlite3.OperationalError):
                self.send("enqueue", fixture())
        self.assertEqual(self.send("status")["position"], 0)
        self.send("enqueue", fixture())
        entry = self.send("next")
        ack = self.receive("receive", entry)
        original = edge._save

        def interrupted(*args):
            original(*args)
            raise KeyboardInterrupt

        with patch("hardware.edge._save", interrupted), self.assertRaises(KeyboardInterrupt):
            self.send("ack", ack)
        self.assertEqual(self.send("next"), entry)
        self.send("ack", ack)

    def test_serialized_local_writers(self):
        data = fixture()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.send("enqueue", data), range(2)))
        self.assertEqual(sorted(v["duplicate"] for v in results), [False, True])
        self.assertEqual(self.send("status")["position"], 1)

    def test_foreign_file_link_and_permissions(self):
        other = self.root / "other"
        other.symlink_to(self.sender)
        with self.assertRaises(ValueError):
            edge.operate(other, "status")
        unknown = self.root / "foreign"
        with closing(sqlite3.connect(unknown)) as db, db:
            db.execute("CREATE TABLE unrelated (value TEXT)")
        unknown.chmod(0o600)
        before = unknown.read_bytes()
        with self.assertRaisesRegex(ValueError, "schema"):
            edge.operate(unknown, "status")
        self.assertEqual(unknown.read_bytes(), before)
        self.sender.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "edge-permissions"):
            self.send("status")

    def test_cli_local_round_trip(self):
        saw = cli(["demo", "--robot", "QD-08", "--confirm"])
        self.assertTrue(cli(["verify"], saw)["replay_matches"])
        frame = cli(["frame", "Demo"], saw["record"], binary=True)
        self.assertTrue(frame.startswith(b"P5\n"))
        self.assertEqual(len(frame.split(b"\n", 4)[-1]), 640)
        saw["report"]["jobs"][0]["state"] = "other"
        cli(["verify"], saw, expected=2)
        send = lambda op: ["edge", op, str(self.sender)]
        take = lambda op: ["edge", op, str(self.receiver)]
        cli(send("enqueue"), saw["record"])
        entry = cli(send("next"))
        ack = cli(take("receive"), entry)
        cli(send("ack"), ack)
        stored = cli(take("backup"))
        restore = ["edge", "restore", str(self.root/"restart"), "--sha256", stored["sha256"]]
        self.assertEqual(cli(restore, stored)["pending"], 1)
        cli(restore, stored, expected=2)
