"""Stream pinned artifacts into normalized OCI layers without installing them locally."""
from contextlib import contextmanager
import gzip
import hashlib
import io
from pathlib import Path
import re
import stat
import tarfile
import zipfile

from .catalog import ARCH, HEX, require

PREFIX = "opt/lfe/"
MAX_MEMBER = 512 * 1024**2
MAX_LAYER = 3 * 1024**3


def artifacts(lock, arch):
    """Additional platform-specific inputs stay pinned in the shared recipe fingerprint."""
    require(arch in ("arm64", "amd64"), "unsupported-platform")
    selected = {}
    for key, item in lock["inputs"].items():
        if "architecture" in item:
            require(item["architecture"] in ("arm64", "amd64"), "invalid-artifact-platform")
            if item["architecture"] != arch:
                continue
        selected[key] = item
    return selected


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024**2), b""):
            h.update(block)
    return h.hexdigest()


def clean(path):
    require(type(path) is str and 0 < len(path) <= 512 and "\\" not in path
            and all(ord(c) >= 32 for c in path), "invalid-archive-name")
    for part in path.split("/"):
        require(part not in ("", ".", "..") and not part.startswith(".wh."), "invalid-segment")
    return path


def verified(cache, item):
    key = item["sha256"]
    require(HEX.fullmatch(key) and type(item["size"]) is int and 0 < item["size"] <= MAX_MEMBER,
            "invalid-artifact")
    f = cache / key
    require(f.is_file() and not f.is_symlink() and f.stat().st_size == item["size"]
            and file_hash(f) == key, "artifact-mismatch")
    return f


