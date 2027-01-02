"""Read-only program twin. No credentials, network calls, identity enumeration or remediation."""
import re

from hardware.twin import examples, model, renderer
from hardware.values import digest, fields, hash_value
from lfe.catalog import ROOT, decode, encode, require, sha
from . import inventory

REVISION = "mog.platform-check/v1"
INDEX = "mog.platform-files/v1"
INDEX_BYTES = 65_536


def _group(path):
    if path.startswith("energy/vendor/"):
        return "renderer"
    if path.startswith(("hardware/twin/", "energy/twin", "energy/companies/", "examples/twin-")):
        return "facilities"
    if path.startswith(("hardware/", "energy/hardware", "examples/hardware-")):
        return "hardware"
    if path.startswith(("gridcore/", "capacity/", "postgres/")):
        return "workspace"
    return "studies"


def exercise():
    """Run an actual deterministic signal-to-image replay and denied command on fictional data."""
    f = model.Facility(examples.example())
    p = f.ops.proposal(f.ops.profiles["aerial"], f.head)
    require(not p["holds"], "exercise-held")
    f.append(f.head, "Check", dict(kind="simulate", profile="aerial", proposal=p["sha256"],
                                  fault="none", confirmed=True))
    photo = f.ops.jobs["Check"]["photo"]
    f.append(f.head, "Deny", dict(kind="control", asset="TX-01"))
    require(f.audit[-1]["outcome"] == "no-device-channel" and
            f.hardware.signals["oil"]["latest"]["milli"] == 86000 and
            f.power["unserved_w_min"] == 0 and photo["synthetic"] and
            model.restore(f.record()).head == f.head, "exercise-mismatch")
    return f.head


def _compare(reference, expected, actual):
    """Treat index keys as opaque identifiers. Never open a supplied path.

    The top-level code digest is independently supplied. Recompute it over every
    reference entry before classifying a change. Only grouped counts cross the API.
    """
    require(expected is not None, "baseline-required")
    require(type(reference) is str and 0 < len(reference) <= INDEX_BYTES, "baseline-file")
    data = decode(reference.encode("utf-8"), INDEX_BYTES)
    fields(data, "revision code_sha256 files operational_authority", "baseline-file")
    require(data["revision"] == INDEX and data["operational_authority"] is False, "baseline-file")
    entries = data["files"]
    require(type(entries) is dict and 1 <= len(entries) <= 512, "baseline-file")
    for name, pin in entries.items():
        require(len(name) <= 160 and re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*(?:\.[a-zA-Z0-9_-]+)*",
                                                name), "baseline-entry")
        hash_value(pin)
    require(digest(entries) == expected == data["code_sha256"], "baseline-binding")
    delta = {}
    for name in sorted(entries.keys() | actual.keys()):
        g = delta.setdefault(_group(name), dict(matched=0, added=0, changed=0, missing=0))
        status = ("added" if name not in entries else "missing" if name not in actual else
                  "changed" if entries[name] != actual[name] else "matched")
        g[status] += 1
    return dict(groups=delta, index_sha256=digest(data), authenticated=False)


def inspect(expected=None, *, startup=None, service=None, reference=None):
    """Compare on-disk bytes with the package at launch and/or an independent baseline."""
    if expected is not None:
        hash_value(expected)
    if startup is not None:
        hash_value(startup)
    groups = {}
    manifest, holds = {}, []
    for path in inventory.FILES:
        group = groups.setdefault(_group(path), dict(bytes=0, files=0, missing=0))
        try:
            file = ROOT / path
            require(file.is_file() and file.resolve() == file and file.is_relative_to(ROOT)
                    and file.stat().st_size <= 8*1024*1024, "untrusted-program")
            with file.open("rb") as stream:
                raw = stream.read(8*1024*1024+1)
            require(len(raw) <= 8*1024*1024, "untrusted-program")
        except (OSError, ValueError, RuntimeError):
            group["missing"] += 1
            continue
        manifest[path] = sha(raw)
        group["files"] += 1
        group["bytes"] += len(raw)
    for key, group in groups.items():
        group["sha256"] = digest({p: h for p, h in manifest.items() if _group(p) == key})
        if group["missing"]:
            holds.append("unreadable-" + key)
    pin = digest(manifest) if not holds else None
    if expected is not None and expected != pin:
        holds.append("baseline-mismatch")
    if startup is not None and startup != pin:
        holds.append("changed-since-start")
    try:
        for path in renderer.PUBLIC:
            renderer.module(path)
    except (OSError, ValueError, RuntimeError):
        holds.append("renderer-check")
    trial = None
    try:
        trial = exercise()
    except (ValueError, KeyError, TypeError, IndexError):
        holds.append("replay-check")
    if service and not service["ready"]:
        holds.append("workspace-unready")
    record = dict(revision=REVISION, groups=groups, code_sha256=pin, expected_sha256=expected,
                  startup_match=None if startup is None else startup == pin,
                  baseline_match=None if expected is None else expected == pin,
                  exercise_sha256=trial, process=service, holds=sorted(holds),
                  next="isolate-and-review" if holds else "retain-receipt" if expected else "compare-baseline",
                  operational_authority=False, physical_host_verified=False, changes_applied=False)
    if reference is not None:
        record["comparison"] = _compare(reference, expected, manifest)
    return dict(record, receipt=digest(record))


def verify(expected):
    value = inspect(hash_value(expected))
    require(not value["holds"] and value["baseline_match"], "service-check-held")
    return value


def file_index(expected):
    """Create a portable reference only after the offline exercise and a second matching read."""
    verify(expected)
    files = {path: sha(raw) for path, raw in inventory.application()}
    data = dict(revision=INDEX, code_sha256=expected, files=files, operational_authority=False)
    # Use the same limits and independently bound digest as the workspace importer.
    _compare(encode(data).decode("utf-8"), expected, files)
    return data
