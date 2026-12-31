"""Offline invariants for the self-contained study editor and the CLI handoff."""
from html.parser import HTMLParser
import io
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from lfe import picker, study, parameters, routing, reference, release
from lfe.__main__ import arguments, run
from lfe.catalog import catalog, decode, encode, select, sha


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.links = []
        self.ids = []
        self.csp = []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, pairs):
        attrs = dict(pairs)
        for key in attrs:
            if key in ("src", "href", "action", "srcset") or key.startswith("on"):
                self.links.append(key)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if attrs.get("http-equiv") == "Content-Security-Policy":
            self.csp.append(attrs["content"])


class PickerTests(unittest.TestCase):
    def test_project_fields_presets_and_order(self):
        data = picker.model()
        rows = {p["id"]: p for p in data["projects"]}
        self.assertEqual(rows.keys(), catalog().keys())
        self.assertEqual(data["initial"], study.template(picker.PRESETS["Meter to feeder"]))
        self.assertEqual(set(data["field_order"]), set(study.fields(rows)))
        self.assertEqual(len(set(data["field_order"])), len(data["field_order"]))
        self.assertEqual(data["fields"], study.describe(["all"]))
        self.assertEqual(data["labels"].keys(), data["fields"].keys())
        for key, row in rows.items():
            task = study.task(study.template([key]), key)
            self.assertEqual(row["fields"], study.fields([key]))
            self.assertEqual(row["memory_mib"], picker.catalog()[key]["memory_mib"])
            self.assertEqual(row["archive_bytes"], {a: release.release(key, a)["bytes"] for a in ("arm64", "amd64")})
            self.assertEqual(set(row["consumes"]), set(parameters.PORTS[key]))
            self.assertEqual(row["produces"], list(dict(routing.publish(key, reference.answer(task)))))
        for item in data["presets"]:
            names = item["projects"]
            self.assertEqual(names, select(names))
            self.assertEqual(study.ordered(names), [k for k in data["order"] if k in names])
            keys = {name for k in names for name in rows[k]["fields"]}
            self.assertEqual(set(study.template(names)["parameters"]), keys)

    def test_offline_page_locks_in_only_its_two_resources(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            raw = picker.render()
            self.assertEqual(raw, picker.render())
        text = raw.decode()
        page = Page(text)
        self.assertEqual(len(page.ids), len(set(page.ids)))
        self.assertFalse(page.links)
        policy, = page.csp
        for part in ("default-src 'none'", "connect-src 'none'", "base-uri 'none'",
                     "form-action 'none'", "object-src 'none'"):
            self.assertIn(part, policy)
        for tag in ("script", "style"):
            asset, = re.findall(rf"<{tag}>(.*?)</{tag}>", text, re.S)
            self.assertIn(f"{tag}-src '{picker.integrity(asset)}'", policy)
        self.assertIn('--only-study "$HOME/mog-study/study.json"', text)
        self.assertIn('--output "$HOME/mog-study/images"', text)
        self.assertIn('--from-media all "$HOME/mog-study/projects.tar"', text)
        self.assertIn('--output "$HOME/mog-study/selection.tar"', text)
        self.assertNotIn("unsafe-inline", text)
        self.assertNotIn("innerHTML", text)
        self.assertNotIn("https:", text)
        self.assertNotIn("/*MODEL*/", text)
        self.assertNotIn("{{", text)
        for key in re.findall(r'byId\("([^"]+)"\)', text):
            self.assertIn(key, page.ids)

    def test_safe_data_insertion_for_labels_and_synthetic_values(self):
        custom = study.template(["battery-data-alliance"], alternate=True)
        example = picker.model(custom)
        example["projects"][0]["name"] = "</script><script>boom</script>"
        with patch.object(picker, "model", return_value=example):
            text = picker.render(custom).decode()
        self.assertEqual(text.count("<script>"), 1)
        self.assertEqual(text.count("</script>"), 1)
        data = re.search(r"const model = (.+);\n", text)[1]
        self.assertEqual(decode(data.encode()), decode(encode(example)))
        self.assertEqual(decode(data.encode())["initial"], custom)
        with self.assertRaises(ValueError):
            picker.model(dict(custom, url="https://example.invalid"))

    def test_write_new_file_and_edit_from_study(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder).resolve()
            path = d / "study.html"
            data = d / "study.json"
            doc = study.template(["flexmeasures", "citylearn"], alternate=True)
            data.write_bytes(encode(doc))
            opts = arguments().parse_args(["picker", "--study", str(data), "--output", str(path)])
            result = run(opts, io.BytesIO())
            self.assertEqual(result, dict(bytes=path.stat().st_size, sha256=sha(path.read_bytes()),
                                          projects=len(catalog())))
            self.assertEqual(path.read_bytes(), picker.render(doc))
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            before = path.read_bytes()
            for target in (path, d / "html.txt", picker.HERE / "example.html"):
                with self.assertRaises(ValueError):
                    picker.write(target)
            self.assertEqual(path.read_bytes(), before)
            if os.name == "posix":
                broken = d / "other.html"
                broken.symlink_to(d / "absent")
                with self.assertRaises(ValueError):
                    picker.write(broken)
                self.assertFalse((d / "absent").exists())

    def test_handoff_uses_only_the_selection_from_one_validated_document(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input.json"
            doc = study.template(["arras", "rtdip"])
            path.write_bytes(encode(doc))
            parser = arguments()

            def execute(*args):
                return run(parser.parse_args(args), io.BytesIO())

            for names in ([], ["rtdip", "arras"]):
                self.assertEqual(execute("parameters", *names, "--study", str(path)),
                                 study.describe(doc["projects"]))
            for names in ([], ["all", "--study", str(path)], ["arras", "--study", str(path)]):
                with self.assertRaises(ValueError):
                    execute("parameters", *names)
            with patch("lfe.supply.prepare") as prepare:
                with patch("lfe.__main__.study.read_study", wraps=study.read_study) as read:
                    execute("fetch", "--cache", temp, "--study", str(path))
                    read.assert_called_once()
                prepare.assert_called_once_with(doc["projects"], Path(temp), fetch=True, arch="arm64")
                for projects in (["all"], [], ["data-services"], ["arras", "arras"], ["absent"]):
                    path.write_bytes(encode(dict(doc, projects=projects)))
                    with self.assertRaises(ValueError):
                        execute("fetch", "--cache", temp, "--study", str(path))
                self.assertEqual(prepare.call_count, 1)


if __name__ == "__main__":
    unittest.main()
