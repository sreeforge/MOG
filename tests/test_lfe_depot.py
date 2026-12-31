"""Exercise replay without touching a container service, network or external database."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lfe import __main__ as cli
from lfe import apple, catalog, depot, events, evidence, oci, runtime, study
from tests.lfe_fixtures import fixed, observations


class ReplayTests(unittest.TestCase):
    def setUp(self):
        private = TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name).resolve()
        self.database = self.root / "local.sqlite3"
        self.doc = study.template(["flexmeasures", "rtc-tools", "citylearn"], alternate=True)
        self.rows = observations(self.doc)
        self.key, self.payload = events.pack(self.doc["projects"], self.rows, study=self.doc)

    def result(self):
        checks = dict(evidence.expected(depot.LAB)["journal"], events=1, deliveries=2, replayed_deliveries=2)
        return depot.record(catalog.identity(depot.LAB), self.key, self.payload, checks)

    def test_guest_can_recompute_every_directory_recipe(self):
        _, package = catalog.recipe(depot.LAB)
        included = dict(catalog.code_files(depot.LAB, package))
        self.assertIn("lfe/amd64/inputs.json", included)
        self.assertIn("lfe/depot.py", included)
        for arch in catalog.PYTHON:
            for key in catalog.select(["all"]):
                _, lock = catalog.recipe(key, arch)
                self.assertIn("lfe/locks/" + key + ".json", included)
                for name, contents in catalog.code_files(key, lock):
                    self.assertEqual(included[name], contents, name)
                self.assertEqual(oci.config(key)["Entrypoint"][-1], "/opt/mog/lfe/worker.py")
        self.assertEqual(oci.config(depot.LAB, True)["Entrypoint"][-1], "/opt/mog/lfe/depot.py")

    def test_accept_complete_selection_and_refuse_recursion(self):
        doc = study.template(["all"])
        rows = observations(doc)
        self.assertEqual(depot.case(*events.pack(doc["projects"], rows, study=doc)), (rows, doc))
        names = ["arras", "rtdip"]
        self.assertEqual(depot.case(*events.pack(names, fixed(names))), (fixed(names), None))
        for lab in ("data-services", "hyphae-apis"):
            with self.subTest(lab=lab), self.assertRaises(ValueError):
                depot.case(*events.pack([lab], fixed([lab])))

    def test_refuse_missing_or_modified_source_before_guest_start(self):
        with patch.object(runtime, "launcher") as launcher:
            with self.assertRaises(ValueError):
                runtime.replay(self.database, self.key, engine="apple", images=self.root)
            self.assertFalse(self.database.exists())
            with events.local(self.database) as db:
                db.enqueue(self.doc["projects"], self.rows, study=self.doc)
                self.assertEqual(db.lookup(self.key), self.payload)
                db.execute("UPDATE mog_lfe_event SET payload='{}'")
            for key in (None, "wrong", self.key, "d" * 64):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    runtime.replay(self.database, key, engine="apple", images=self.root)
            launcher.assert_not_called()

    def test_cli_passes_bytes_only_to_service_lab_and_does_not_acknowledge(self):
        with events.local(self.database) as db:
            db.enqueue(self.doc["projects"], self.rows, study=self.doc)
        opts = cli.arguments().parse_args(["replay", "--engine", "apple", "--database", str(self.database),
                                          "--event", self.key, "--images", str(self.root)])
        expected = self.result()
        with patch.object(apple, "available"), patch.object(runtime.release, "verify_image"), \
                patch.object(apple, "execute", return_value=expected) as launch:
            self.assertEqual(cli.run(opts, BytesIO()), expected)
            launch.assert_called_once_with(depot.LAB, self.root / "data-services.tar", None,
                                           event=(self.key, self.payload))
            launch.return_value = dict(expected, source_acknowledged=True)
            with self.assertRaisesRegex(ValueError, "replay-mismatch"):
                cli.run(opts, BytesIO())
        with events.local(self.database, existing=True) as db:
            self.assertEqual(db.pending(), [(self.key, self.payload)])

    def test_reject_misrouted_or_incomplete_replay_even_with_fresh_digest(self):
        for outcome in (dict(deliveries=1), dict(events=True), dict(clean_shutdown=False),
                        dict(postgres_restart=False), dict(consumer_offsets_verified=False)):
            changed = dict(self.result()["journal"], **outcome)
            with self.subTest(outcome=outcome), self.assertRaises(ValueError):
                depot.verify("arm64", self.key, self.payload,
                             depot.record(catalog.identity(depot.LAB), self.key, self.payload, changed))
        with self.assertRaises(ValueError):
            depot.verify("amd64", self.key, self.payload, self.result())
        with patch.object(apple, "available"), patch.object(apple, "verify_image"), \
                patch.object(apple, "transient") as load:
            for key, req in [("arras", None), (depot.LAB, {})]:
                with self.assertRaises(ValueError):
                    apple.execute(key, self.root, req, event=(self.key, self.payload))
            load.assert_not_called()


if __name__ == "__main__":
    unittest.main()
