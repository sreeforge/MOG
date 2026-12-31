"""Explicit acquisition only. Every object is pinned before the first network request."""
import hashlib
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

from batch import offline_image
from .bases import blob, definitions, manifest
from .catalog import ARCH, HEX, ROOT, decode, recipe, require
from .layers import artifacts, MAX_MEMBER, verified

ORIGINS = frozenset({
    "archive.apache.org", "deb.debian.org", "dl.k8s.io", "downloads.apache.org",
    "files.pythonhosted.org", "github.com", "nodejs.org", "raw.githubusercontent.com",
    "registry.npmjs.org", "repo.maven.apache.org",
})
REDIRECTS = ORIGINS | {
    "cdn.dl.k8s.io", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
    "production.cloudflare.docker.com", "production.cloudfront.docker.com",
}
HUB = {"registry-1.docker.io", "auth.docker.io"}


def safe_url(url, hosts):
    loc = urlsplit(url)
    require(loc.scheme == "https" and loc.netloc in hosts and loc.path.startswith("/")
            and not loc.fragment and "\\" not in url and all(32 < ord(c) < 127 for c in url),
            "unsupported-url")


class PublicRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe_url(newurl, REDIRECTS)
        # Registry authorization is an unredirected header and must never reach a CDN.
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def remote(url, *, token=None, media=None):
    safe_url(url, ORIGINS | HUB)
    request = Request(url, headers={"User-Agent": "MOG-offline-acquisition/1"})
    if token is not None:
        require(urlsplit(url).netloc == "registry-1.docker.io", "unexpected-registry")
        request.add_unredirected_header("Authorization", "Bearer " + token)
    if media:
        request.add_header("Accept", media)
    return build_opener(ProxyHandler({}), PublicRedirects()).open(request, timeout=90)


def directory(path, *, create=False):
    """Keep cached upstream files, outputs and scratch space out of the checkout."""
    target = Path(path).absolute()
    require(target.resolve() == target and not target.is_relative_to(ROOT), "external-directory")
    if create:
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(target.is_dir() and not target.is_symlink(), "directory-required")
    return target


def item_check(item):
    require(isinstance(item, dict) and type(item.get("size")) is int
            and 0 < item["size"] <= MAX_MEMBER and type(item.get("sha256")) is str
            and HEX.fullmatch(item["sha256"]), "invalid-pin")


def download(cache, item, url, **options):
    """Write a new digest only after both the size and SHA-256 have matched."""
    item_check(item)
    target = cache / item["sha256"]
    if target.exists() or target.is_symlink():
        return verified(cache, item)
    with tempfile.TemporaryDirectory(dir=cache) as folder:
        stage = Path(folder) / "incoming"
        digest = hashlib.sha256()
        remaining = item["size"]
        with remote(url, **options) as stream, stage.open("xb") as writer:
            require(stream.status == 200, "bad-status")
            while remaining > 0:
                part = stream.read(min(remaining, 1024 * 1024))
                require(part, "short-download")
                remaining -= len(part)
                writer.write(part)
                digest.update(part)
            require(stream.read(1) == b"" and digest.hexdigest() == item["sha256"],
                    "download-mismatch")
        try:
            os.link(stage, target)
        except FileExistsError:
            return verified(cache, item)
    return target


def inputs(names, arch=ARCH):
    unique = {}
    for project in names:
        _, lock = recipe(project, arch)
        for key, item in artifacts(lock, arch).items():
            require(re.fullmatch(r"[a-zA-Z0-9._+~-]{1,160}", key), "invalid-input-id")
            item_check(item)
            safe_url(item["url"], ORIGINS)
            old = unique.setdefault(item["sha256"], item)
            require(old["size"] == item["size"], "conflicting-pin")
    return unique


def base_keys(names):
    return ["python", "postgres"] if any("database" in recipe(n)[1] for n in names) else ["python"]


def registry(cache, kind, fetch, arch=ARCH):
    ref = definitions(arch)[kind]
    repo = ref["repository"]
    require(repo == "library/" + kind, "unsupported-base-repository")
    token = None

    def get(item, *, doc=False):
        nonlocal token
        if fetch and not (cache / item["sha256"]).exists():
            if token is None:
                # Anonymous, read-only pull for one public repository. No local Docker credentials.
                auth = "https://auth.docker.io/token?service=registry.docker.io&scope=repository:"
                with remote(auth + repo + ":pull") as response:
                    token = decode(response.read(65537), 65536)["token"]
            path = "/manifests/" if doc else "/blobs/"
            url = f"https://registry-1.docker.io/v2/{repo}{path}sha256:{item['sha256']}"
            download(cache, item, url, token=token, media=offline_image.MANIFEST if doc else None)
        else:
            verified(cache, item)
        return item

    items = [get(dict(size=ref["bytes"], sha256=ref["manifest"][7:]), doc=True)]
    meta = manifest(cache, ref)
    return items + [get(blob(desc)) for desc in [meta["config"], *meta["layers"]]]


def prepare(names, path, *, fetch=False, arch=ARCH):
    """Rechecking a complete cache never contacts the network."""
    cache = directory(path, create=fetch)
    items = inputs(names, arch)
    for kind in base_keys(names):
        for item in registry(cache, kind, fetch, arch):
            items.setdefault(item["sha256"], item)
    for key, item in sorted(items.items()):
        if "url" not in item:
            continue
        if fetch:
            for attempt in range(3):
                try:
                    download(cache, item, item["url"])
                    break
                except (URLError, TimeoutError) as err:
                    if attempt == 2 or (isinstance(err, HTTPError) and err.code in (400, 401, 403, 404)):
                        raise ValueError("unavailable-input-" + key) from None
                    time.sleep(2 ** attempt)
        else:
            verified(cache, item)
    return dict(objects=len(items), bytes=sum(v["size"] for v in items.values()))
