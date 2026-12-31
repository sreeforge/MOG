"""Tiny in-memory input archives for enriched CycloneDX inventory tests."""
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from lfe import contents, inventory
from lfe.catalog import sha

RECORD = b"Package: example-1+\nVersion: 2:1.7+deb12u1\nArchitecture: arm64\n"


def archive(items):
    buf = io.BytesIO()
    with tarfile.open(mode="w:gz", fileobj=buf) as out:
        for name, data in items:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            out.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def deb(control):
    def ar(name, data):
        header = f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}".encode() + b"\x60\n"
        return header + data + b"\n" * (len(data) % 2)

    return b"!<arch>\n" + ar("debian-binary", b"2.0\n") + ar("control.tar.gz", control)


class ContentTests(unittest.TestCase):
    def test_debian_control_without_installing_or_running_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "package.deb"
            path.write_bytes(deb(archive([("./control", RECORD), ("./preinst", b"unused")])))
            self.assertEqual(contents.deb_file(path, "arm64"),
                             dict(type="library", name="example-1+", version="2:1.7+deb12u1",
                                  purl="pkg:deb/debian/example-1%2B@2%3A1.7%2Bdeb12u1?arch=arm64"))
            with self.assertRaises(ValueError):
                contents.deb_file(path, "amd64")
            for bad in (b"", b"not an archive", deb(archive([("else", RECORD)])),
                        deb(archive([("control", RECORD), ("control", RECORD)]))):
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    contents.deb_file(path, "arm64")
        for raw in (RECORD * 2, RECORD + b"Status: deinstall ok config-files\n", b"Package: x\n",
                    RECORD.replace(b"1.7", b"bad version")):
            with self.assertRaises(ValueError):
                contents.debian(raw, "arm64")

    def test_last_dpkg_state_and_unreviewed_whiteouts(self):
        path = "var/lib/dpkg/status"
        first = archive([(path, RECORD)])
        next_record = RECORD.replace(b"arm64", b"all")
        second = archive([(path, next_record)])
        for marker in ("var/lib/dpkg/.wh.status", "var/lib/.wh.dpkg", ".wh.var", "var/.wh..wh..opq"):
            bad = archive([(marker, b"")])
            with patch("lfe.bases.cached_base", return_value=(None, [first, bad], None)):
                with self.assertRaises(ValueError):
                    list(contents.packages(None, "python", "arm64"))
        with patch("lfe.bases.cached_base", return_value=(None, [first, second], None)):
            results = list(contents.packages(None, "python", "arm64"))
            self.assertEqual(results, [contents.debian(next_record, "arm64")])

    def test_nested_jar_selection_and_declared_wheel_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "archive"
            path.write_bytes(archive([("src/x.jar", b"other"), ("src/lib/x.jar", b"first"),
                                      ("src/lib/unselected.dat", b"other")]))
            jar, = contents.jars(path, dict(prefix="src/", match="lib/[^/]+[.]jar"))
            self.assertEqual(jar["bom-ref"], "jar:" + sha(b"first"))
            self.assertEqual(jar["name"], "x.jar")
            for raw, value in ((b"License-Expression: MIT\n\n", "MIT"), (b"License: mixed\n", ""),
                               (b"License-Expression: " + b"z" * 800, "")):
                with ZipFile(path, "w") as out:
                    out.writestr("example-1.dist-info/METADATA", raw)
                    out.writestr("example/__init__.py", b"raise RuntimeError()")
                expected = inventory.properties(declared_license_expression=value) if value else []
                self.assertEqual(contents.wheel_metadata(path), expected)


if __name__ == "__main__":
    unittest.main()
