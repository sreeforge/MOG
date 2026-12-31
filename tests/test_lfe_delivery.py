"""Exercise the offline builder using tiny invented inputs and no container service."""
from contextlib import ExitStack
import io
import json
from pathlib import Path
import stat
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import Request
import zipfile

from batch import offline_image
from lfe import bases, bundle, catalog, inventory, kubernetes, layers, oci, release, study, supply
from lfe.catalog import decode, sha
from tests.test_offline_image import base_fixture


class Response(io.BytesIO):
    status = 200


def artifact(data):
    return dict(size=len(data), sha256=sha(data), url="https://files.pythonhosted.org/files/synthetic-1.0-py3-none-any.whl")


class OfflinePackageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.cache = self.root / "store"
        self.cache.mkdir(mode=0o700)

    def fixture(self, **opts):
        """Mock only the trusted release metadata. Exercise the real readers and writers."""
        files, manifest, _ = base_fixture(**opts)
        for path, data in files.items():
            if path.startswith("blobs/sha256/"):
                (self.cache / Path(path).name).write_bytes(data)
        source = b"synthetic definition"
        (self.cache / sha(source)).write_bytes(source)
        base = {"repository": "library/python", "name": "test", "manifest": manifest,
                "bytes": len(files[offline_image.blob(manifest)])}
        stack = self.enter_context()
        for module in (supply, bases):
            stack.enter_context(patch.object(module, "definitions", return_value={"python": base}))
        row, lock = catalog.recipe("cds-registration")
        lock["inputs"] = {"sample": dict(artifact(source), format="file", target="data/spec.md")}
        for module in (supply, oci, catalog):
            stack.enter_context(patch.object(module, "recipe", return_value=(row, lock)))
        return row["id"]

    def enter_context(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        return stack

    def test_build_review_measures_candidate_without_updating_release(self):
        name = self.fixture()
        pin_file = self.root / "images.json"
        pin_file.write_text("{}")
        with patch.object(release, "platform_files", return_value=self.root), \
             patch("socket.socket", side_effect=AssertionError("network")):
            before = set(self.cache.iterdir())
            result = release.review([name], cache=self.cache)
            self.assertTrue(result["rebuilt"])
            self.assertFalse(result["approved"] or result["qualified"])
            self.assertEqual(pin_file.read_text(), "{}")
            self.assertEqual(before, set(self.cache.iterdir()))
            entry = result["projects"][name]
            self.assertEqual(entry["recipe"], "missing")
            self.assertFalse(entry["matches_pin"])
            pin = entry["candidate"]
            with self.assertRaisesRegex(ValueError, "missing-image-pin"):
                release.release(name)
            pin_file.write_bytes(catalog.encode({name: pin}))
            self.assertEqual(release.release(name), pin)
            self.assertTrue(release.review([name], cache=self.cache)["projects"][name]["matches_pin"])
            for key, value, state in (("tar", "sha256:" + "0" * 64, "current"),
                                      ("recipe_sha256", "0" * 64, "changed")):
                old = catalog.encode({name: dict(pin, **{key: value})})
                pin_file.write_bytes(old)
                review = release.review([name], cache=self.cache)["projects"][name]
                self.assertEqual(review, dict(recipe=state, recipe_sha256=pin["recipe_sha256"],
                                             candidate=pin, matches_pin=False))
                self.assertEqual(pin_file.read_bytes(), old)
            with self.assertRaisesRegex(ValueError, "stale-image"):
                release.release(name)
            self.assertEqual(list(self.root.glob("*.tar")), [])

    def test_recipe_review_requires_no_cache_and_rejects_partial_builds(self):
        from lfe.__main__ import arguments, run
        with patch("socket.socket", side_effect=AssertionError("network")), patch.object(
                release, "build", side_effect=AssertionError("unexpected build")):
            for arch in catalog.PYTHON:
                args = arguments().parse_args(["review-build", "--arch", arch, "all"])
                review = run(args, io.BytesIO())
                self.assertFalse(review["rebuilt"] or review["approved"])
                self.assertEqual(sorted(review["projects"]), catalog.select(["all"]))
                for entry in review["projects"].values():
                    self.assertEqual(entry["recipe"], "current")
                    self.assertNotIn("matches_pin", entry)
            with self.assertRaises((ValueError, FileNotFoundError)):
                release.review(["arras"], cache=self.cache)
            with self.assertRaisesRegex(ValueError, "unknown-project"):
                release.review(["unknown-component"])

    def test_offline_base_and_normalized_worker(self):
        name = self.fixture()
        with patch("socket.socket", side_effect=AssertionError("network")):
            self.assertEqual(supply.prepare([name], self.cache)["objects"], 4)
            a, b = self.root / "a.tar", self.root / "b.tar"
            meta = oci.build(name, None, self.cache, a)
            self.assertEqual(oci.build(name, None, self.cache, b), meta)
            self.assertEqual(a.read_bytes(), b.read_bytes())
        self.assertEqual(meta["tar"], "sha256:" + layers.file_hash(a))
        with tarfile.open(a) as image:
            for digest in [meta["manifest"], meta["config"], meta["index"], *meta["layers"]]:
                data = image.extractfile(offline_image.blob(digest)).read()
                self.assertEqual("sha256:" + sha(data), digest)
            config = json.load(image.extractfile(offline_image.blob(meta["config"])))["config"]
            self.assertEqual(config, oci.config(name))
            self.assertEqual(config["User"], "65532:65532")
            self.assertNotIn("UNWANTED=marker", config["Env"])
            packed = image.extractfile(offline_image.blob(meta["layers"][-1])).read()
        with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as code:
            self.assertEqual(json.load(code.extractfile("opt/mog/component.json")), catalog.identity(name))
            self.assertIn("opt/mog/lfe/checks/cds_registration.py", code.getnames())
            self.assertNotIn("opt/mog/lfe/checks/data_services.py", code.getnames())
            self.assertTrue(all(item.mode == 0o444 for item in code))
        with self.assertRaises(FileExistsError):
            oci.build(name, None, self.cache, a)

    def test_reject_other_platform_and_modification(self):
        self.fixture(architecture="amd64")
        with self.assertRaises(ValueError):
            bases.cached_base(self.cache, "python")

    def test_reject_uncompressed_layer_mismatch(self):
        self.fixture(bad_diff=True)
        with self.assertRaises(ValueError):
            bases.cached_base(self.cache, "python")

    def test_publish_verified_only_and_never_overwrite(self):
        name = self.fixture()
        pin = oci.build(name, None, self.cache, self.root / "test.tar")
        dest = self.root / "export"
        with patch.object(release, "release", return_value=dict(pin, tar="sha256:" + "a"*64)):
            with self.assertRaises(ValueError):
                release.package(name, self.cache, dest)
            self.assertEqual(list(dest.iterdir()), [])
        pin.pop("project")
        with patch.object(release, "release", return_value=pin):
            meta = release.package(name, self.cache, dest)
            path = dest / (name + ".tar")
            self.assertEqual(release.verify_image(name, path)["manifest"], meta["manifest"])
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            with self.assertRaises(ValueError):
                release.package(name, self.cache, dest)
            raw = path.read_bytes()
            path.write_bytes(raw[:-1] + b"x")
            with self.assertRaises(ValueError):
                release.verify_image(name, path)

    def test_download_is_content_addressed_atomic_and_offline_on_hit(self):
        body = b"invented bytes"
        spec = artifact(body)
        for content in (body[:-1], body + b"x", b"x" * len(body)):
            with patch.object(supply, "remote", return_value=Response(content)), self.assertRaises(ValueError):
                supply.download(self.cache, spec, spec["url"])
            self.assertEqual(list(self.cache.iterdir()), [])
        with patch.object(supply, "remote", return_value=Response(body)) as get:
            path = supply.download(self.cache, spec, spec["url"])
            self.assertEqual(supply.download(self.cache, spec, spec["url"]), path)
            self.assertEqual(get.call_count, 1)
        self.assertEqual(path.name, sha(body))
        path.write_bytes(b"x" * len(body))
        with self.assertRaises(ValueError):
            supply.download(self.cache, spec, spec["url"])

    def test_symlinks_unexpected_paths_and_invalid_pins(self):
        value = b"synthetic value"
        target = self.root / "fake"
        target.write_bytes(value)
        (self.cache / sha(value)).symlink_to(target)
        with self.assertRaises(ValueError):
            layers.verified(self.cache, artifact(value))
        for path in [catalog.ROOT, catalog.HERE, self.cache / "..", self.cache / "missing"]:
            with self.assertRaises(ValueError):
                supply.directory(path)
        for size in [0, -1, True, 1.1, layers.MAX_MEMBER + 1]:
            with self.assertRaises(ValueError):
                supply.item_check(dict(artifact(value), size=size))
        for name in ["/etc/hosts", "lib/../a", "a//b", "a/.wh.old", "a/.", "x\\y", "x\x00", ""]:
            with self.assertRaises(ValueError):
                layers.clean(name)

    def test_reject_unexpected_origins_and_redirects(self):
        for url in ["http://github.com/a", "https://github.com.example.org/a",
                    "https://name@github.com/a", "https://github.com:443/a", "file:///tmp/a",
                    "https://github.com/a#b", "https://github.com/a b", "https://github.com/a\\b"]:
            with self.assertRaises(ValueError):
                supply.safe_url(url, supply.ORIGINS)
        source = Request("https://registry-1.docker.io/v2/library/python/")
        source.add_unredirected_header("Authorization", "Bearer synthetic-test")
        handler = supply.PublicRedirects()
        target = handler.redirect_request(source, None, 302, "", {}, "https://production.cloudflare.docker.com/blob")
        self.assertFalse(target.has_header("Authorization"))
        with self.assertRaises(ValueError):
            handler.redirect_request(source, None, 302, "", {}, "https://elsewhere.invalid/blob")

    def test_archive_collisions_architecture_and_wheel_links(self):
        with layers.layer(self.root / "test.tgz") as writer:
            writer.put("a/b", b"ok")
            for path in ("a", "a/b", "a/b/c"):
                with self.assertRaises(ValueError):
                    writer.put(path, b"collision")
            with self.assertRaises(ValueError):
                writer.put("foreign", b"\x7fELF" + b"\x00" * 30)
            file = self.root / "fixture.whl"
            with zipfile.ZipFile(file, "w") as wheel:
                wheel.writestr("test.dist-info/METADATA", "Name: test")
                wheel.writestr("test.pth", "print('ignored')")
                link = zipfile.ZipInfo("link")
                link.external_attr = (stat.S_IFLNK | 0o777) << 16
                wheel.writestr(link, "destination")
            with self.assertRaises(ValueError):
                writer.wheel(file)
            self.assertNotIn("opt/lfe/python/test.pth", writer.names)

    def bundle_fixture(self, arch="arm64"):
        name = self.fixture(architecture=arch)
        names = sorted([name, "cds-customer-data"])
        stack = self.enter_context()
        stack.enter_context(patch.object(inventory, "recipe", catalog.recipe))
        stack.enter_context(patch.object(inventory, "definitions", bases.definitions))
        images = self.root / "images"
        images.mkdir()
        pins = {}
        for key in names:
            meta = oci.build(key, None, self.cache, images / (key + ".tar"), arch=arch)
            pins[key] = {k: meta[k] for k in
                         ("manifest", "index", "tar", "bytes", "recipe_sha256", "architecture")}

        def pin(key, platform=catalog.ARCH):
            self.assertEqual(platform, arch)
            return pins[key]
        for module in (release, inventory, kubernetes):
            stack.enter_context(patch.object(module, "release", side_effect=pin))
        stack.enter_context(patch("socket.socket", side_effect=AssertionError("network")))
        return names, images, pins

    def test_transfer_is_deduplicated_reproducible_and_verifiable_offline(self):
        names, images, pins = self.bundle_fixture()
        dest = self.root / "transfer"
        registry = "registry.invalid/mog"
        request = study.template(names, alternate=True)
        outcome = bundle.create(names, registry, dest, images=images, study=request)
        self.assertEqual(bundle.verify(names[::-1], registry, dest, study=request), outcome)
        other = self.root / "other"
        self.assertEqual(bundle.create(names, registry, other, cache=self.cache, study=request), outcome)
        self.assertEqual(outcome["release_sha256"], layers.file_hash(dest / "release.json"))
        self.assertEqual(outcome["images"], 2)
        self.assertEqual({p.name for p in dest.iterdir()}, {
            "images.tar", "inventory.cdx.json", "release.json", "policy.json", "workloads.json", "study.json"})
        for p in dest.iterdir():
            self.assertEqual(p.read_bytes(), (other / p.name).read_bytes())
            self.assertFalse(p.stat().st_mode & 0o077)
        self.assertEqual(decode((dest / "study.json").read_bytes()), request)
        policy, workloads = (decode((dest / filename).read_bytes())["items"]
                             for filename in ("policy.json", "workloads.json"))
        self.assertEqual(policy + workloads, kubernetes.render(names, registry, study=request)["items"])
        self.assertTrue(all(row["spec"]["suspend"] for row in workloads if row["kind"] == "Job"))
        with tarfile.open(dest / "images.tar") as merged:
            self.assertEqual(len(set(merged.getnames())), len(merged.getnames()))
            index = json.load(merged.extractfile("index.json"))
            self.assertEqual([r["digest"] for r in index["manifests"]],
                             [pins[name]["manifest"] for name in names])
            shared = []
            for row in index["manifests"]:
                doc = json.load(merged.extractfile(offline_image.blob(row["digest"])))
                shared.append(doc["layers"][0]["digest"])
                for entry in [doc["config"], *doc["layers"]]:
                    body = merged.extractfile(offline_image.blob(entry["digest"])).read()
                    self.assertEqual("sha256:" + sha(body), entry["digest"])
            self.assertEqual(len(set(shared)), 1)
        with self.assertRaises(ValueError):
            bundle.create(names, registry, dest, cache=self.cache)
        with self.assertRaises(ValueError):
            bundle.verify(names, registry, dest)
        with self.assertRaises(ValueError):
            bundle.verify(names, "another.invalid/mog", dest, study=request)

    def test_reject_modified_archive_document_extra_files_and_bad_framing(self):
        names, images, pins = self.bundle_fixture()
        dest = self.root / "transfer"
        repo = "example.invalid/mog"
        bundle.create(names, repo, dest, images=images)
        self.assertFalse((dest / "study.json").exists())
        for filename in ("inventory.cdx.json", "release.json", "policy.json", "workloads.json"):
            path = dest / filename
            good = path.read_bytes()
            path.write_bytes(good + b" ")
            with self.subTest(name=filename), self.assertRaises(ValueError):
                bundle.verify(names, repo, dest)
            path.write_bytes(good)
        archive = dest / "images.tar"
        data = archive.read_bytes()
        with tarfile.open(archive) as tar:
            entries = [m for m in tar if m.name.startswith("blobs/")]
        for offset in [0, 520, 560, entries[0].offset_data, entries[1].offset_data,
                       entries[2].offset_data, entries[-1].offset_data, len(data) - 1]:
            bad = bytearray(data)
            bad[offset] ^= 1
            archive.write_bytes(bad)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                bundle.verify(names, repo, dest)
        for bad in (data + bytes(512), data[:-10], data[:3], data[:512]):
            archive.write_bytes(bad)
            with self.assertRaises(ValueError):
                bundle.verify(names, repo, dest)
        archive.write_bytes(data)
        extra = dest / "other"
        extra.write_bytes(b"")
        with self.assertRaises(ValueError):
            bundle.verify(names, repo, dest)
        extra.unlink()
        link = self.root / "archive.tar"
        archive.rename(link)
        archive.symlink_to(link)
        with self.assertRaises(ValueError):
            bundle.verify(names, repo, dest)

    def test_amd64_layout_is_specific_to_the_selected_platform(self):
        names, images, pins = self.bundle_fixture("amd64")
        dest = self.root / "amd64"
        registry = "registry.invalid/mog"
        result = bundle.create(names, registry, dest, images=images, arch="amd64")
        self.assertEqual(bundle.verify(names, registry, dest, arch="amd64"), result)
        with tarfile.open(dest / "images.tar") as tar:
            manifest = json.load(tar.extractfile("index.json"))
            self.assertTrue(all(item["platform"] == dict(os="linux", architecture="amd64")
                                for item in manifest["manifests"]))
        for item in decode((dest / "workloads.json").read_bytes())["items"]:
            if item["kind"] == "Job":
                selector = item["spec"]["template"]["spec"]["nodeSelector"]
                self.assertEqual(selector["kubernetes.io/arch"], "amd64")

    def test_invalid_sources_do_not_publish_part_of_a_bundle(self):
        names, images, pins = self.bundle_fixture()
        dest = self.root / "incomplete"
        (images / (names[-1] + ".tar")).write_bytes(b"untrusted")
        for opts in ({}, {"images": images, "cache": self.cache}, {"images": images}):
            with self.assertRaises(ValueError):
                bundle.create(names, "x.example/mog", dest, **opts)
            self.assertFalse(dest.exists())


class ReleaseTests(unittest.TestCase):
    def test_all_inputs_and_pins_are_present(self):
        names = sorted(catalog.catalog(labs=True))
        pins = decode((catalog.HERE / "images.json").read_bytes())
        self.assertEqual(set(names), set(pins))
        self.assertEqual(len({row["manifest"] for row in pins.values()}), len(names))
        objects = supply.inputs(names)
        self.assertEqual(len(objects), len(set(v["sha256"] for v in objects.values())))
        for key in names:
            with self.subTest(key=key):
                self.assertEqual(release.release(key), pins[key])
                self.assertTrue(catalog.HEX.fullmatch(catalog.identity(key)["recipe_sha256"]))
                row, lock = catalog.recipe(key)
                if "database" in lock:
                    self.assertEqual(lock["database"], bases.POSTGRES)
                files = dict(catalog.code_files(key, lock))
                self.assertFalse(any(name.startswith("tests/") for name in files))
        self.assertEqual(supply.base_keys(["flexmeasures"]), ["python", "postgres"])
        self.assertEqual(supply.base_keys(["arras"]), ["python"])
        self.assertEqual(bases.definitions()["python"]["manifest"], catalog.BASE)

    def test_inventory_describes_only_selected_inputs(self):
        names = ["power-grid-model", "trolie"]
        doc = inventory.inventory(names)
        self.assertEqual(doc, inventory.inventory(names[::-1]))
        self.assertEqual(doc["bomFormat"], "CycloneDX")
        self.assertEqual(doc["specVersion"], "1.6")
        self.assertEqual(doc["compositions"][0]["aggregate"], "incomplete")
        ids = {row["bom-ref"] for row in doc["components"]}
        self.assertEqual(len(doc["components"]), len(ids))
        self.assertIn("worker:power-grid-model", ids)
        self.assertNotIn("worker:flexmeasures", ids)
        self.assertEqual({n[6:] for n in ids if n.startswith("input:")}, set(supply.inputs(names)))
        self.assertTrue(all(set(edge["dependsOn"]) <= ids for edge in doc["dependencies"]))
        self.assertTrue(any(obj.get("purl", "").startswith("pkg:pypi/numpy@") for obj in doc["components"]))

    def test_stale_image_and_broken_pins_fail_closed(self):
        good = decode((catalog.HERE / "images.json").read_bytes())["arras"]
        for edit in ({"tar": "latest"}, {"architecture": "amd64"}, {"extra": 0},
                     {"recipe_sha256": "a" * 64}, {"bytes": True}):
            with patch.object(release, "decode", return_value={"arras": dict(good, **edit)}):
                with self.assertRaises(ValueError):
                    release.release("arras")


if __name__ == "__main__":
    unittest.main()
