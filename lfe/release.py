"""Check release pins from a trusted checkout. This module never loads or runs an image."""
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .catalog import ARCH, decode, identity, platform_files, require
from .layers import file_hash
from .oci import build
from .supply import directory

DIGEST = re.compile(r"sha256:[a-f0-9]{64}")


def release(name, arch=ARCH):
    info = identity(name, arch)
    images = decode((platform_files(arch) / "images.json").read_bytes())
    require(name in images, "missing-image-pin")
    image = images[name]
    require(type(image) is dict and set(image) == {
        "manifest", "index", "tar", "architecture", "bytes", "recipe_sha256"}, "bad-image-fields")
    require(image["recipe_sha256"] == info["recipe_sha256"], "stale-image")
    require(all(type(image[k]) is str and DIGEST.fullmatch(image[k]) for k in ("manifest", "index", "tar"))
            and image["architecture"] == arch and type(image["bytes"]) is int and image["bytes"] > 0,
            "bad-image-pin")
    return image


def verify_image(name, path, arch=ARCH):
    pin = release(name, arch)
    path = Path(path)
    require(path.is_file() and path.resolve() == path.absolute() and path.stat().st_size == pin["bytes"]
            and "sha256:" + file_hash(path) == pin["tar"], "archive-mismatch")
    return dict(project=name, **pin)


def package(name, cache, destination, *, arch=ARCH):
    """Publish only complete, verified archives. Refuse existing files including symlinks."""
    release(name, arch)
    cache = directory(cache)
    folder = directory(destination, create=True)
    file = folder / (name + ".tar")
    require(not file.exists() and not file.is_symlink(), "output-exists")
    with TemporaryDirectory(prefix="mog-archive-", dir=folder) as tmp:
        stage = Path(tmp) / "image.tar"
        info = build(name, None, cache, stage, arch=arch)
        approved = verify_image(name, stage, arch)
        require(all(approved[k] == info[k] for k in ("index", "manifest", "recipe_sha256")),
                "built-image-mismatch")
        stage.chmod(0o600)
        os.link(stage, file)
    return info


def review(names, *, arch=ARCH, cache=None):
    """Compute recipe impact and optionally measure candidate bytes. Never write pins or keep images."""
    from . import supply
    from .catalog import select

    names = select(names, labs=True)
    pins = decode((platform_files(arch) / "images.json").read_bytes())
    require(type(pins) is dict, "invalid-image-pins")
    if cache is not None:
        cache = directory(cache)
        supply.prepare(names, cache, arch=arch)
    checks = {}
    for name in names:
        recipe = identity(name, arch)["recipe_sha256"]
        stored = pins.get(name)
        state = "missing"
        if name in pins:
            require(type(stored) is dict and type(stored.get("recipe_sha256")) is str
                    and re.fullmatch("[0-9a-f]{64}", stored["recipe_sha256"]), "invalid-recipe-digest")
            state = "changed" if recipe != stored["recipe_sha256"] else "current"
            if state == "current":
                require(release(name, arch) == stored, "changed-during-review")
        entry = dict(recipe=state, recipe_sha256=recipe)
        if cache is not None:
            with TemporaryDirectory(prefix="mog-review-") as tmp:
                path = Path(tmp) / "image.tar"
                info = build(name, None, cache, path, arch=arch)
                require(info["recipe_sha256"] == recipe and info["architecture"] == arch
                        and path.stat().st_size == info["bytes"] and "sha256:" + file_hash(path) == info["tar"],
                        "unstable-candidate")
                entry["candidate"] = {k: info[k] for k in
                                      ("manifest", "index", "tar", "architecture", "bytes", "recipe_sha256")}
                entry["matches_pin"] = entry["candidate"] == stored
        checks[name] = entry
    return dict(revision="mog.lfe-build-review/v1", architecture=arch, rebuilt=cache is not None,
                qualified=False, approved=False, projects=checks)
