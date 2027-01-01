"""One serving source inventory, shared by the offline builder and the running process."""
from contingency import continuity, model
from energy import study
from lfe.catalog import ROOT, encode, require, sha

FILES = tuple(sorted(set(model.FILES) | set(continuity.FILES) | set(study.SOURCES) | {
    "capacity/api.py", "capacity/store.py", "capacity/index.html", "capacity/style.css",
    "capacity/app.js", "energy/alternatives.py", "energy/api.py", "energy/app.js",
    "energy/editor.js", "energy/evidence.py", "energy/examples.py", "energy/index.html",
    "energy/optimization.py", "energy/records.py", "energy/recovery.py", "energy/report.py",
    "energy/results.js", "energy/schema.py", "energy/storage.py", "energy/style.css",
    "energy/ui.js", "gridcore/__init__.py", "gridcore/__main__.py", "gridcore/changes.py",
    "gridcore/entry.py", "gridcore/http.py", "gridcore/inventory.py", "gridcore/local.py",
    "gridcore/metrics.py", "gridcore/reconcile.py", "gridcore/server.py",
    "gridcore/settings.py", "gridcore/workspace.py", "lfe/layers.py", "markets/__init__.py",
    "markets/clock.json", "postgres/__init__.py", "postgres/backend.py", "review/__init__.py",
    "review/lineage.py", "review/readers.py",
}))


def application(files=FILES):
    for name in files:
        path = ROOT / name
        require(path.is_file() and path.resolve() == path and path.is_relative_to(ROOT),
                "untrusted-program")
        yield name, path.read_bytes()


def fingerprint():
    """Read once at startup from the trusted, immutable source mount."""
    return sha(encode({path: sha(raw) for path, raw in application()}))
