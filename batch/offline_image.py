"""Build or check one deterministic Linux worker image from a local, pinned OCI archive.

No registry access, archive extraction, build daemon, host binary copying or runtime invocation.
The supplied platform-manifest digest must already be trusted by the caller.
"""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tarfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "application/vnd.oci.image."
INDEX = PREFIX + "index.v1+json"
MANIFEST = PREFIX + "manifest.v1+json"
CONFIG = PREFIX + "config.v1+json"
LAYER = PREFIX + "layer.v1.tar+gzip"
MAX = 256 * 1024 * 1024
REPOSITORY = "localhost/mog-screen"
LABELS = ("org.opencontainers.image.ref.name", "io.containerd.image.name",
          "com.apple.containerization.image.name")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def encoded(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def blob(pin):
    check(re.fullmatch(r"sha256:[0-9a-f]{64}", pin), "invalid digest")
    return "blobs/sha256/" + pin[7:]


def document(raw):
    def unique(pairs):
        value = dict(pairs)
        check(len(value) == len(pairs), "duplicate field")
        return value

    check(len(raw) <= 1024 * 1024, "oversized metadata")
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    check(isinstance(obj, dict), "object required")
    return obj


def archive(data):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as out:
        for name, value in sorted(data.items()):
            item = tarfile.TarInfo(name)
            if value is None:
                item.type = tarfile.DIRTYPE
                item.mode = 0o755
                out.addfile(item)
            else:
                item.size = len(value)
                item.mode = 0o444
                out.addfile(item, io.BytesIO(value))
    return output.getvalue()


def payload():
    files = {"opt/mog": None}
    for name, path in [("worker.py", ROOT / "batch/worker.py"), ("LICENSE", ROOT / "LICENSE")]:
        check(path.resolve() == path and path.is_file(), "invalid source")
        files["opt/mog/" + name] = path.read_bytes()
    return layer_bytes(files)


def layer_bytes(files):
    raw = archive(files)
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as gz:
        gz.write(raw)
    return output.getvalue(), digest(raw)


def diff_id(raw):
    total = 0
    h = hashlib.sha256()
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
        while part := f.read(1024 * 1024):
            total += len(part)
            check(total <= MAX, "oversized layer")
            h.update(part)
    return "sha256:" + h.hexdigest()


def read_base(path, pin):
    """Read only objects reachable from the approved single-platform manifest."""
    blob(pin)
    check(path.stat().st_size <= MAX, "oversized archive")
    objects = {}
    with tarfile.open(path, "r:") as tar:
        for i, item in enumerate(tar):
            check(i < 256, "too many members")
            if item.isdir():
                check(item.name in (".", "blobs", "blobs/sha256"), "unexpected directory")
                continue
            check(item.isreg() and not item.issparse() and 0 <= item.size <= MAX, "nonregular entry")
            check(item.name not in objects, "duplicate entry")
            check(item.name in ("index.json", "oci-layout") or
                  re.fullmatch(r"blobs/sha256/[a-f0-9]{64}", item.name), "unexpected path")
            objects[item.name] = item

        def fetch(desc, kind):
            check(desc["mediaType"] == kind, "unexpected media type")
            key = desc["digest"]
            info = objects[blob(key)]
            check(type(desc["size"]) is int and info.size == desc["size"], "descriptor size")
            raw = tar.extractfile(info).read()
            check(digest(raw) == key, "descriptor hash")
            return raw

        layout = document(tar.extractfile(objects["oci-layout"]).read())
        check(layout == {"imageLayoutVersion": "1.0.0"}, "unsupported layout")
        index = document(tar.extractfile(objects["index.json"]).read())
        check(index["schemaVersion"] == 2, "bad index")
        desc, = index["manifests"]
        if desc["mediaType"] == INDEX:
            sub = document(fetch(desc, INDEX))
            check(sub["schemaVersion"] == 2, "bad platform index")
            desc, = sub["manifests"]
        check(desc["digest"] == pin, "platform manifest pin mismatch")
        manifest = document(fetch(desc, MANIFEST))
        check(manifest["schemaVersion"] == 2 and manifest["mediaType"] == MANIFEST, "bad manifest")
        cfg = document(fetch(manifest["config"], CONFIG))
        platform = {k: cfg[k] for k in ("os", "architecture", "variant") if k in cfg}
        check(platform["os"] == "linux" and platform["architecture"] in ("arm64", "amd64"),
              "unsupported target")
        check(desc.get("platform", platform) == platform, "platform mismatch")
        check(cfg["rootfs"]["type"] == "layers", "bad rootfs")
        layers = []
        compressed = 0
        for descriptor in manifest["layers"]:
            compressed += descriptor["size"]
            check(compressed <= MAX, "oversized layer set")
            layers.append(fetch(descriptor, LAYER))
        check(layers and list(map(diff_id, layers)) == cfg["rootfs"]["diff_ids"], "base diff IDs")
    return platform, layers, cfg["rootfs"]["diff_ids"]


def build(base, pin):
    return assemble(base, pin, payload(), REPOSITORY, "worker.py", ["day"])


def assemble(base, pin, application, repository, script, default):
    platform, layers, ids = read_base(base, pin)
    layer, delta = application
    layout = {"oci-layout": encoded({"imageLayoutVersion": "1.0.0"})}

    def put(raw, kind):
        key = digest(raw)
        layout[blob(key)] = raw
        return dict(mediaType=kind, digest=key, size=len(raw))

    # Reuse verified filesystem layers only. Host environment, build secrets and base
    # runtime settings (including commands and volume declarations) do not carry over.
    runtime = dict(User="65532:65532", WorkingDir="/opt/mog", Cmd=default,
                   Entrypoint=["/usr/local/bin/python3", "-I", "-B", "-S", "/opt/mog/" + script],
                   Env=["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8"])
    config = dict(**platform, config=runtime, rootfs=dict(type="layers", diff_ids=ids + [delta]))
    manifest = dict(schemaVersion=2, mediaType=MANIFEST, config=put(encoded(config), CONFIG),
                    layers=[put(raw, LAYER) for raw in layers + [layer]],
                    annotations={"org.opencontainers.image.base.digest": pin})
    child = put(encoded(manifest), MANIFEST)
    child["platform"] = platform
    index = put(encoded(dict(schemaVersion=2, mediaType=INDEX, manifests=[child])), INDEX)
    tag = repository + ":lab-" + index["digest"][7:23]
    index["annotations"] = {key: tag for key in LABELS}
    layout["index.json"] = encoded(dict(schemaVersion=2, mediaType=INDEX, manifests=[index]))
    raw = archive(layout)
    check(len(raw) <= MAX, "oversized output")
    return raw, dict(platform=platform, tag=tag, base=pin, index=index["digest"],
                     manifest=child["digest"], config=manifest["config"]["digest"],
                     application_layer=digest(layer), tar=digest(raw), bytes=len(raw))


INVALID = (OSError, ValueError, tarfile.TarError, EOFError, KeyError, TypeError,
           RecursionError, zlib.error)


def verify(base, pin, path):
    raw, report = build(base, pin)
    check(path.is_file() and not path.is_symlink() and path.stat().st_size == len(raw)
          and path.read_bytes() == raw, "image differs from offline rebuild")
    return report


def roundtrip(base, pin, path):
    """Allow repacked tar headers, directory records and outer index formatting only."""
    raw, report = build(base, pin)
    check(path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX, "bad export")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as source, tarfile.open(path, "r:") as out:
        missing = set(source.getnames())
        for i, item in enumerate(out):
            check(i < 256, "oversized export")
            if item.isdir() and item.name in (".", "blobs", "blobs/sha256"):
                continue
            check(item.isreg() and not item.issparse() and item.name in missing, "unexpected file")
            missing.remove(item.name)
            original = source.extractfile(item.name).read()
            if item.name == "index.json":
                check(0 <= item.size <= 1024 * 1024, "bad index size")
                check(encoded(document(out.extractfile(item).read())) == encoded(document(original)),
                      "altered outer descriptor")
            else:
                check(item.size == len(original) and out.extractfile(item).read() == original,
                      "changed content")
        check(not missing, "missing content")
    return dict(**report, comparison="repacked-objects-match",
                repacked_tar=digest(path.read_bytes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["build", "verify", "roundtrip"])
    parser.add_argument("base", type=Path)
    parser.add_argument("manifest")
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        if args.operation == "build":
            raw, report = build(args.base, args.manifest)
            with args.archive.open("xb") as f:
                f.write(raw)
        elif args.operation == "roundtrip":
            report = roundtrip(args.base, args.manifest, args.archive)
        else:
            report = verify(args.base, args.manifest, args.archive)
    except INVALID as exc:
        print("Image withheld:", type(exc).__name__, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
