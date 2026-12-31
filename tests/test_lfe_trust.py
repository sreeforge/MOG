"""Local policy transitions never grant a worker or reviewer cluster privileges."""
import io
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from lfe import approval, trust
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.test_lfe_approval import POLICY, START, REGISTRY, key


class TrustStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.store = self.folder / "policies.sqlite"
        self.source = self.folder / "policy.json"
        self.source.write_bytes(encode(POLICY))
        clock = patch.object(approval, "current", return_value=START)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.parser = arguments()

    def cli(self, *args):
        return run(self.parser.parse_args([str(x) for x in args]), io.BytesIO())

    def change(self, action, previous=None, policy=None):
        args = ["trust-" + action, "--store", self.store]
        if previous:
            args += ["--previous", previous]
        if action in ("init", "rotate"):
            if policy is not None:
                self.source.write_bytes(encode(policy))
            args += ["--policy", self.source]
        return self.cli(*args)

    def test_new_store_is_private_and_review_uses_the_recorded_policy(self):
        first = self.change("init")
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)
        self.assertEqual(first["trust_sha256"], sha(encode(POLICY)))
        self.source.unlink()
        request = ["approval-request", "rtdip", "--registry", REGISTRY, "--directory", self.folder,
                   "--trust-store", self.store]
        with patch("lfe.approval.bundle.verify", return_value={"release_sha256": "a"*64}):
            self.assertEqual(self.cli(*request)["trust_sha256"], first["trust_sha256"])
        stop = self.change("withdraw", first["entry_sha256"])
        with self.assertRaisesRegex(ValueError, "trust-withdrawn"):
            self.cli(*request)
        info = self.change("history")
        self.assertEqual(info["entries"], [first, stop])
        self.assertTrue(info["withdrawn"])
        self.assertNotIn(b"ssh-ed25519", encode(info))

    def test_monotone_target_binding_and_compare_and_set(self):
        head = self.change("init")["entry_sha256"]
        with self.assertRaisesRegex(ValueError, "output-exists"):
            self.change("init")
        new = dict(POLICY, generation=4, revision="mog.lfe-trust/v2", collect=key(3))
        for policy in (POLICY, dict(new, generation=2), dict(new, target="another"), dict(new, collect=key(2))):
            with self.assertRaises(ValueError):
                self.change("rotate", head, policy)
        self.assertEqual(self.change("history")["head"], head)
        next_head = self.change("rotate", head, new)["entry_sha256"]
        with self.assertRaisesRegex(ValueError, "trust-head-changed"):
            self.change("withdraw", head)
        with self.assertRaisesRegex(ValueError, "trust-downgrade"):
            self.change("rotate", next_head, dict(POLICY, generation=5))
        withdrawn = self.change("withdraw", next_head)["entry_sha256"]
        with self.assertRaisesRegex(ValueError, "not-active-policy"):
            self.change("withdraw", withdrawn)
        with self.assertRaisesRegex(ValueError, "trust-generation"):
            self.change("rotate", withdrawn, new)
        self.change("rotate", withdrawn, dict(new, generation=5))
        with trust.active(self.store) as policy:
            self.assertEqual(policy, dict(new, generation=5))

    def test_reject_expired_provisioning_and_hold_database_until_decision(self):
        self.clock.return_value = approval.instant(POLICY["valid_until"])
        with self.assertRaisesRegex(ValueError, "trust-expired"):
            self.change("init")
        self.assertFalse(self.store.exists())
        self.clock.return_value = START
        head = self.change("init")["entry_sha256"]
        with trust.active(self.store):
            writer = sqlite3.connect(self.store, timeout=0)
            try:
                writer.execute("DELETE FROM policies")
                with self.assertRaises(sqlite3.OperationalError):
                    writer.commit()
            finally:
                writer.close()
        self.assertEqual(head, self.change("history")["head"])
        self.clock.return_value = approval.instant(POLICY["valid_until"])
        self.change("withdraw", head)

    def test_deny_history_drift_unrelated_databases_or_links(self):
        self.change("init")
        link = self.folder / "link"
        link.symlink_to(self.store)
        with self.assertRaises(ValueError):
            trust.manage("history", link)
        self.store.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "private-store-required"):
            self.change("history")
        self.store.chmod(0o600)
        db = sqlite3.connect(self.store, isolation_level=None)
        try:
            db.execute("UPDATE policies SET policy=?", (encode(dict(POLICY, generation=42)),))
            with self.assertRaisesRegex(ValueError, "trust-history-mismatch"):
                self.change("history")
            db.execute("CREATE TABLE unrelated(data TEXT)")
            with self.assertRaisesRegex(ValueError, "unexpected-trust-schema"):
                self.change("history")
        finally:
            db.close()

    def test_all_combined_exports_require_active_stores(self):
        head = self.change("init")["entry_sha256"]
        group = ["--input", "doc", "records", "--store-proof", "pack", self.store, "signatures"]
        with patch("lfe.combine.render") as render:
            self.cli("combine", "--expect", "expected.json", *group, *group)
            for _, policy, _ in render.call_args.kwargs["proofs"]:
                self.assertEqual(policy, POLICY)
            render.reset_mock()
            self.change("withdraw", head)
            with self.assertRaisesRegex(ValueError, "trust-withdrawn"):
                self.cli("combine", "--expect", "expected.json", *group, *group)
            render.assert_not_called()
