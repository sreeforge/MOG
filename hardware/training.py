"""Allowlisted, invented recordings delivered with the same application as their readers."""
from lfe.catalog import ROOT, decode, require
from . import examples, onboard, series, site
from .values import MAX_INPUT, REVISION, choice

# Keys are constants included in the application manifest. Files are never supplied by URL.
LESSONS = {
    "exchange": (REVISION, "Control center exchanges", "See a held tie reading and an unmapped port."),
    "water": (REVISION, "Water station", "Check the selected depth and a held pressure reading."),
    "disturbance": ("comtrade-1999/v1", "Disturbance recording", "Align a contact edge and voltage gap."),
    "history": ("history-csv/v1", "Historian outage", "Follow disconnection and uncertain recovery."),
    "scl": ("scl-2007b4/v1", "Substation inventory", "Trace an IED and its logical nodes."),
    "tags": ("tag-inventory/v1", "SCADA tags", "Find a disabled tag without inferring signal health."),
    "stream": ("pi-snapshot/v1", "Historian stream", "Check a substituted reading."),
    "pubsub": ("ua-pubsub/v1", "Cooling station", "Review mapped OPC UA field quality."),
    "components": ("cyclonedx-16/v1", "Component dependencies", "Trace a supplier claim through a board."),
    "cim": ("cim16-pair/v1", "Network study", "Review modeled terminal links and quantities."),
}
FILES = tuple("examples/hardware-" + key + ".json" for key in LESSONS)


def directory():
    profiles = [dict(id=k, format=fmt, title=name, goal=goal, synthetic=True,
                     conformance=False, hardware_tested=False, transport=False, writes=False)
                for k, (fmt, name, goal) in LESSONS.items()]
    return dict(site.directory(), imports=list(onboard.FORMATS), lessons=profiles,
                series=dict(revision=series.REVISION, formats=list(series.FORMATS),
                            max_windows=series.MAX_WINDOWS, clock_field="clock_error_ms"))


def load(key):
    if key == "station":
        return examples.station()
    choice(key, LESSONS, "unknown-example")
    expected = LESSONS[key][0]
    path = ROOT / ("examples/hardware-" + key + ".json")
    require(path.is_file() and path.resolve() == path and path.is_relative_to(ROOT), "example-path")
    data = decode(path.read_bytes(), MAX_INPUT)
    if expected == REVISION:
        require(data["revision"] == expected and data["lane"] == "observed-export", "example-site")
        return site.Site(data).doc
    require(data["format"] == expected, "example-format")
    return onboard.convert(data)
