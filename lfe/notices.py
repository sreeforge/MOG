"""Offline copies of the pinned project-level license and notice files for a selection."""
from pathlib import Path
import re
from urllib.parse import quote, urlsplit

from . import layers, supply
from .catalog import ARCH, HERE, decode, encode, recipe, require, select, sha

SOURCE = "raw.githubusercontent.com"
INDEX = "index.json"


def repositories(name, arch):
    """Cover the catalog project and secondary repositories used for raw GitHub inputs."""
    row, lock = recipe(name, arch)
    sources = {row["repository"] + "@" + row["revision"]}
    for item in layers.artifacts(lock, arch).values():
        location = urlsplit(item["url"])
        if location.hostname == SOURCE:
            owner, repo, revision, _ = location.path.lstrip("/").split("/", 3)
            require(re.fullmatch("[0-9a-f]{40}", revision), "unpinned-notice-source")
            sources.add(owner + "/" + repo + "@" + revision)
    return sources


def manifest(names, arch=ARCH):
    pins = decode((HERE / "notice-lock.json").read_bytes())
    names = select(names, labs=True)
    repos, files = {}, {}
    for name in names:
        for key in repositories(name, arch):
            repos.setdefault(key, []).append(name)
    for key in sorted(repos):
        repo, revision = key.split("@")
        require(key in pins and type(pins[key]) is dict and pins[key], "missing-project-notices")
        for path, item in sorted(pins[key].items()):
            require(re.fullmatch(r"(?:LICENSES/)?[A-Za-z][A-Za-z0-9 ._-]{0,95}", path)
                    and not path.endswith((".", " ")), "notice-path")
            supply.item_check(item)
            require(set(item) == {"size", "sha256"} and item["size"] <= 1024**2, "notice-pin")
            filename = f"{len(files) + 1:03d}-" + repo.replace("/", "--") + "--" + path.replace("/", "--")
            require(len(filename) <= 240 and Path(filename).name == filename, "notice-filename")
            url = f"https://{SOURCE}/{repo}/{revision}/{quote(path)}"
            files[filename] = dict(item, projects=repos[key], url=url)
    return dict(revision="mog.lfe-project-notices/v1", scope="selected-project-sources",
                complete_dependency_review=False, projects=names, architecture=arch, files=files)


def prepare(names, cache, *, arch=ARCH, fetch=False):
    folder = supply.directory(cache)
    inputs = {}
    for item in manifest(names, arch)["files"].values():
        inputs.setdefault(item["sha256"], item)
    for item in inputs.values():
        if fetch:
            supply.download(folder, item, item["url"])
        else:
            layers.verified(folder, item)
    return dict(objects=len(inputs), bytes=sum(v["size"] for v in inputs.values()))


def verify(names, directory, *, arch=ARCH):
    folder = supply.directory(directory)
    doc = manifest(names, arch)
    data = encode(doc)
    require({p.name for p in folder.iterdir()} == {*doc["files"], INDEX}, "notice-file-set")
    for filename, item in {**doc["files"], INDEX: dict(size=len(data), sha256=sha(data))}.items():
        path = folder / filename
        require(not path.is_symlink() and path.is_file() and path.stat().st_size == item["size"]
                and layers.file_hash(path) == item["sha256"], "notice-mismatch")
    return dict(verified=True, files=len(doc["files"]), index_sha256=sha(data),
                scope=doc["scope"], complete_dependency_review=False)


def create(names, cache, output, *, arch=ARCH):
    source = supply.directory(cache)
    folder = Path(output).absolute()
    supply.directory(folder.parent)
    require(not folder.exists() and not folder.is_symlink(), "output-exists")
    doc = manifest(names, arch)
    # Preflight all inputs before publishing anything. The index is written last.
    sources = {k: layers.verified(source, v) for k, v in doc["files"].items()}
    folder.mkdir(mode=0o700)
    for name in [*sources, INDEX]:
        path = folder / name
        with path.open("xb") as stream:
            path.chmod(0o600)
            stream.write(encode(doc) if name == INDEX else sources[name].read_bytes())
    return verify(names, folder, arch=arch)
