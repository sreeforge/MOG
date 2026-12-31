"""Use small in-memory layers, real USTAR archives and a test-only digest table."""
from contextlib import ExitStack
import gzip
import io
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lfe import bundle, catalog, combine, oci, partition, portable, release, study
from lfe.__main__ import arguments, run


class PortableTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.names = ["cds-customer-data", "rtdip"]
        self.media = self.root / "media.tar"
        self.images = {k: self.root / k for k in ("arm64", "amd64")}
        self.pins = {}
        self.shared = gzip.compress(b"common", mtime=0)
        for arch, folder in self.images.items():
            folder.mkdir()
            platform = dict(architecture=arch, os="linux")
            if arch == "arm64":
                platform["variant"] = "v8"
            for key in self.names:
                layer = (key + arch).encode()
                data = [self.shared, gzip.compress(layer, mtime=0)]
                ids = ["sha256:" + catalog.sha(gzip.decompress(blob)) for blob in data]
                real = oci.assemble(key, platform, data, ids, folder / (key + ".tar"), oci.config(key))
                pin = {k: real[k] for k in ("index", "manifest", "tar", "bytes")}
                self.pins[key, arch] = dict(pin, architecture=arch)
        stack.enter_context(patch.object(release, "release", side_effect=lambda key, arch: self.pins[key, arch]))
        stack.enter_context(patch("socket.socket", side_effect=AssertionError("network")))

    def test_oci_layout_reachable_by_each_project_and_platform(self):
        result = portable.create(self.names[::-1], self.media, images=self.images)
        self.assertEqual(portable.verify(self.names, self.media), result)
        self.assertEqual(result["archive"]["sha256"], catalog.sha(self.media.read_bytes()))
        self.assertFalse(result["operational_authority"])
        with tarfile.open(self.media, "r:") as tar:
            self.assertEqual(tar.getnames().count("blobs/sha256/" + catalog.sha(self.shared)), 1)
            self.assertEqual(len(tar.getnames()), len(set(tar.getnames())))
            self.assertTrue(all(member.isfile() and member.mode == 0o444 for member in tar))

            def load(name):
                return json.load(tar.extractfile(name))

            roots = load("index.json")["manifests"]
            self.assertEqual(len(roots), 2)
            for key, outer in zip(self.names, roots):
                self.assertIn(key, outer["annotations"]["org.opencontainers.image.ref.name"])
                self.assertEqual(outer["digest"], result["projects"][key]["index"])
                variants = load(oci.base.blob(outer["digest"]))["manifests"]
                self.assertEqual(len(variants), 2)
                for item, arch in zip(variants, ("amd64", "arm64")):
                    self.assertEqual(item["platform"]["architecture"], arch)
                    self.assertEqual(item["digest"], self.pins[key, arch]["manifest"])
        for arch in self.images:
            out = self.root / ("restore-" + arch)
            result = portable.verify(self.names, self.media, output=out, arch=arch)
            self.assertEqual(result["restored"], self.names)
            for key in self.names:
                name = key + ".tar"
                self.assertEqual((self.images[arch] / name).read_bytes(), (out / name).read_bytes())
            with self.assertRaisesRegex(ValueError, "output-exists"):
                portable.verify(self.names, self.media, output=out, arch=arch)

    def test_full_archive_is_checked_before_partial_restore(self):
        portable.create(self.names, self.media, images=self.images)
        raw = self.media.read_bytes()
        other = self.pins["rtdip", "amd64"]["manifest"]
        with tarfile.open(self.media, "r:") as tar:
            target = tar.getmember(oci.base.blob(other)).offset_data
            start = tar.getmember("index.json").offset_data
            common = tar.getmember("blobs/sha256/" + catalog.sha(self.shared)).offset_data

        for position in (0, 100, target - 1, target, start, common, len(raw) - 1):
            data = bytearray(raw)
            data[position] ^= 1
            self.media.write_bytes(data)
            out = self.root / "subset"
            with self.subTest(position=position), self.assertRaises(ValueError):
                portable.verify(self.names, self.media, arch="arm64", output=out, only=self.names[:1])
            self.assertFalse(out.exists())
        for data in (raw[:-1], raw + b"X", raw[:512]):
            self.media.write_bytes(data)
            with self.assertRaises(ValueError):
                portable.verify(self.names, self.media)

    def test_no_output_for_bad_archive_or_identity(self):
        portable.create(self.names, self.media, images=self.images)
        link = self.root / "link"
        link.symlink_to(self.media)
        with self.assertRaisesRegex(ValueError, "portable-file"):
            portable.verify(self.names, link)
        with self.assertRaises(ValueError):
            portable.verify(self.names[:1], self.media)
        for opts in ({"only": ["rtdip"]}, {"arch": "arm64"}, {"output": self.root / "out"},
                     {"arch": "amd64", "output": self.root / "out", "only": ["geisa"]}):
            with self.assertRaises(ValueError):
                portable.verify(self.names, self.media, **opts)
        with self.assertRaisesRegex(ValueError, "output-exists"):
            portable.create(self.names, self.media, images=self.images)
        copied = self.root / "again"
        with self.assertRaisesRegex(ValueError, "both-platforms-required"):
            portable.create(self.names, copied, images={"arm64": self.images["arm64"]})
        with self.assertRaisesRegex(ValueError, "choose-image-source"):
            portable.create(self.names, copied, images=self.images, cache=self.root)
        self.pins["rtdip", "amd64"]["tar"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(ValueError, "archive-mismatch"):
            portable.create(self.names, copied, images=self.images)
        with self.assertRaisesRegex(ValueError, "archive-mismatch"):
            portable.verify(self.names, self.media, output=copied, arch="amd64")
        self.assertFalse(copied.exists())
        self.pins["cds-customer-data", "amd64"]["index"] = "sha256:" + "1" * 64
        with self.assertRaisesRegex(ValueError, "portable-platform"):
            portable.verify(self.names, self.media)

    def test_mix_and_split_portable_studies_match_a_direct_build_byte_for_byte(self):
        expected = portable.create(self.names, self.media, images=self.images)
        paths = []
        for key in self.names:
            study_path, tar = self.root / (key + ".json"), self.root / (key + ".tar")
            study_path.write_bytes(catalog.encode(study.template([key], alternate=True)))
            portable.create([key], tar, images=self.images)
            paths.append((str(study_path), str(tar)))
        for i, pair in enumerate([paths, paths[::-1]]):
            out = self.root / f"joined-{i}.tar"
            cli = ["portable", *self.names, "--output", str(out)]
            for entry in pair:
                cli.extend(["--from-media", *entry])
            self.assertEqual(expected, run(arguments().parse_args(cli), io.BytesIO()))
            self.assertEqual(self.media.read_bytes(), out.read_bytes())
        doc = self.root / "both.json"
        doc.write_bytes(catalog.encode(study.template(self.names)))
        for key, (_, tar) in zip(self.names, paths):
            out = self.root / f"{key}-only.tar"
            portable.create([key], out, media=[(doc, self.media), *paths])
            self.assertEqual(Path(tar).read_bytes(), out.read_bytes())
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
        self.assertEqual(portable.declared_projects("all"), sorted(catalog.catalog()))
        self.assertEqual(portable.declared_projects("labs"), ["data-services", "hyphae-apis"])

    def test_mix_checks_unselected_and_duplicate_sources_before_writing(self):
        doc = self.root / "both.json"
        one = self.root / "one.json"
        doc.write_bytes(catalog.encode(study.template(self.names)))
        one.write_bytes(catalog.encode(study.template(self.names[:1])))
        portable.create(self.names, self.media, images=self.images)
        single = self.root / "single.tar"
        portable.create(self.names[:1], single, images=self.images)
        out = self.root / "invalid.tar"
        first = (one, single)
        with self.assertRaisesRegex(ValueError, "missing-media-project"):
            portable.create(self.names, out, media=[first])
        with self.assertRaisesRegex(ValueError, "choose-image-source"):
            portable.create(self.names, out, images=self.images, media=[first])
        with self.assertRaisesRegex(ValueError, "media-count"):
            portable.create(self.names, out, media=[])
        with self.assertRaises(ValueError):
            portable.create(self.names, out, media=[(one, self.media)])
        bad = bytearray(self.media.read_bytes())
        with tarfile.open(self.media, "r:") as tar:
            blob = oci.base.blob(self.pins["rtdip", "amd64"]["manifest"])
            bad[tar.getmember(blob).offset_data] ^= 1
        self.media.write_bytes(bad)
        with patch.object(portable, "write", side_effect=AssertionError("wrote early")):
            with self.assertRaises(ValueError):
                portable.create(self.names[:1], out, media=[first, (doc, self.media)])
        self.assertFalse(out.exists())

    def test_cli_accepts_a_selection_and_restores_one_worker(self):
        def cli(*opts):
            return run(arguments().parse_args(opts), io.BytesIO())

        args = [*self.names, "--arm64", str(self.images["arm64"]), "--amd64", str(self.images["amd64"])]
        result = cli("portable", *args, "--output", str(self.media))
        options = ["verify-portable", *self.names, "--archive", str(self.media)]
        self.assertEqual(result, cli(*options))
        dest = self.root / "just-one"
        review = cli(*options, "--output", str(dest), "--arch", "arm64", "--only", "rtdip")
        self.assertEqual(review["restored"], ["rtdip"])
        self.assertEqual(list(dest.iterdir()), [dest / "rtdip.tar"])
        self.assertEqual(review["archive"], result["archive"])


    def test_run_uses_one_checked_image_at_a_time_and_cleans_up_after_failures(self):
        from lfe import apple
        from tests.lfe_fixtures import fixed

        portable.create(self.names, self.media, images=self.images)
        parser = arguments()
        args = parser.parse_args(["run", *self.names, "--engine", "apple", "--portable", str(self.media)])
        seen = []

        def execute(key, path, request):
            self.assertFalse(any(old.exists() for old in seen))
            self.assertIsNone(request)
            self.assertEqual(path.read_bytes(), (self.images["arm64"] / (key + ".tar")).read_bytes())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            seen.append(path)
            return fixed([key])[0]

        with patch.object(apple, "available"), patch.object(apple, "execute", side_effect=execute):
            output = run(args, io.BytesIO())
            self.assertEqual([json.loads(row) for row in output.splitlines()], fixed(self.names))
        self.assertEqual(len(seen), 2)
        with patch.object(apple, "available"), patch.object(apple, "execute", side_effect=OSError) as failed:
            with self.assertRaises(OSError):
                run(args, io.BytesIO())
            seen.append(failed.call_args.args[1])
        self.assertFalse(any(path.parent.exists() for path in seen))

    def test_declared_scope_covers_unselected_projects_and_opposite_platform(self):
        from lfe import apple

        portable.create(self.names, self.media, images=self.images)
        with patch.object(portable, "select", wraps=catalog.select) as choose:
            choose.side_effect = lambda names, **opts: self.names if names == ["all"] else catalog.select(names, **opts)
            with portable.source(["rtdip"], self.media, "all") as image:
                for arch in self.images:
                    with image("rtdip", arch) as path:
                        self.assertEqual(path.read_bytes(), (self.images[arch] / "rtdip.tar").read_bytes())
                    self.assertFalse(path.exists())
                with self.assertRaises(ValueError), image(self.names[0], "arm64"):
                    self.fail("outside requested projects")
            raw = bytearray(self.media.read_bytes())
            with tarfile.open(self.media) as tar:
                other = self.pins[self.names[0], "amd64"]["manifest"]
                raw[tar.getmember(oci.base.blob(other)).offset_data] ^= 1
            self.media.write_bytes(raw)
            args = arguments().parse_args(["run", "rtdip", "--engine", "apple", "--portable", str(self.media),
                                           "--media-scope", "all"])
            with patch.object(apple, "available") as runtime, self.assertRaises(ValueError):
                run(args, io.BytesIO())
            runtime.assert_not_called()

    def test_restored_image_is_verified_again_before_launch(self):
        from lfe import apple

        portable.create(self.names, self.media, images=self.images)
        args = arguments().parse_args(["run", *self.names, "--engine", "apple", "--portable", str(self.media)])
        original = portable.restore
        paths = []

        def damaged(stream, parts, file):
            original(stream, parts, file)
            paths.append(file)
            with file.open("r+b") as content:
                content.write(b"xxxx")

        with patch.object(apple, "available"), patch.object(apple, "execute") as launch, \
                patch.object(portable, "restore", side_effect=damaged), self.assertRaisesRegex(ValueError, "archive-mismatch"):
            run(args, io.BytesIO())
        launch.assert_not_called()
        self.assertFalse(paths[0].parent.exists())

    def test_wrong_media_scope_is_refused_before_runtime_start(self):
        from lfe import apple

        parser = arguments()
        portable.create(self.names, self.media, images=self.images)
        with patch.object(apple, "available") as runtime:
            for opts in (["--portable", str(self.media)],
                         ["--portable", str(self.media), "--media-scope", "labs"],
                         ["--images", str(self.images["arm64"]), "--media-scope", "all"]):
                args = parser.parse_args(["run", "rtdip", "--engine", "apple", *opts])
                with self.assertRaises(ValueError):
                    run(args, io.BytesIO())
            runtime.assert_not_called()

    def test_restore_a_picker_selection_from_a_larger_portable_archive(self):
        portable.create(self.names, self.media, images=self.images)
        path, dest = self.root / "study.json", self.root / "subset"
        opts = ["verify-portable", *self.names, "--archive", str(self.media), "--only-study", str(path),
                "--output", str(dest), "--arch", "amd64"]

        def restore(doc):
            path.write_bytes(catalog.encode(doc))
            return run(arguments().parse_args(opts), io.BytesIO())

        for invalid in (study.template(["geisa"]), dict(study.template(["rtdip"]), mode="other")):
            with self.assertRaises(ValueError):
                restore(invalid)
            self.assertFalse(dest.exists())
        info = restore(study.template(["rtdip"], alternate=True))
        self.assertEqual(info["restored"], ["rtdip"])
        self.assertEqual(sorted(info["projects"]), self.names)
        self.assertEqual(list(dest.iterdir()), [dest / "rtdip.tar"])
        self.assertEqual((dest / "rtdip.tar").read_bytes(), (self.images["amd64"] / "rtdip.tar").read_bytes())

    def test_portable_partitions_and_kubernetes_transfers_match_directory_bytes(self):
        portable.create(self.names, self.media, images=self.images)
        file = self.root / "study.json"
        file.write_bytes(catalog.encode(study.template(self.names, alternate=True)))

        def pin(key, arch):
            return dict(self.pins[key, arch], recipe_sha256=catalog.identity(key, arch)["recipe_sha256"])

        def create(command, target, source):
            extra = ["--max-jobs", "1", "--max-mib", "1", "--max-import-mib", "1"] if command == "partition" else []
            opts = [command, "--arch", arch, "--registry", "registry.invalid/mog", "--study", str(file),
                    "--output", str(target), *extra, *source]
            return run(arguments().parse_args(opts), io.BytesIO())

        with patch("lfe.inventory.release", side_effect=pin), patch("lfe.kubernetes.release", side_effect=pin):
            for arch, folder in self.images.items():
                for action in ("partition", "bundle"):
                    first, second = [self.root / (arch + action + label) for label in ("dir", "media")]
                    expected = create(action, first, ["--images", str(folder)])
                    actual = create(action, second, ["--portable", str(self.media)])
                    self.assertEqual(actual, expected)
                    self.assertEqual({p.name: p.read_bytes() for p in first.iterdir()},
                                     {p.name: p.read_bytes() for p in second.iterdir()})
                    if action == "bundle":
                        result = bundle.verify(self.names, "registry.invalid/mog", second, arch=arch,
                                               study=study.read_study(file))
                        self.assertEqual(result, actual)

    def test_partition_and_bundle_check_whole_medium_before_writing(self):
        portable.create(self.names, self.media, images=self.images)
        path = self.root / "study.json"
        path.write_bytes(catalog.encode(study.template(["rtdip"])))
        target = self.root / "output"
        with self.media.open("ab") as stream:
            stream.write(b"unexpected")
        with patch.object(portable, "select") as choose:
            choose.side_effect = lambda names, **opts: self.names if names == ["all"] else catalog.select(names, **opts)
            for action in ("partition", "bundle"):
                extra = ["--max-mib", "1"] if action == "partition" else []
                opts = [action, "--arch", "arm64", "--registry", "registry.invalid/mog", "--study", str(path),
                        "--output", str(target), "--media-scope", "all", *extra]
                with self.assertRaises(ValueError):
                    run(arguments().parse_args([*opts, "--portable", str(self.media)]), io.BytesIO())
                with self.assertRaisesRegex(ValueError, "media-scope-needs-portable"):
                    run(arguments().parse_args([*opts, "--images", str(self.images["arm64"])]), io.BytesIO())
                self.assertFalse(target.exists())

    def test_subset_from_custom_archive_uses_current_study_inputs(self):
        portable.create(self.names, self.media, images=self.images)
        parent, part = self.root / "parent.json", self.root / "part.json"
        parent.write_bytes(catalog.encode(study.template(self.names)))
        part.write_bytes(catalog.encode(study.template(["rtdip"], alternate=True)))
        target = self.root / "parts"
        opts = ["partition", "--arch", "arm64", "--registry", "registry.invalid/mog", "--study", str(part),
                "--portable", str(self.media), "--output", str(target), "--max-mib", "1"]
        with self.assertRaises(ValueError):
            run(arguments().parse_args(opts), io.BytesIO())
        different = self.root / "other.json"
        different.write_bytes(catalog.encode(study.template([self.names[0]])))
        with self.assertRaisesRegex(ValueError, "outside-portable-selection"):
            run(arguments().parse_args([*opts, "--media-study", str(different)]), io.BytesIO())
        self.assertFalse(target.exists())
        result = run(arguments().parse_args([*opts, "--media-study", str(parent)]), io.BytesIO())
        self.assertEqual(result["parts"][0]["projects"], ["rtdip"])
        self.assertEqual((target / "study-01.json").read_bytes(), part.read_bytes())

    def test_partition_size_matches_written_transfers_on_both_platforms(self):
        registry = "registry.invalid/mog"
        parent = study.template(self.names, alternate=True)
        original = self.root / "study.json"
        original.write_bytes(catalog.encode(parent))
        for arch, images in self.images.items():
            for jobs in (1, 2):
                out = self.root / f"{arch}-{jobs}"
                opts = ["partition", "--arch", arch, "--registry", registry, "--images", str(images),
                        "--study", str(original), "--max-mib", "1", "--max-jobs", str(jobs),
                        "--max-import-mib", "1", "--output", str(out)]
                report = run(arguments().parse_args(opts), io.BytesIO())
                self.assertEqual(report, catalog.decode((out / "partition.json").read_bytes()))
                self.assertEqual(report["study_sha256"], catalog.sha(original.read_bytes()))
                self.assertFalse(report["operational_authority"])
                self.assertEqual(len(report["parts"]), 2 // jobs)
                actual = []
                for part in report["parts"]:
                    source = out / part["study"]
                    names = part["projects"]
                    actual.extend(names)
                    expanded = len(b"common") + sum(len(k + arch) for k in names)
                    self.assertEqual(part["layer_tar_bytes"], expanded)
                    self.assertEqual(part["import_bytes"], expanded + part["images_tar_bytes"])
                    self.assertLessEqual(part["import_bytes"], report["max_import_bytes"])
                    self.assertEqual(combine.subset(parent, names), study.read_study(source))
                    self.assertEqual(part["study_sha256"], catalog.sha(source.read_bytes()))
                    media = out / (part["study"] + ".tar")
                    bundle.merge(names, registry, arch, media, cache=None, images=images)
                    info = bundle.verify_layout(names, registry, arch, media)
                    self.assertEqual(part["images_tar_bytes"], info["bytes"])
                self.assertEqual(self.names, sorted(actual))
                with self.assertRaisesRegex(ValueError, "output-exists"):
                    run(arguments().parse_args(opts), io.BytesIO())

    def test_partition_respects_exact_boundaries_and_shared_content(self):
        # Framing takes space even for small layers. Large shared descriptors make
        # the distinction between shared and separate volumes observable.
        def sample(key, digest):
            return ({"name": key, "size": 1024}, [{"digest": digest, "size": 82000}])

        images = {"a": sample("a", "first"), "b": sample("b", "second"), "c": sample("c", "first")}
        share = partition.size(["a", "c"], images)
        individual = partition.size(["a"], images)
        self.assertLess(share, 2 * individual)
        self.assertEqual(partition.groups(images, share, 3), [["a", "c"], ["b"]])
        self.assertEqual(partition.groups(dict(reversed(list(images.items()))), share, 3), [["a", "c"], ["b"]])
        with self.assertRaisesRegex(ValueError, "oversize-project-a"):
            partition.groups(images, individual - 1, 3)
        images["c"][1][0]["size"] += 1
        with self.assertRaisesRegex(ValueError, "conflicting-bundle-blob"):
            partition.size(["a", "c"], images)

    def test_two_small_archives_split_when_expanded_layers_exceed_the_import_limit(self):
        # Both images compress well. Count the repeated layer once per separate transfer.
        folder = self.images["amd64"]
        host = dict(architecture="amd64", os="linux")
        for key in self.names:
            data = [self.shared, gzip.compress(key.encode().ljust(600000, b"."), mtime=0)]
            ids = ["sha256:" + catalog.sha(gzip.decompress(blob)) for blob in data]
            path = folder / (key + ".tar")
            path.unlink()
            info = oci.assemble(key, host, data, ids, path, oci.config(key))
            self.pins[key, "amd64"] = dict({k: info[k] for k in ("index", "manifest", "tar", "bytes")},
                                          architecture="amd64")
        inputs = (study.template(self.names), "registry.invalid/mog", folder)
        base = partition.partition(*inputs, self.root / "archive", arch="amd64", max_mib=1)
        self.assertEqual(len(base["parts"]), 1)
        bounded = partition.partition(*inputs, self.root / "import", arch="amd64", max_mib=1, max_import_mib=1)
        self.assertEqual(len(bounded["parts"]), 2)
        self.assertTrue(all(item["layer_tar_bytes"] == 600006 for item in bounded["parts"]))
        for bad in (True, 0, -1):
            with self.assertRaisesRegex(ValueError, "import-size-limit"):
                partition.partition(*inputs, self.root / "bad", arch="amd64", max_mib=1, max_import_mib=bad)
        self.assertFalse((self.root / "bad").exists())

    def test_partition_validates_all_archives_before_publishing(self):
        dest = self.root / "no-output"
        inputs = (study.template(self.names), "registry.invalid/mog", self.images["arm64"], dest)
        for limit, jobs in ((False, 1), (3, True), (0, 1), (1, 0), (1, 100)):
            with self.assertRaises(ValueError):
                partition.partition(*inputs, max_mib=limit, max_jobs=jobs)
        (self.images["arm64"] / "rtdip.tar").write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "archive-mismatch"):
            partition.partition(*inputs, max_mib=10, max_jobs=1)
        self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
