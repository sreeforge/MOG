"""Tiny generated OCI archives exercise the packer without a registry or runtime."""
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

from batch import offline_image as image


def base_fixture(architecture="arm64", declared=None, bad_diff=False):
    files = {"oci-layout": b'{"imageLayoutVersion":"1.0.0"}'}

    def put(data, kind):
        key = image.digest(data)
        files[image.blob(key)] = data
        return dict(mediaType=kind, digest=key, size=len(data))

    raw = image.archive({"bin": None})
    layer = put(gzip.compress(raw, mtime=0), image.LAYER)
    config = dict(architecture=architecture, os="linux",
                  config={"Env": ["UNWANTED=marker"], "User": "0", "Cmd": ["unknown"]},
                  rootfs=dict(type="layers", diff_ids=[image.digest(b"" if bad_diff else raw)]))
    manifest = dict(schemaVersion=2, mediaType=image.MANIFEST,
                    config=put(image.encoded(config), image.CONFIG), layers=[layer])
    desc = put(image.encoded(manifest), image.MANIFEST)
    desc["platform"] = {"architecture": declared or architecture, "os": "linux"}
    files["index.json"] = image.encoded(dict(schemaVersion=2, manifests=[desc]))
    return files, desc["digest"], image.blob(layer["digest"])


class ImageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name) / "base.tar"
        self.out = self.base.with_name("worker.tar")
        self.data, self.pin, self.layer = base_fixture()
        self.base.write_bytes(image.archive(self.data))

    def test_deterministic_and_minimal(self):
        raw, meta = image.build(self.base, self.pin)
        self.assertEqual(image.build(self.base, self.pin), (raw, meta))
        self.assertEqual(meta["manifest"], json.loads(self.manifest_blob(raw, meta["index"]))[
            "manifests"][0]["digest"])
        config = json.loads(self.manifest_blob(raw, meta["config"]))["config"]
        self.assertEqual(config["User"], "65532:65532")
        self.assertEqual(config["Cmd"], ["day"])
        self.assertEqual(config["Entrypoint"], ["/usr/local/bin/python3", "-I", "-B", "-S",
                                                "/opt/mog/worker.py"])
        self.assertNotIn(b"UNWANTED", raw)
        layer = self.manifest_blob(raw, meta["application_layer"])
        with tarfile.open(fileobj=io.BytesIO(layer), mode="r:gz") as tar:
            self.assertEqual(tar.getnames(), ["opt/mog", "opt/mog/LICENSE", "opt/mog/worker.py"])
            self.assertEqual(tar.extractfile("opt/mog/worker.py").read(),
                             (image.ROOT / "batch/worker.py").read_bytes())
        self.out.write_bytes(raw)
        self.assertEqual(image.verify(self.base, self.pin, self.out), meta)
        self.out.write_bytes(raw[:-1] + b"x")
        with self.assertRaises(ValueError):
            image.verify(self.base, self.pin, self.out)

    def manifest_blob(self, raw, key):
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            data = tar.extractfile(image.blob(key)).read()
            self.assertEqual(image.digest(data), key)
            return data

    def test_platform_and_diff(self):
        for opts in ({"architecture": "other"}, {"declared": "amd64"}, {"bad_diff": True}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                data, key, _ = base_fixture(**opts)
                self.base.write_bytes(image.archive(data))
                image.build(self.base, key)
        data, key, _ = base_fixture("amd64")
        self.base.write_bytes(image.archive(data))
        self.assertEqual(image.build(self.base, key)[1]["platform"]["architecture"], "amd64")

    def test_wrong_pin_or_corrupt_layer(self):
        for pin in ("latest", image.digest(b"substitute")):
            with self.assertRaises(ValueError):
                image.build(self.base, pin)
        for data in (b"x", b"x" * len(self.data[self.layer])):
            self.data[self.layer] = data
            self.base.write_bytes(image.archive(self.data))
            with self.assertRaises(ValueError):
                image.build(self.base, self.pin)

    def test_unexpected_entries(self):
        for name, kind in (("index.json", tarfile.REGTYPE), ("../unsafe", tarfile.REGTYPE),
                           ("link", tarfile.SYMTYPE)):
            self.base.write_bytes(image.archive(self.data))
            with tarfile.open(self.base, mode="a") as tar:
                item = tarfile.TarInfo(name)
                item.type = kind
                tar.addfile(item)
            with self.assertRaises(ValueError):
                image.build(self.base, self.pin)
        self.data["index.json"] = b'{"schemaVersion":1,' + self.data["index.json"][1:]
        self.base.write_bytes(image.archive(self.data))
        with self.assertRaises(ValueError):
            image.build(self.base, self.pin)

    def test_cli_no_clobber(self):
        cmd = [sys.executable, "-I", "-B", "-S", image.__file__, "build",
               self.base, self.pin, self.out]
        first = subprocess.run(cmd, check=True, capture_output=True)
        original = self.out.read_bytes()
        self.assertEqual(json.loads(first.stdout)["tar"], image.digest(original))
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)
        self.assertEqual(self.out.read_bytes(), original)

    def test_repacked_export(self):
        raw, meta = image.build(self.base, self.pin)
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            files = {n: tar.extractfile(n).read() for n in tar.getnames()}
        files["blobs"] = None
        files["index.json"] = json.dumps(json.loads(files["index.json"]), indent=2).encode()
        self.out.write_bytes(image.archive(files))
        result = image.roundtrip(self.base, self.pin, self.out)
        self.assertEqual(result["manifest"], meta["manifest"])
        self.assertNotEqual(result["repacked_tar"], meta["tar"])
        with self.assertRaises(ValueError):
            image.verify(self.base, self.pin, self.out)
        for key, value in (("index.json", b"{}"), ("another", b"data"), (self.layer, b"x")):
            self.out.write_bytes(image.archive({**files, key: value}))
            with self.assertRaises(ValueError):
                image.roundtrip(self.base, self.pin, self.out)
        del files[self.layer]
        self.out.write_bytes(image.archive(files))
        with self.assertRaises(ValueError):
            image.roundtrip(self.base, self.pin, self.out)