class Writer:
    def __init__(self, archive, arch=ARCH):
        require(arch in ("arm64", "amd64"), "unsupported-platform")
        self.machine = b"\xb7\x00" if arch == "arm64" else b"\x3e\x00"
        self.archive = archive
        self.names = set()
        self.directories = set()
        self.size = 0

    def put(self, name, data, executable=False):
        name = clean(name)
        parents = {str(p) for p in Path(name).parents}
        require(name not in self.directories and name not in self.names
                and not self.names.intersection(parents), "layer-path-collision")
        self.directories.update(parents)
        self.names.add(name)
        self.size += len(data)
        require(len(data) <= MAX_MEMBER and self.size <= MAX_LAYER
                and len(self.names) <= 80000, "layer-too-large")
        if data.startswith(b"\x7fELF"):
            require(data[4:6] == b"\x02\x01" and data[18:20] == self.machine, "wrong-architecture")
            executable = True
        entry = tarfile.TarInfo(name)
        entry.size = len(data)
        entry.mode = 0o555 if executable else 0o444
        self.archive.addfile(entry, io.BytesIO(data))

    def wheel(self, path):
        with zipfile.ZipFile(path) as wheel:
            metadata = [x for x in wheel.namelist()
                        if x.count("/") == 1 and x.endswith(".dist-info/METADATA")]
            require(len(metadata) == 1, "wheel-metadata")
            for item in wheel.infolist():
                require(not stat.S_ISLNK(item.external_attr >> 16) and item.file_size <= MAX_MEMBER,
                        "invalid-wheel-entry")
                if item.is_dir():
                    continue
                name = clean(item.filename)
                if name.endswith(".pth"):
                    continue
                first, _, rest = name.partition("/")
                if first.endswith(".data"):
                    kind, _, name = rest.partition("/")
                    if kind not in ("purelib", "platlib"):
                        continue
                self.put(PREFIX + "python/" + clean(name), wheel.read(item))

    def modules(self, path, key):
        # Four legacy dependency releases have no wheel. Copy only the reviewed
        # modules and package metadata. No setup scripts or install hooks run.
        name, _, version = key.rpartition("-")
        require(name in ("flask-principal", "flask-sslify", "pymeeus", "marshmallow-polyfield"),
                "unsupported-source")
        folder = name.replace("-", "_")
        count = 0
        with tarfile.open(path, "r:gz") as source:
            for item in source:
                if not item.isfile():
                    continue
                rel = clean(item.name).partition("/")[2]
                if rel == folder + ".py" or (rel.startswith(folder + "/") and rel.endswith(".py")):
                    count += 1
                elif rel == "PKG-INFO":
                    rel = folder + "-" + version + ".dist-info/METADATA"
                else:
                    continue
                require(item.size <= MAX_MEMBER, "oversized-source")
                self.put(PREFIX + "python/" + rel, source.extractfile(item).read())
        require(count > 0, "missing-module")

    def tree(self, path, spec):
        target = PREFIX + clean(spec["target"]) + "/"
        count = 0
        with tarfile.open(path, "r:*") as source:
            for item in source:
                if not item.isfile():
                    continue
                name = clean(item.name)
                if not name.startswith(spec["prefix"]):
                    continue
                name = name[len(spec["prefix"]):]
                if "match" in spec and not re.fullmatch(spec["match"], name):
                    continue
                require(item.size <= MAX_MEMBER and not item.issparse(), "invalid-tar-entry")
                self.put(target + clean(name), source.extractfile(item).read(), bool(item.mode & 0o111))
                count += 1
        require(count > 0, "missing-input-tree")

    def dynawo(self, path):
        """Only the four compiled models and test inputs for the unmodified IDA example."""
        model = r"Bus|SetPoint|Step|GeneratorSynchronousFourWindingsTGov1SexsPss2a"
        allowed = re.compile(
            rf"bin/dynawo-1[.]8[.]0|lib/[^/]+[.]so(?:[.][^/]+)?|share/.+|"
            rf"ddb/(?:{model})[.](?:so|desc[.]xml|extvar)|"
            r"examples/DynaSwing/ENTSOE/TestCase1/TestCase1[.](?:jobs|par|crv|dyd)")
        with zipfile.ZipFile(path) as archive:
            require(len(archive.namelist()) == len(set(archive.namelist())), "duplicate-dynawo-entry")
            for member in archive.infolist():
                name = member.filename.removeprefix("dynawo/")
                if member.is_dir() or not allowed.fullmatch(name):
                    continue
                target = member
                # Materialize same-directory library aliases as ordinary, read-only
                # files. Never create a link or extract the archive on the host.
                for _ in range(5):
                    if not stat.S_ISLNK(target.external_attr >> 16):
                        break
                    require(name.startswith("lib/") and target.file_size <= 200, "dynawo-link")
                    leaf = archive.read(target).decode("ascii")
                    require("/" not in leaf and allowed.fullmatch("lib/" + clean(leaf)), "dynawo-alias")
                    target = archive.getinfo("dynawo/lib/" + leaf)
                require(stat.S_ISREG(target.external_attr >> 16) and target.file_size <= MAX_MEMBER,
                        "invalid-dynawo-entry")
                self.put(PREFIX + "dynawo/" + clean(name), archive.read(target), name.startswith("bin/"))

    def artifact(self, path, key, item):
        fmt = item.get("format", "wheel")
        if fmt == "wheel":
            self.wheel(path)
        elif fmt == "source":
            self.modules(path, key)
        elif fmt == "dynawo":
            require(item["architecture"] == "amd64" and key == "dynawo-minimal-1.8.0", "dynawo-input")
            self.dynawo(path)
        elif fmt == "tree":
            self.tree(path, item)
        else:
            require(fmt in ("file", "binary"), "unknown-artifact-format")
            self.put(PREFIX + clean(item["target"]), path.read_bytes(), fmt == "binary")


@contextmanager
def layer(path, arch=ARCH):
    with path.open("xb") as f, gzip.GzipFile(fileobj=f, filename="", mode="wb",
                                             mtime=0, compresslevel=2) as gz:
        with tarfile.open(fileobj=gz, mode="w|", format=tarfile.PAX_FORMAT) as output:
            yield Writer(output, arch)


def unpacked_hash(path):
    h = hashlib.sha256()
    total = 0
    with gzip.open(path, "rb") as f:
        for block in iter(lambda: f.read(1024**2), b""):
            total += len(block)
            require(total <= MAX_LAYER + 128 * 1024**2, "oversized-layer")
            h.update(block)
    return "sha256:" + h.hexdigest()
