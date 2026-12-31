"""The checked-in component definitions are the only recipe registry."""

import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "lfe"
BASE = "sha256:413bab3bc2e1bc14f71d29c71d145ea22d68feec25963f766508908417faec71"
ARCH = "arm64"
PYTHON = {
    "arm64": BASE,
    "amd64": "sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7",
}
DATABASE = {
    "arm64": "sha256:b8c48310284a3933076303c9dec9aaab124e08ffd58d974a6241487a8860f23f",
    "amd64": "sha256:c971265bf9c7e0a53d124a8d1d08ec8ced4d51476eba8ae119301a925f8b83f5",
}
SLUG = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
HEX = re.compile(r"[a-f0-9]{64}")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _bounds(raw):
    # Count containers before parsing. Escapes and bracket characters inside
    # strings do not contribute to nesting. Avoid interpreter-dependent limits.
    quoted = False
    depth = 0
    for match in re.finditer(rb'"|\\.|[\[\]{}]', raw):
        char = match[0]
        if char == b'"':
            quoted = not quoted
        elif not quoted:
            depth += 1 if char in (b"{", b"[") else -1
            require(0 <= depth <= 32, "json-depth")


def decode(raw, limit=4 * 1024 * 1024):
    def unique(pairs):
        obj = dict(pairs)
        require(len(pairs) == len(obj), "duplicate-key")
        return obj

    def integer(text):
        require(len(text) <= 24, "oversized-integer")
        return int(text)

    require(type(raw) is bytes and 0 < len(raw) <= limit, "invalid-size")
    _bounds(raw)
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_int=integer)
        encode(obj)  # reject NaN and overflow in exponents
        return obj
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid-json") from exc


def catalog(*, labs=False):
    rows = decode((HERE / "catalog.json").read_bytes())
    if labs:
        rows += decode((HERE / "labs.json").read_bytes())
    index = {}
    fields = {"id", "name", "repository", "revision", "url", "operation", "scope",
              "deadline_seconds", "memory_mib"}
    scopes = {"codec", "host-tool", "metric", "model", "simulation", "solver",
              "specification", "validator"}
    if labs:
        scopes.add("service-lab")
    for row in rows:
        require(type(row) is dict and row.keys() == fields, "catalog-fields")
        require(all(type(row[k]) is str and row[k].isprintable() and 0 < len(row[k]) <= 255
                    for k in fields - {"deadline_seconds", "memory_mib"}), "catalog-label")
        require(row["scope"] in scopes and row["url"].startswith(
            ("https://lfenergy.org/projects/", "https://kafka.apache.org/")), "catalog-origin")
        require(type(row["memory_mib"]) is int and 256 <= row["memory_mib"] <= 3072 and
                type(row["deadline_seconds"]) is int and 30 <= row["deadline_seconds"] <= 540,
                "catalog-limits")
        name = row["id"]
        require(SLUG.fullmatch(name) and len(name) <= 32 and name not in index and name != "all",
                "invalid-project")
        require(re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", row["repository"])
                and re.fullmatch(r"[0-9a-f]{40}", row["revision"]), "unpinned-source")
        index[name] = row
    return index


def select(names, *, labs=False):
    index = catalog(labs=labs)
    require(type(names) in (list, tuple), "expected-project-list")
    if list(names) == ["all"]:
        return sorted(catalog())
    require(names and all(type(n) is str and n in index for n in names), "unknown-project")
    require(len(names) == len(set(names)), "duplicate-project")
    return sorted(names)


def platform_files(arch):
    require(type(arch) is str and arch in PYTHON, "unsupported-platform")
    return HERE if arch == ARCH else HERE / arch


def native_inputs(inputs, arch):
    """Use common source pins except for concrete platform-specific packages."""
    folder = platform_files(arch)
    changes = None
    selected = {}
    for key, item in inputs.items():
        if arch != ARCH and re.search("arm64|aarch64", item["url"], re.I):
            if changes is None:
                changes = decode((folder / "inputs.json").read_bytes())
            change = changes.get(item["sha256"])
            require(type(change) is dict and change.keys() == {"key", "item"}
                    and change["item"].keys() == item.keys()
                    and change["item"].get("format") == item.get("format")
                    and not re.search("arm64|aarch64", change["item"]["url"], re.I),
                    "missing-native-input")
            key, item = change["key"], change["item"]
        require(key not in selected, "duplicate-native-input")
        selected[key] = item
    return selected


def recipe(name, arch=ARCH):
    row = catalog(labs=True)[select([name], labs=True)[0]]
    require(name == row["id"], "single-project-required")
    lock = decode((HERE / "locks" / (name + ".json")).read_bytes())
    require(type(lock) is dict and {"id", "inputs"} <= lock.keys() <= {
        "id", "inputs", "include", "database"} and lock["id"] == name, "wrong-lock")
    require(type(lock["inputs"]) is dict and 1 <= len(lock["inputs"]) <= 512, "invalid-lock")
    include = lock.get("include", [])
    require(type(include) is list and all(type(p) is str for p in include)
            and len(include) == len(set(include)), "invalid-code-list")
    lock["inputs"] = native_inputs(lock["inputs"], arch)
    if "database" in lock:
        require(lock["database"] == DATABASE[ARCH], "unsupported-database-base")
        lock["database"] = DATABASE[arch]
    return row, lock


def code_files(name, lock):
    paths = {"LICENSE", "lfe/worker.py", "lfe/catalog.py", "lfe/parameters.py",
             "lfe/checks/" + name.replace("-", "_") + ".py"}
    paths.update(lock.get("include", []))
    for path in sorted(paths):
        source = ROOT / path
        require((path in ("LICENSE", "examples/hyphae-inventory.json") or re.fullmatch(
            r"(?:lfe|postgres|electrical|exchange|capacity)/[a-zA-Z0-9/_-]+\.(?:py|json|cpp|c|java|sql)",
            path)) and source.is_file() and source.resolve() == source and source.is_relative_to(ROOT)
                and ".." not in source.parts and path == source.relative_to(ROOT).as_posix(),
                "invalid-source-path")
        yield path, source.read_bytes()


def identity(name, arch=ARCH):
    row, lock = recipe(name, arch)
    files = {path: sha(data) for path, data in code_files(name, lock)}
    fingerprint = sha(encode(dict(project=row, lock=lock, code=files, base=PYTHON[arch], architecture=arch)))
    return dict(project=name, architecture=arch, operation=row["operation"], scope=row["scope"],
                recipe_sha256=fingerprint)
