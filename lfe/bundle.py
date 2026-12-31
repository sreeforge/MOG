"""Offline Kubernetes handoff with digest-pinned OCI content and separate policy and workload lists."""
from contextlib import contextmanager
import hashlib
import io
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

from . import kubernetes, release, supply
from .catalog import ARCH, decode, encode, require, select, sha
from .inventory import inventory
from .oci import base

LAYOUT = encode({"imageLayoutVersion": "1.0.0"})
MAX_MANIFEST = 1024**2
CHUNK = 1024**2
INDEX = "release.json"
ARCHIVE = "images.tar"


def member(name, size):
    info = tarfile.TarInfo(name)
    info.mode = 0o444
    info.size = size
    return info


def descriptor(key, registry, arch, digest, size):
    platform = dict(os="linux", architecture=arch)
    if arch == "arm64":
        platform["variant"] = "v8"
    # Import the same fully qualified digest that the CRI will look up. An
    # import by tag alone may leave the digest registered under a local alias.
    reference = f"{registry}/{key}@{digest}"
    return dict(mediaType=base.MANIFEST, platform=platform, digest=digest, size=size,
                annotations={"io.containerd.image.name": reference,
                             "org.opencontainers.image.ref.name": reference})


def index(children):
    return encode(dict(schemaVersion=2, mediaType=base.INDEX, manifests=children))


def dependencies(raw, expected):
    """Trust the descriptors only after verifying the manifest against the checkout."""
    require(len(raw) <= MAX_MANIFEST and "sha256:" + sha(raw) == expected, "bundle-manifest")
    doc = decode(raw, MAX_MANIFEST)
    require(doc["mediaType"] == base.MANIFEST and doc["schemaVersion"] == 2
            and doc["config"]["mediaType"] == base.CONFIG
            and all(layer["mediaType"] == base.LAYER for layer in doc["layers"]), "bundle-media")
    return [doc["config"], *doc["layers"]]


@contextmanager
def single(key, arch, cache, images, work, *, media=None):
    if media is not None:
        # The media reader verifies the complete selection and the restored image.
        with media(key, arch) as source, tarfile.open(source, mode="r:") as archive:
            yield archive
    elif images is not None:
        source = images / (key + ".tar")
        release.verify_image(key, source, arch)
        with tarfile.open(source, mode="r:") as archive:
            yield archive
    else:
        with TemporaryDirectory(dir=work) as tmp:
            release.package(key, cache, tmp, arch=arch)
            with tarfile.open(Path(tmp) / (key + ".tar"), mode="r:") as archive:
                yield archive


def merge(names, registry, arch, path, *, cache, images, media=None):
    """Copy only the selected platform manifests and their reachable content. Never extract."""
    children = []
    written = set()
    with path.open("xb") as stream, tarfile.open(fileobj=stream, mode="w|",
                                                  format=tarfile.USTAR_FORMAT) as archive:
        def put(name, data):
            archive.addfile(member(name, len(data)), io.BytesIO(data))

        put("oci-layout", LAYOUT)
        for key in names:
            digest = release.release(key, arch)["manifest"]
            name = base.blob(digest)
            with single(key, arch, cache, images, path.parent, media=media) as src:
                raw = src.extractfile(name).read(MAX_MANIFEST + 1)
                entries = dependencies(raw, digest)
                children.append(descriptor(key, registry, arch, digest, len(raw)))
                put(name, raw)
                for entry in entries:
                    blob = base.blob(entry["digest"])
                    if blob not in written:
                        archive.addfile(member(blob, entry["size"]), src.extractfile(blob))
                        written.add(blob)
        put("index.json", index(children))


class Reader:
    """Only accept our exact USTAR framing. Bound reads before allocating data or parsing JSON."""

    def __init__(self, source):
        self.stream = source
        self.hash = hashlib.sha256()

    def take(self, n):
        raw = self.stream.read(n)
        require(len(raw) == n, "short-bundle")
        self.hash.update(raw)
        return raw

    def field(self, name, *, value=None, entry=None):
        header = self.take(tarfile.BLOCKSIZE)
        try:
            info = tarfile.TarInfo.frombuf(header, "ascii", "strict")
        except tarfile.HeaderError as exc:
            raise ValueError("bundle-header") from exc
        size = info.size
        require(size >= 0 and header == member(name, size).tobuf(tarfile.USTAR_FORMAT),
                "bundle-member")
        result = None
        if entry is not None:
            require(size == entry["size"], "bundle-blob-size")
            digest = hashlib.sha256()
            remaining = size
            while remaining:
                part = self.take(min(remaining, CHUNK))
                digest.update(part)
                remaining -= len(part)
            require("sha256:" + digest.hexdigest() == entry["digest"], "bundle-blob")
        else:
            require(size <= MAX_MANIFEST, "bundle-size")
            result = self.take(size)
            require(value is None or result == value, "bundle-content")
        padding = -size % tarfile.BLOCKSIZE
        require(self.take(padding) == bytes(padding), "bundle-padding")
        return result

    def finish(self):
        end = 2 * tarfile.BLOCKSIZE
        n = end + (-(self.stream.tell() + end) % tarfile.RECORDSIZE)
        require(self.take(n) == bytes(n) and self.stream.read(1) == b"", "bundle-trailer")
        return dict(bytes=self.stream.tell(), sha256=self.hash.hexdigest())


