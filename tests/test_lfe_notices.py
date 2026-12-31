"""Project source provenance and offline notice delivery, using synthetic terms."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lfe import catalog, notices, study
from lfe.__main__ import arguments, run


class NoticeTests(unittest.TestCase):
    def test_both_platforms_cover_all_direct_sources(self):
        catalog_rows = catalog.catalog(labs=True)
        pins = catalog.decode((catalog.HERE / "notice-lock.json").read_bytes())
        used = set()
        for arch in sorted(catalog.PYTHON):
            for name, row in catalog_rows.items():
                expected = notices.repositories(name, arch)
                self.assertIn(row["repository"] + "@" + row["revision"], expected)
                used.update(expected)
                summary = notices.manifest([name], arch)
                self.assertEqual(summary["projects"], [name])
                self.assertEqual(summary["architecture"], arch)
                self.assertFalse(summary["complete_dependency_review"])
                self.assertEqual(len(summary["files"]), sum(len(pins[k]) for k in expected))
                for item in summary["files"].values():
                    self.assertEqual(item["projects"], [name])
                    self.assertTrue(item["url"].startswith("https://raw.githubusercontent.com/"))
                    self.assertNotIn(" ", item["url"])
        self.assertEqual(used, set(pins))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.output = self.root / "terms"
        self.names = ["cds-customer-data", "rtdip"]
        self.inputs = [b"Test source terms.\n", b"Test acknowledgement.\n"]
        self.keys = [catalog.sha(b) for b in self.inputs]
        self.locks = {k: {"LICENSE": dict(size=len(self.inputs[0]), sha256=self.keys[0])}
                      for name in self.names for k in notices.repositories(name, "arm64")}
        next(iter(self.locks.values()))["NOTICE"] = dict(size=len(self.inputs[1]), sha256=self.keys[1])
        self.source = self.root / "study.json"
        self.source.write_bytes(catalog.encode(study.template(self.names)))

    def write_lock(self):
        (self.root / "notice-lock.json").write_bytes(catalog.encode(self.locks))

    def test_select_download_once_and_verify_without_cache(self):
        self.write_lock()
        with patch.object(notices, "HERE", self.root), patch("socket.socket", side_effect=AssertionError):
            opts = ["--study", str(self.source), "--arch", "arm64"]
            with patch("lfe.supply.prepare", return_value={"objects": 12}), patch(
                    "lfe.supply.remote", side_effect=self.responses()) as remote:
                args = arguments().parse_args(["fetch", *opts, "--cache", str(self.cache), "--with-notices"])
                report = run(args, io.BytesIO())
                self.assertEqual(report["project_notices"]["objects"], 2)
                self.assertEqual(remote.call_count, 2)
            self.assertEqual(notices.prepare(self.names, self.cache), report["project_notices"])
            create = arguments().parse_args(["notices", *opts, "--cache", str(self.cache),
                                             "--output", str(self.output)])
            expected = run(create, io.BytesIO())
            self.assertTrue(expected["verified"])
            self.assertEqual(expected["files"], 3)
            with self.assertRaisesRegex(ValueError, "output-exists"):
                run(create, io.BytesIO())
            for path in self.cache.iterdir():
                path.unlink()
            verify = arguments().parse_args(["verify-notices", *opts, "--directory", str(self.output)])
            self.assertEqual(run(verify, io.BytesIO()), expected)
            with self.assertRaises(ValueError):
                notices.verify(self.names[:1], self.output)
            index = self.output / notices.INDEX
            data = index.read_bytes()
            index.write_bytes(data + b" ")
            with self.assertRaisesRegex(ValueError, "notice-mismatch"):
                run(verify, io.BytesIO())
            index.write_bytes(data)
            unexpected = self.output / "extra"
            unexpected.write_bytes(b"unexpected")
            with self.assertRaisesRegex(ValueError, "notice-file-set"):
                run(verify, io.BytesIO())
            unexpected.unlink()
            original = self.output / next(iter(catalog.decode(data)["files"]))
            outside = self.root / "outside"
            original.rename(outside)
            original.symlink_to(outside)
            with self.assertRaisesRegex(ValueError, "notice-mismatch"):
                run(verify, io.BytesIO())

    def responses(self):
        for data in self.inputs:
            source = io.BytesIO(data)
            source.status = 200
            yield source

    def test_invalid_inputs_publish_nothing(self):
        self.write_lock()
        with patch.object(notices, "HERE", self.root):
            (self.cache / self.keys[0]).write_bytes(self.inputs[0])
            with self.assertRaisesRegex(ValueError, "artifact-mismatch"):
                notices.create(self.names, self.cache, self.output)
            first = next(iter(self.locks.values()))
            first["../outside"] = first.pop("LICENSE")
            self.write_lock()
            with self.assertRaisesRegex(ValueError, "notice-path"):
                notices.create(self.names, self.cache, self.output)
            self.locks.clear()
            self.write_lock()
            with self.assertRaisesRegex(ValueError, "missing-project-notices"):
                notices.create(self.names, self.cache, self.output)
            self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
