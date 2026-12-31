"""Enrich the build inventory from verified offline inputs. Never execute or extract packages."""
from email.parser import BytesHeaderParser
import io
import re
import tarfile
from urllib.parse import quote
from zipfile import ZipFile

from . import bases, supply
from .catalog import encode, require, sha
from .inventory import component, inventory, properties
from .layers import MAX_MEMBER, verified

MAX_METADATA = 4 * 1024**2


def debian(raw, arch):
    """Read only identity, version and architecture from a Debian control paragraph."""
    keys = {}
    for line in raw.splitlines():
        field, _, value = line.partition(b": ")
        if field in (b"Package", b"Version", b"Architecture", b"Status"):
            require(field not in keys, "duplicate-package-field")
            keys[field] = value.decode("ascii")
    name, version, cpu = (keys.get(k, "") for k in (b"Package", b"Version", b"Architecture"))
    require(re.fullmatch("[a-z0-9][a-z0-9+.-]{0,150}", name) and
            re.fullmatch("[A-Za-z0-9.+:~-]{1,190}", version) and cpu in (arch, "all"), "package-identity")
    require(keys.get(b"Status", "install ok installed") == "install ok installed", "base-package-state")
    return dict(type="library", name=name, version=version,
                purl=f"pkg:deb/debian/{quote(name)}@{quote(version)}?arch={cpu}")


def deb_file(path, arch):
    """The pinned .deb files use a short ar header and a gzip or xz control archive."""
    with path.open("rb") as stream:
        require(stream.read(8) == b"!<arch>\n", "deb-magic")
        for index in (0, 1):
            header = stream.read(60)
            require(len(header) == 60 and header.endswith(b"`\n"), "deb-header")
            name = header[:16].rstrip()
            size = int(header[48:58])
            require(0 < size <= MAX_METADATA, "control-size")
            block = stream.read(size)
            require(len(block) == size, "short-control")
            if index == 0:
                require(name == b"debian-binary" and block == b"2.0\n", "deb-version")
            if size % 2:
                require(stream.read(1) == b"\n", "control-padding")
    require(name in (b"control.tar.gz", b"control.tar.xz"), "control-format")
    with tarfile.open(fileobj=io.BytesIO(block), mode="r:*") as control:
        item, = [m for m in control if m.name in ("./control", "control")]
        require(item.isfile() and not item.issparse() and 0 < item.size <= MAX_METADATA, "control-member")
        return debian(control.extractfile(item).read(), arch)


def packages(cache, kind, arch):
    """Follow the status file across the ordered layers of our pinned Bookworm bases."""
    status = None
    _, layers, _ = bases.cached_base(cache, kind, arch)
    markers = {".wh.var", "var/.wh.lib", "var/lib/.wh.dpkg", "var/lib/dpkg/.wh.status"}
    markers.update(p + ".wh..wh..opq" for p in ("", "var/", "var/lib/", "var/lib/dpkg/"))
    for layer in layers:
        with bases.archive(layer) as tar:
            for member in tar:
                path = member.name.removeprefix("./")
                require(path not in markers, "unreviewed-package-whiteout")
                if path == "var/lib/dpkg/status":
                    require(member.isfile() and not member.issparse() and 0 < member.size <= MAX_METADATA,
                            "status-file")
                    status = tar.extractfile(member).read()
    require(status, "missing-package-status")
    for paragraph in status.split(b"\n\n"):
        if paragraph.strip():
            yield debian(paragraph, arch)


def jars(path, item):
    """List only the JARs copied by the recipe. Do not guess Maven coordinates."""
    with tarfile.open(path, "r:*") as tar:
        for member in tar:
            name = member.name.removeprefix(item["prefix"])
            if name == member.name or not member.isfile() or not re.fullmatch(item["match"], name):
                continue
            if name.endswith(".jar"):
                require(not member.issparse() and 0 < member.size <= MAX_MEMBER, "jar-member")
                digest = sha(tar.extractfile(member).read())
                yield component("file", name.rsplit("/", 1)[-1], "jar:" + digest, digest,
                                properties=properties(bytes=member.size, format="jar"))


def wheel_metadata(path):
    """Preserve a declared expression as metadata, never infer permissions or a license verdict."""
    with ZipFile(path) as archive:
        entry, = [e for e in archive.infolist()
                  if e.filename.count("/") == 1 and e.filename.endswith(".dist-info/METADATA")]
        require(0 < entry.file_size <= MAX_METADATA, "wheel-metadata-size")
        info = BytesHeaderParser().parsebytes(archive.read(entry))
    value = info.get("License-Expression")
    if value and value.isascii() and value.isprintable() and len(value) <= 512:
        return properties(declared_license_expression=value)
    return []


def expanded(names, arch, path):
    """Preserve the input-level dependencies. A base used for copying CPython is also an input."""
    cache = supply.directory(path)
    supply.prepare(names, cache, arch=arch)
    doc = inventory(names, arch)
    objects = {item["bom-ref"]: item for item in doc["components"]}
    graph = {row["ref"]: row["dependsOn"] for row in doc["dependencies"]}

    def attach(parent, child):
        ref = child["bom-ref"]
        require(objects.setdefault(ref, child) == child, "inconsistent-component")
        graph.setdefault(parent, []).append(ref)

    for kind in supply.base_keys(names):
        ref = "base:" + bases.definitions(arch)[kind]["manifest"]
        for package in packages(cache, kind, arch):
            package["bom-ref"] = "debian:" + sha(encode(package))
            attach(ref, package)
    for key, item in supply.inputs(names, arch).items():
        ref = "input:" + key
        obj = objects[ref]
        src = verified(cache, item)
        if item["url"].endswith(".deb"):
            obj.update(deb_file(src, arch))
        elif item.get("target") in ("jars", "kafka") and item.get("format") == "tree":
            for jar in jars(src, item):
                attach(ref, jar)
        elif item["url"].endswith(".whl"):
            obj["properties"].extend(wheel_metadata(src))
    doc["metadata"]["component"]["description"] = (
        "Verified inputs, base Debian package records, additional Debian archives and selected JARs. "
        "Includes build dependencies. Embedded and transitive contents remain incomplete.")
    doc["components"] = [objects[k] for k in sorted(objects)]
    doc["dependencies"] = [dict(ref=k, dependsOn=sorted(set(v))) for k, v in sorted(graph.items())]
    return doc
