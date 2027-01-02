"""One serving source inventory, shared by the offline builder and the running process."""
from contingency import continuity, model
from energy import study
from hardware import training
from hardware.twin import renderer
from lfe.catalog import ROOT, encode, require, sha

FILES = tuple(sorted(set(model.FILES) | set(continuity.FILES) | set(study.SOURCES) | set(training.FILES) | set(renderer.FILES) | {
    "examples/twin-readers.json", "gridcore/selfcheck.py",
    "hardware/twin/__init__.py", "hardware/twin/__main__.py", "hardware/twin/connectors.py", "hardware/twin/examples.py",
    "hardware/twin/imagery.py", "hardware/twin/inspection.py", "hardware/twin/missions.py", "hardware/twin/model.py",
    "hardware/twin/companies.py", "hardware/twin/renderer.py", "hardware/twin/service.py", "hardware/twin/spatial.py",
    "hardware/twin/supply.py", "hardware/twin/trace.py", "hardware/twin/tiles.py",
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
    "energy/hardware.html", "energy/hardware.css", "energy/hardware.js", "energy/hardware-view.js",
    "energy/hardware-forms.js", "energy/hardware-trace.js",
    "hardware/__init__.py", "hardware/bridge.py", "hardware/catalog.py", "hardware/examples.py",
    "hardware/assurance.py", "hardware/cim.py", "hardware/markup.py", "hardware/profiles.py",
    "hardware/components.py", "hardware/disturbance.py",
    "hardware/exchange.py", "hardware/field.py", "hardware/fleet.py", "hardware/messages.py", "hardware/onboard.py",
    "hardware/readings.py", "hardware/response.py", "hardware/series.py",
    "hardware/service.py", "hardware/site.py", "hardware/telemetry.py",
    "hardware/training.py", "hardware/values.py", "hardware/workflow.py",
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
