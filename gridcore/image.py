"""Build a network-free OCI archive from a reviewed local cache, never from a tag."""
import argparse
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from contingency import continuity, model
from contingency.deploy import pinned_digest
from energy import study
from lfe import bases, catalog, layers, oci, supply
from lfe.catalog import ROOT, encode, require, sha
from .settings import unique_flags

ENTRY = ["/usr/local/bin/python3", "-I", "-B", "-S", "/opt/mog/gridcore/entry.py"]
MODES = ("sqlite", "postgres")
FILES = tuple(sorted(set(model.FILES) | set(continuity.FILES) | set(study.SOURCES) | {
    "capacity/api.py", "capacity/store.py", "capacity/index.html", "capacity/style.css",
    "capacity/app.js", "energy/alternatives.py", "energy/api.py", "energy/app.js",
    "energy/editor.js", "energy/evidence.py", "energy/examples.py", "energy/index.html",
    "energy/optimization.py", "energy/records.py", "energy/recovery.py", "energy/report.py",
    "energy/results.js", "energy/schema.py", "energy/storage.py", "energy/style.css",
    "energy/ui.js", "gridcore/__init__.py", "gridcore/__main__.py", "gridcore/changes.py",
    "gridcore/http.py", "gridcore/entry.py", "gridcore/local.py", "gridcore/metrics.py",
    "gridcore/reconcile.py", "gridcore/server.py",
    "gridcore/settings.py", "gridcore/workspace.py", "lfe/layers.py", "markets/__init__.py",
    "markets/clock.json", "postgres/__init__.py", "postgres/backend.py", "review/__init__.py",
    "review/lineage.py", "review/readers.py",
}))


def wheels(arch, mode):
    require(arch in catalog.PYTHON and mode in MODES, "image-profile")
    selected = {"shapeshifter": ["h11-0.16.0"]}
    if mode == "postgres":
        selected["data-services"] = ["psycopg-3.3.11", "psycopg-binary-3.3.11",
                                     "typing-extensions-4.16.0"]
    result = {}
    for project, names in selected.items():
        available = layers.artifacts(catalog.recipe(project, arch)[1], arch)
        for name in names:
            result[name] = available[name]
    return result


def application(files=FILES):
    for name in files:
        path = ROOT / name
        require(path.is_file() and path.resolve() == path and path.is_relative_to(ROOT),
                "untrusted-program")
        yield name, path.read_bytes()


def _pack(cache, output, arch, project, runtime, files, pins, *, database=False):
    """Common OCI writer for service and lab allowlists. Never inherit a base entrypoint."""
    cache = supply.directory(cache)
    output = Path(output).absolute()
    supply.directory(output.parent)
    require(not output.exists() and not output.is_symlink(), "new-output-required")
    platform, blobs, ids = bases.cached_base(cache, "python", arch)
    base = (catalog.DATABASE if database else catalog.PYTHON)[arch]
    inventory = {}
    with TemporaryDirectory(dir=output.parent) as tmp:
        if database:
            platform, blobs, ids = bases.database_base(
                cache, (platform, blobs, ids), Path(tmp) / "python.gz")
        payload = Path(tmp) / "application.gz"
        with layers.layer(payload, arch) as out:
            for path, raw in application(files):
                out.put("opt/mog/" + path, raw)
                inventory[path] = sha(raw)
            for key, item in pins.items():
                out.artifact(layers.verified(cache, item), key, item)
        archive = Path(tmp) / "image.tar"
        meta = oci.assemble(project, platform, [*blobs, payload], [*ids, layers.unpacked_hash(payload)],
                            archive, runtime, source=base)
        archive.chmod(0o600)
        os.link(archive, output)
    return dict(meta, base=base, code_sha256=sha(encode(inventory)), files=inventory,
                mode="synthetic", operational_authority=False)


def build(cache, output, arch, mode):
    pins = wheels(arch, mode)
    runtime = dict(User="65532:65532", WorkingDir="/opt/mog", Entrypoint=ENTRY.copy(),
                   Cmd=["version"], Env=["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8",
                                         "TZ=UTC", "HOME=/nonexistent"])
    project = "gridcore-" + ("pg" if mode == "postgres" else "local")
    meta = _pack(cache, output, arch, project, runtime, FILES, pins)
    return dict(meta, revision="mog.private-image/v1", backend=mode,
                wheels={k: v["sha256"] for k, v in pins.items()})


def _compare(builder, cache, archive, arch, mode):
    archive = Path(archive).absolute()
    supply.directory(archive.parent)
    require(archive.is_file() and not archive.is_symlink(), "invalid-archive")
    with TemporaryDirectory(dir=archive.parent) as tmp:
        expected = builder(cache, Path(tmp) / "compare.tar", arch, mode)
        require(archive.stat().st_size == expected["bytes"] and
                "sha256:" + layers.file_hash(archive) == expected["tar"], "different-archive")
    return dict(expected, byte_match=True, authenticated=False)


def verify(cache, archive, arch, mode, image=None):
    expected = _compare(build, cache, archive, arch, mode)
    if image is not None:
        require(pinned_digest(image) == expected["manifest"], "different-image")
    return expected


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("build", "verify", "inputs"))
    parser.add_argument("--arch", required=True, choices=tuple(catalog.PYTHON))
    parser.add_argument("--backend", required=True, choices=MODES)
    parser.add_argument("--cache")
    parser.add_argument("--archive")
    parser.add_argument("--image", help="also verify the deployment reference against the rebuilt manifest")
    argv = sys.argv[1:] if argv is None else argv
    opts = parser.parse_args(argv)
    try:
        unique_flags(argv)
        require(opts.image is None or opts.action == "verify", "unexpected-image")
        if opts.action == "inputs":
            require(opts.cache is None and opts.archive is None, "unexpected-path")
            doc = dict(python=bases.definitions(opts.arch)["python"],
                       wheels=wheels(opts.arch, opts.backend))
        else:
            require(opts.cache and opts.archive, "missing-path")
            if opts.action == "verify":
                doc = verify(opts.cache, opts.archive, opts.arch, opts.backend, opts.image)
            else:
                doc = build(opts.cache, opts.archive, opts.arch, opts.backend)
        print(encode(doc).decode())
        return 0
    except (KeyError, ValueError, OSError, TypeError):
        print("Withheld. Check the pinned inputs, platform and archive path.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