def verify_layout(names, registry, arch, path):
    """Stream each unique layer exactly once, checking it against a pinned platform manifest."""
    children = []
    verified = {}
    with path.open("rb") as stream:
        reader = Reader(stream)
        reader.field("oci-layout", value=LAYOUT)
        for key in names:
            digest = release.release(key, arch)["manifest"]
            raw = reader.field(base.blob(digest))
            children.append(descriptor(key, registry, arch, digest, len(raw)))
            for entry in dependencies(raw, digest):
                blob = base.blob(entry["digest"])
                if blob not in verified:
                    reader.field(blob, entry=entry)
                    verified[blob] = entry
                require(verified[blob] == entry, "conflicting-bundle-blob")
        reader.field("index.json", value=index(children))
        return reader.finish()


def files(names, registry, parallelism, arch, study):
    plan = kubernetes.render(names, registry, parallelism, study=study, arch=arch)
    work = {"Job", "ConfigMap"}
    data = {}
    for filename, selected in (("policy.json", False), ("workloads.json", True)):
        items = [item for item in plan["items"] if (item["kind"] in work) == selected]
        data[filename] = encode(dict(plan, items=items))
    data["inventory.cdx.json"] = encode(inventory(names, arch))
    if study is not None:
        data["study.json"] = encode(study)
    return data


def summary(names, arch, registry, parallelism, data, archive):
    hashes = {name: dict(bytes=len(blob), sha256=sha(blob)) for name, blob in data.items()}
    hashes[ARCHIVE] = archive
    return dict(revision="mog.lfe-bundle/v1", mode="synthetic", operational_authority=False,
                projects=names, architecture=arch, registry=registry, parallelism=parallelism,
                files=hashes)


def verify(names, registry, folder, *, parallelism=1, arch=ARCH, study=None):
    """Reconstruct all expected files from the approved selection. Never trust a supplied index."""
    names = select(names)
    folder = supply.directory(folder)
    data = files(names, registry, parallelism, arch, study)
    paths = list(folder.iterdir())
    require({p.name for p in paths} == set(data) | {INDEX, ARCHIVE}
            and all(p.is_file() and not p.is_symlink() for p in paths), "bundle-files")
    for name, expected in data.items():
        with (folder / name).open("rb") as stream:
            require(stream.read(len(expected) + 1) == expected, "bundle-document")
    archive = verify_layout(names, registry, arch, folder / ARCHIVE)
    expected = encode(summary(names, arch, registry, parallelism, data, archive))
    with (folder / INDEX).open("rb") as stream:
        require(stream.read(len(expected) + 1) == expected, "bundle-index")
    return dict(verified=True, release_sha256=sha(expected), images=len(names), archive=archive)


def create(names, registry, folder, *, parallelism=1, arch=ARCH, study=None,
           cache=None, images=None, media=None):
    """Assemble in a private staging directory. Publish release.json last and never overwrite."""
    names = select(names)
    folder = Path(folder).absolute()
    parent = supply.directory(folder.parent)
    require(not folder.exists() and not folder.is_symlink(), "output-exists")
    require(sum(x is not None for x in (cache, images, media)) == 1, "choose-image-source")
    data = files(names, registry, parallelism, arch, study)
    if cache is not None:
        cache = supply.directory(cache)
        supply.prepare(names, cache, arch=arch)
    elif images is not None:
        images = supply.directory(images)
    with TemporaryDirectory(prefix="mog-transfer-", dir=parent) as tmp:
        stage = Path(tmp)
        merge(names, registry, arch, stage / ARCHIVE, cache=cache, images=images, media=media)
        archive = verify_layout(names, registry, arch, stage / ARCHIVE)
        doc = encode(summary(names, arch, registry, parallelism, data, archive))
        for name, raw in {**data, INDEX: doc}.items():
            (stage / name).write_bytes(raw)
        folder.mkdir(mode=0o700)
        for name in [*data, ARCHIVE, INDEX]:
            (stage / name).chmod(0o600)
            os.link(stage / name, folder / name)
    return dict(verified=True, release_sha256=sha(doc), images=len(names), archive=archive)
