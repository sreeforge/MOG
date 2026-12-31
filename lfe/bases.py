"""Consume the selected base image manifests and their reachable blobs, never a tag."""
import io
from pathlib import Path
import tarfile

from batch import offline_image as layout
from .catalog import ARCH, DATABASE, PYTHON, decode, platform_files, require
from .layers import layer, unpacked_hash, verified

POSTGRES = DATABASE[ARCH]


def definitions(arch=ARCH):
    records = decode((platform_files(arch) / "bases.json").read_bytes())
    require(records["python"]["manifest"] == PYTHON[arch] and records["postgres"]["manifest"] == DATABASE[arch],
            "wrong-base-pin")
    return records


def manifest(cache, ref):
    item = dict(sha256=ref["manifest"][7:], size=ref["bytes"])
    meta = decode(verified(cache, item).read_bytes())
    require(meta["schemaVersion"] == 2 and meta["mediaType"] == layout.MANIFEST
            and meta["config"]["mediaType"] == layout.CONFIG
            and 1 <= len(meta["layers"]) <= 24
            and all(item["mediaType"] == layout.LAYER for item in meta["layers"]),
            "unsupported-manifest")
    return meta


def blob(desc):
    layout.blob(desc["digest"])
    return dict(sha256=desc["digest"][7:], size=desc["size"])


def cached_base(cache, key, arch=ARCH):
    doc = manifest(cache, definitions(arch)[key])
    config = decode(verified(cache, blob(doc["config"])).read_bytes())
    platform = {k: config[k] for k in ("architecture", "os", "variant") if k in config}
    require(platform["os"] == "linux" and platform["architecture"] == arch
            and config["rootfs"]["type"] == "layers", "wrong-platform")
    layers = [verified(cache, blob(x)) for x in doc["layers"]]
    ids = [unpacked_hash(f) for f in layers]
    require(ids == config["rootfs"]["diff_ids"], "base-layer-digest")
    return platform, layers, ids


def archive(value):
    if isinstance(value, Path):
        return tarfile.open(value, mode="r:gz")
    return tarfile.open(fileobj=io.BytesIO(value), mode="r:gz")


def database_base(cache, python, destination):
    """Layer CPython on a matching Bookworm PostgreSQL image. No inherited entrypoint."""
    arch = python[0]["architecture"]
    platform, pg, ids = cached_base(cache, "postgres", arch)
    require(platform == python[0] and ids[0] == python[2][0], "incompatible-base")
    accounts = {}
    for src in pg:
        with archive(src) as tar:
            for member in tar:
                if member.name in ("etc/passwd", "etc/group"):
                    require(member.isfile() and member.size < 65536, "account-file")
                    accounts[member.name] = tar.extractfile(member).read()
    require(len(accounts) == 2, "missing-account-file")
    with layer(destination, arch) as out:
        for name, data in sorted(accounts.items()):
            require(b":65532:" not in data and b"moglab:" not in data, "account-conflict")
            fields = b"65532::/tmp:/usr/sbin/nologin" if name == "etc/passwd" else b""
            out.put(name, data.rstrip() + b"\nmoglab:x:65532:" + fields + b"\n")
        for src in python[1][2:]:
            with archive(src) as tar:
                for m in tar:
                    if not m.isfile() or "/site-packages/" in m.name:
                        continue
                    if m.name == "usr/local/bin/python3.12":
                        binary = tar.extractfile(m).read()
                        out.put("usr/local/bin/python3", binary, executable=True)
                        out.put(m.name, binary, executable=True)
                    elif m.name.startswith(("usr/local/lib/python3.12/", "usr/local/lib/libpython")):
                        out.put(m.name, tar.extractfile(m).read(), bool(m.mode & 0o111))
        require("usr/local/bin/python3" in out.names, "missing-runtime")
    return platform, pg + [destination], ids + [unpacked_hash(destination)]
