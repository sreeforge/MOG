"""A transferable OCI layout with one multi-platform index per selected project."""
from contextlib import ExitStack, contextmanager
import io
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

from . import bundle, release, study, supply
from .catalog import PYTHON, catalog, require, select, sha
from .oci import base

ARCHES = tuple(sorted(PYTHON))


def child(arch, pin, raw):
    platform = dict(architecture=arch, os="linux")
    if arch == "arm64":
        platform["variant"] = "v8"
    item = dict(mediaType=base.MANIFEST, platform=platform, digest=pin["manifest"], size=len(raw))
    require("sha256:" + sha(bundle.index([item])) == pin["index"], "portable-platform")
    return item


def named_index(key, entries, *, multi):
    data = bundle.index(entries)
    digest = "sha256:" + sha(data)
    tag = f"localhost/mog-lfe-{key}:" + ("multi-" if multi else "lab-") + digest[7:23]
    item = dict(mediaType=base.INDEX, digest=digest, size=len(data),
                annotations={label: tag for label in base.LABELS})
    return item, data


def write(names, path, cache, images, *, media=None):
    """Read only trusted platform archives. Share identical layers across the whole selection."""
    indexes, seen = [], set()
    with path.open("xb") as stream, tarfile.open(fileobj=stream, mode="w|",
                                                format=tarfile.USTAR_FORMAT) as archive:
        def literal(name, raw):
            archive.addfile(bundle.member(name, len(raw)), io.BytesIO(raw))

        literal("oci-layout", bundle.LAYOUT)
        for key in names:
            variants = []
            for arch in ARCHES:
                source = images[arch] if images is not None else None
                pin = release.release(key, arch)
                with bundle.single(key, arch, cache, source, path.parent, media=media) as src:
                    name = base.blob(pin["manifest"])
                    raw = src.extractfile(name).read(bundle.MAX_MANIFEST + 1)
                    entries = bundle.dependencies(raw, pin["manifest"])
                    variants.append(child(arch, pin, raw))
                    literal(name, raw)
                    for part in entries:
                        blob = base.blob(part["digest"])
                        if blob not in seen:
                            archive.addfile(bundle.member(blob, part["size"]), src.extractfile(blob))
                            seen.add(blob)
            item, data = named_index(key, variants, multi=True)
            literal(base.blob(item["digest"]), data)
            indexes.append(item)
        literal("index.json", bundle.index(indexes))


def inspect(names, stream):
    """Check the entire graph in order. Retain offsets, never extract supplied paths."""
    indexes, known, members, projects = [], {}, {}, {}
    reader = bundle.Reader(stream)
    reader.field("oci-layout", value=bundle.LAYOUT)
    for key in names:
        variants = []
        for arch in ARCHES:
            pin = release.release(key, arch)
            name = base.blob(pin["manifest"])
            raw = reader.field(name)
            entries = bundle.dependencies(raw, pin["manifest"])
            variant = child(arch, pin, raw)
            variants.append(variant)
            single, data = named_index(key, [variant], multi=False)
            parts = {"oci-layout": bundle.LAYOUT, "index.json": bundle.index([single]),
                     base.blob(pin["index"]): data, name: raw}
            for part in entries:
                blob = base.blob(part["digest"])
                if blob not in known:
                    offset = stream.tell() + tarfile.BLOCKSIZE
                    reader.field(blob, entry=part)
                    known[blob] = part, offset
                desc, position = known[blob]
                require(desc == part, "conflicting-portable-blob")
                parts[blob] = (position, part["size"])
            members[key, arch] = parts
        item, data = named_index(key, variants, multi=True)
        reader.field(base.blob(item["digest"]), value=data)
        indexes.append(item)
        projects[key] = dict(index=item["digest"], platforms={v["platform"]["architecture"]: v["digest"]
                                                             for v in variants})
    reader.field("index.json", value=bundle.index(indexes))
    result = dict(revision="mog.lfe-portable/v1", mode="synthetic", operational_authority=False,
                  projects=projects, archive=reader.finish())
    return result, members


def declared_projects(scope):
    """The operator declares membership independently of the archive being read."""
    if scope == "all":
        return select(["all"])
    if scope == "labs":
        return sorted(catalog(labs=True).keys() - catalog().keys())
    return study.read_study(Path(scope))["projects"]


