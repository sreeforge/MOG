"""Repeatable local acceptance suite and an offline checker for its complete receipt set."""
from . import compatibility, evidence, release, runtime, study
from .catalog import PYTHON, catalog, decode, encode, require, select, sha

MAX_CAPTURE = 4 * 1024**2
FIXED = ("fixed", "repeat")


def selection(names, labs=False):
    selected = select(names, labs=True)
    if labs:
        extras = catalog(labs=True).keys() - catalog().keys()
        selected = sorted(set(selected) | extras)
    return selected


def cases(names):
    for mode in FIXED:
        yield mode, names, None
    projects = sorted(set(names) & catalog().keys())
    if projects:
        for mode in ("standard", "alternate"):
            yield mode, projects, study.template(projects, alternate=mode == "alternate")


def capture(names, arch, records):
    """Rebuild the expected case table, image list, input hashes and aggregate evidence."""
    names = select(names, labs=True)
    require(type(arch) is str and arch in PYTHON, "unsupported-platform")
    require(type(records) is dict and records.keys() == {name for name, _, _ in cases(names)},
            "qualification-cases")
    images = {key: release.release(key, arch)["manifest"] for key in names}
    reports = {}
    total = 0
    for name, keys, doc in cases(names):
        rows = records[name]
        sequence = study.ordered(keys) if doc else keys
        require(type(rows) is list and len(rows) == len(keys) and
                all(type(r) is dict and r.get("architecture") == arch for r in rows) and
                [r.get("project") for r in rows] == sequence, "qualification-selection")
        report = evidence.compose(keys, rows, study=doc)
        reports[name] = dict(receipts=len(rows), comparisons=len(report["comparisons"]),
                             comparison_sha256=report["comparison_sha256"])
        total += len(rows)
    require(encode(records["fixed"]) == encode(records["repeat"]), "nonrepeatable-check")
    header = dict(revision="mog.lfe-qualification/v1", architecture=arch, projects=names,
                  mode="synthetic", operational_authority=False, authenticated=False,
                  cases=reports, total_receipts=total, manifests=images, records=records)
    result = dict(header, qualification_sha256=sha(encode(header)))
    require(len(encode(result)) < MAX_CAPTURE, "qualification-size")
    return result


def execute(names, **options):
    names = select(names, labs=True)
    records = {name: runtime.run(keys, study=doc, **options) for name, keys, doc in cases(names)}
    return capture(names, records["fixed"][0]["architecture"], records)


def read(names, arch, stream):
    obj = decode(stream.read(MAX_CAPTURE + 1), MAX_CAPTURE)
    require(isinstance(obj, dict), "qualification-object")
    expected = capture(names, arch, obj.get("records"))
    require(encode(expected) == encode(obj), "qualification-mismatch")
    return expected


def review(names, arch, stream, *, other=None):
    names = select(names, labs=True)
    data = read(names, arch, stream)
    result = dict(revision="mog.lfe-qualification-review/v1", mode="synthetic", operational_authority=False,
                  authenticated=False, projects=names, cases=data["cases"], receipts=data["total_receipts"],
                  qualification_sha256={arch: data["qualification_sha256"]})
    if other is not None:
        second, = set(PYTHON) - {arch}
        with other.open("rb") as src:
            peer = read(names, second, src)
        result["qualification_sha256"][second] = peer["qualification_sha256"]
        result["receipts"] += peer["total_receipts"]
        result["matching_results_sha256"] = {}
        for name, keys, doc in cases(names):
            rows = {arch: data["records"][name], second: peer["records"][name]}
            proof = compatibility.parity(keys, rows, doc=doc)
            result["matching_results_sha256"][name] = proof["results_sha256"]
    return result
