"""Pinned browser modules. No CDN, import map, build step, extension registry or user path."""
from io import BytesIO
from gzip import GzipFile
from lfe.catalog import ROOT, decode, require, sha

LOCK_SHA256 = "1fc194ea95e5f4fa406cc9055eacf2b54e361c1d8da7637b8d7b7dd109dab194"
PUBLIC = ("/three.module.js", "/three.core.js", "/three.LICENSE")
ASSETS = ("twin.html", "twin.css", "twin.js", "twin-ui.js", "twin-icons.js", "twin-settings.js",
          "twin-panels.js", "twin-map.js", "twin-scene.js", "twin-geometry.js", "twin-plan.js", "twin-survey.js",
          "twin-evidence.js", "twin-coil.js", "twin-machines.js", "twin-campus.js")
STATIC = {("/twin" if f == "twin.html" else "/" + f):
          (f, "text/javascript" if f.endswith(".js") else "text/" + f.split(".")[-1]) for f in ASSETS}
STATIC.update({k: (None, "text/javascript" if k.endswith(".js") else "text/plain") for k in PUBLIC})
FILES = tuple("energy/" + f for f in ASSETS) + (
    "energy/vendor/three.core.js.gz", "energy/vendor/three.module.js.gz",
    "energy/vendor/three.LICENSE", "energy/vendor/three.lock.json")


def _read(name, limit):
    path = ROOT / "energy" / "vendor" / name
    require(path.is_file() and path.resolve() == path and path.stat().st_size <= limit, "renderer-file")
    with path.open("rb") as data:
        return data.read(limit + 1)


def module(path):
    require(path in PUBLIC, "unknown-module")
    raw = _read("three.lock.json", 2048)
    require(sha(raw) == LOCK_SHA256, "renderer-lock")
    lock = decode(raw)
    name = path[1:]
    if path.endswith(".js"):
        asset = lock["assets"][name]
        packed = _read(name + ".gz", asset["bytes"])
        require(len(packed) == asset["bytes"] and sha(packed) == asset["sha256"], "renderer-archive")
        with GzipFile(fileobj=BytesIO(packed), mode="rb") as stream:
            data = stream.read(asset["plain"] + 1)
        require(len(data) == asset["plain"], "renderer-size")
    else:
        data = _read(name, 4096)
    require(sha(data) == lock["sha256"][name], "renderer-bytes")
    return data