@contextmanager
def inputs(names, media):
    """Check even unused projects and overlaps. Keep at most one restored archive at a time."""
    if media is None:
        yield None
        return
    require(1 <= len(media) <= len(catalog(labs=True)), "media-count")
    with ExitStack() as stack:
        providers = {}
        for scope, archive in media:
            keys = declared_projects(scope)
            get = stack.enter_context(source(keys, archive))
            for key in keys:
                providers.setdefault(key, get)
        require(set(names) <= set(providers), "missing-media-project")
        yield lambda key, arch: providers[key](key, arch)


def create(names, path, *, cache=None, images=None, media=None):
    names = select(names, labs=True)
    path = Path(path).absolute()
    parent = supply.directory(path.parent)
    require(not path.exists() and not path.is_symlink(), "output-exists")
    require(sum(v is not None for v in (cache, images, media)) == 1, "choose-image-source")
    if cache is not None:
        cache = supply.directory(cache)
        for arch in ARCHES:
            supply.prepare(names, cache, arch=arch)
    elif images is not None:
        require(type(images) is dict and set(images) == set(ARCHES), "both-platforms-required")
        images = {arch: supply.directory(folder) for arch, folder in images.items()}
    with TemporaryDirectory(prefix="mog-portable-", dir=parent) as tmp:
        stage = Path(tmp) / "images.tar"
        with inputs(names, media) as provider:
            write(names, stage, cache, images, media=provider)
        result = verify(names, stage)
        stage.chmod(0o600)
        os.link(stage, path)
        return result


def restore(stream, parts, destination):
    """Reconstruct the original deterministic USTAR bytes from checked offsets."""
    with destination.open("xb") as out, tarfile.open(fileobj=out, mode="w|",
                                                    format=tarfile.USTAR_FORMAT) as archive:
        for name, part in sorted(parts.items()):
            if isinstance(part, bytes):
                archive.addfile(bundle.member(name, len(part)), io.BytesIO(part))
            else:
                offset, length = part
                stream.seek(offset)
                archive.addfile(bundle.member(name, length), stream)


def checked_path(path):
    path = Path(path).absolute()
    require(path.is_file() and path.resolve() == path, "portable-file")
    return path


@contextmanager
def source(names, path, scope="selection"):
    """Verify the entire declared medium before offering individual archives to a runtime."""
    selected = select(names, labs=True)
    require(type(scope) is list or scope in ("selection", "all", "labs"), "unknown-media-scope")
    if type(scope) is list:
        expected = select(scope)
    else:
        expected = selected if scope == "selection" else declared_projects(scope)
    require(set(selected) <= set(expected), "outside-portable-selection")
    with checked_path(path).open("rb") as stream:
        _, members = inspect(expected, stream)

        @contextmanager
        def image(key, arch):
            require(key in selected and arch in ARCHES, "outside-portable-selection")
            with TemporaryDirectory(prefix="mog-run-") as temp:
                folder = supply.directory(Path(temp).resolve())
                file = folder / (key + ".tar")
                restore(stream, members[key, arch], file)
                file.chmod(0o600)
                # Check the restored bytes against the release even if the
                # archive changed after the initial scan.
                release.verify_image(key, file, arch)
                yield file

        yield image


def verify(names, path, *, output=None, arch=None, only=None):
    names = select(names, labs=True)
    path = checked_path(path)
    require((output is None and arch is None and only is None) or
            (output is not None and arch in ARCHES), "restore-platform-and-directory")
    keys = names if only is None else select(only, labs=True)
    require(set(keys) <= set(names), "outside-portable-selection")
    with path.open("rb") as stream:
        result, members = inspect(names, stream)
        if output is None:
            return result
        folder = Path(output).absolute()
        parent = supply.directory(folder.parent)
        require(not folder.exists() and not folder.is_symlink(), "output-exists")
        with TemporaryDirectory(prefix="mog-platform-", dir=parent) as tmp:
            for key in keys:
                file = Path(tmp) / (key + ".tar")
                restore(stream, members[key, arch], file)
                release.verify_image(key, file, arch)
                file.chmod(0o600)
            folder.mkdir(mode=0o700)
            for key in keys:
                name = key + ".tar"
                os.link(Path(tmp) / name, folder / name)
        return dict(result, restored=keys, architecture=arch)
