"""Divide a study into disjoint, independently reviewable Kubernetes transfers."""
import gzip
from pathlib import Path
import tarfile

from . import bundle, combine, kubernetes, release, study, supply
from .catalog import ARCH, PYTHON, catalog, encode, require, sha


def image(key, registry, arch, images, expanded=None, *, media=None):
    """Only count layers after verifying the single-platform archive against release pins."""
    with bundle.single(key, arch, None, images, None, media=media) as archive:
        digest = release.release(key, arch)["manifest"]
        raw = archive.extractfile(bundle.base.blob(digest)).read(bundle.MAX_MANIFEST + 1)
        dependencies = bundle.dependencies(raw, digest)
        if expanded is not None:
            for layer in dependencies[1:]:
                blob = layer["digest"]
                if blob not in expanded:
                    with archive.extractfile(bundle.base.blob(blob)) as source, gzip.GzipFile(fileobj=source) as data:
                        expanded[blob] = sum(len(block) for block in iter(lambda: data.read(1024**2), b""))
    return bundle.descriptor(key, registry, arch, digest, len(raw)), dependencies


def size(members, images):
    """Exact bytes of images.tar, including padding, shared layers and the final USTAR record."""
    block = tarfile.BLOCKSIZE

    def entry(length):
        return block + length + (-length % block)

    total = entry(len(bundle.LAYOUT))
    children, seen = [], {}
    for key in sorted(members):
        descriptor, dependencies = images[key]
        children.append(descriptor)
        total += entry(descriptor["size"])
        for item in dependencies:
            digest = item["digest"]
            if digest not in seen:
                seen[digest] = item
                total += entry(item["size"])
            require(seen[digest] == item, "conflicting-bundle-blob")
    total += entry(len(bundle.index(children))) + 2 * block
    return total + (-total % tarfile.RECORDSIZE)


def unpacked(members, images, expanded):
    """Count one layer tar stream per unique compressed digest in a bundle."""
    layers = {row["digest"] for key in members for row in images[key][1][1:]}
    return sum(expanded[digest] for digest in layers)


def groups(images, limit, jobs, *, expanded=None, import_limit=None):
    """Largest first. Prefer sharing bytes, then the tightest fit, then the earliest group."""
    def fits(keys, archive):
        return import_limit is None or archive + unpacked(keys, images, expanded) <= import_limit

    sizes = {key: size([key], images) for key in images}
    parts = []
    current = []
    for key in sorted(sizes, key=lambda k: (-sizes[k], k)):
        require(sizes[key] <= limit, "oversize-project-" + key)
        require(fits([key], sizes[key]), "oversize-import-" + key)
        choices = []
        for i, names in enumerate(parts):
            if len(names) < jobs:
                after = size(names + [key], images)
                if after <= limit and fits(names + [key], after):
                    choices.append((after - current[i], limit - after, i))
        if choices:
            change, _, i = min(choices)
            parts[i].append(key)
            current[i] += change
        else:
            parts.append([key])
            current.append(sizes[key])
    return [sorted(part) for part in parts]


def partition(doc, registry, images, output, *, max_mib, max_jobs=None, max_import_mib=None,
              arch=ARCH, media=None):
    """Plan from real image archives. Leave the source and all release artifacts untouched."""
    projects = study.check_study(doc)["projects"]
    require(arch in PYTHON, "unsupported-platform")
    registry = kubernetes.prefix(registry)
    require(type(max_mib) is int and 1 <= max_mib <= 1048576, "archive-size-limit")
    if max_jobs is None:
        max_jobs = len(projects)
    require(type(max_jobs) is int and 1 <= max_jobs <= len(catalog()), "job-count-limit")
    require((images is None) != (media is None), "choose-image-source")
    if images is not None:
        images = supply.directory(images)
    output = Path(output).absolute()
    supply.directory(output.parent)
    require(not output.exists() and not output.is_symlink(), "output-exists")
    expanded, ceiling = None, None
    if max_import_mib is not None:
        require(type(max_import_mib) is int and 1 <= max_import_mib <= 1048576, "import-size-limit")
        expanded, ceiling = {}, max_import_mib * 1024**2
    metadata = {k: image(k, registry, arch, images, expanded, media=media) for k in projects}
    limit = max_mib * 1024**2
    parts = groups(metadata, limit, max_jobs, expanded=expanded, import_limit=ceiling)
    require(sorted(k for part in parts for k in part) == projects, "partition-membership")
    files, selections = {}, []
    for i, names in enumerate(parts, 1):
        filename = f"study-{i:02d}.json"
        raw = encode(combine.subset(doc, names))
        files[filename] = raw
        selections.append(dict(study=filename, study_sha256=sha(raw), projects=names,
                               images_tar_bytes=size(names, metadata)))
    index = dict(revision="mog.lfe-partition/v1", mode="synthetic", operational_authority=False,
                 study_sha256=sha(encode(doc)), registry=registry, architecture=arch,
                 max_images_tar_bytes=limit, max_jobs=max_jobs, parts=selections,
                 single_archive_bytes=size(projects, metadata),
                 total_archive_bytes=sum(item["images_tar_bytes"] for item in selections))
    if expanded is not None:
        index["max_import_bytes"] = ceiling
        for part in selections:
            amount = unpacked(part["projects"], metadata, expanded)
            part.update(layer_tar_bytes=amount, import_bytes=amount + part["images_tar_bytes"])
            require(part["import_bytes"] <= ceiling, "import-size-limit")
    output.mkdir(mode=0o700)
    for filename, raw in {**files, "partition.json": encode(index)}.items():
        with (output / filename).open("xb") as stream:
            (output / filename).chmod(0o600)
            stream.write(raw)
    return index
