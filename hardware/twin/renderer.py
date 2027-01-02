"""Pinned browser modules. No CDN, import map, build step, extension registry or user path."""
from io import BytesIO
from gzip import GzipFile
from lfe.catalog import ROOT, decode, require, sha

LOCK_SHA256 = "1fc194ea95e5f4fa406cc9055eacf2b54e361c1d8da7637b8d7b7dd109dab194"
PUBLIC = ("/three.module.js", "/three.core.js", "/three.LICENSE")
ASSETS = ("twin.html", "twin.css", "twin.js", "twin-ui.js", "twin-icons.js", "twin-settings.js",
          "twin-brands.js", "twin-companies.js", "twin-catalog.js", "twin-companies.css", "twin-catalog.css",
          "twin-panels.js", "twin-map.js", "twin-scene.js", "twin-geometry.js", "twin-plan.js", "twin-survey.js",
          "twin-evidence.js", "twin-coil.js", "twin-machines.js", "twin-campus.js")
STATIC = {("/twin" if f == "twin.html" else "/" + f):
          (f, "text/javascript" if f.endswith(".js") else "text/" + f.split(".")[-1]) for f in ASSETS}
STATIC.update({k: (None, "text/javascript" if k.endswith(".js") else "text/plain") for k in PUBLIC})
# Illustration sheets are local static files. Inventory names are never resource paths.
ART = {
    "features": "28ceafafca774ae8cf41f43aa3aa184e44e4c8555004d1eefd5a6496f59c9aca",
    "field": "b35134c3079d2b61e8daa5b5cc3c2316070a177d0281a82ce0b17bc09b8be103",
    "marks": "e99de86249b4e26eff61f485eca7923e58fa408943ded0f1e3c81fbaa523aa9b",
    "plant": "86086d5fb5d2436a025a593be55b549bffc49cace84148c261b915a6cc981dcc",
    "reactor": "736fdf4898a65d9318d4ad3124470dddbc7add1735bf948c2cea0e996f8bbac1",
    "stark": "ddfdc1ec71127274cf97d95b301cdd79911df27414184b7e6f84240eb832b7a3",
    "supply": "8e177c247fd353a905c8007548589924ae5822019ad53e71af24cc02abd6bc2a",
    "work": "080c92b7181cee6dbd9c4d358d2f6cb57e519117f86beb5de38db6928332379a",
}
ILLUSTRATIONS = {"/twin-" + k + ".webp": digest for k, digest in ART.items()}
STATIC.update({"/twin-" + k + ".webp": ("companies/" + k + ".webp", "image/webp") for k in ART})
FILES = tuple("energy/" + f for f, _ in STATIC.values() if f) + (
    "energy/vendor/three.core.js.gz", "energy/vendor/three.module.js.gz",
    "energy/vendor/three.LICENSE", "energy/vendor/three.lock.json")


def _read(name, limit, folder="vendor"):
    path = ROOT / "energy" / folder / name
    require(path.is_file() and path.resolve() == path and path.stat().st_size <= limit, "renderer-file")
    with path.open("rb") as data:
        return data.read(limit + 1)


def illustration(path):
    require(path in ILLUSTRATIONS, "unknown-illustration")
    raw = _read(STATIC[path][0], 256 * 1024, "")
    require(sha(raw) == ILLUSTRATIONS[path], "illustration-bytes")
    return raw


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
