"""One finite observed study from consecutive, explicitly ordered SCADA export windows."""
from lfe.catalog import encode, require
from .values import (MAX_INPUT, MAX_SAMPLES, choice, digest, fields, hash_value, instant,
                     integer, interchange, items)

REVISION = "mog.hardware-series/v1"
MAX_WINDOWS = 8
FORMATS = {"history-csv/v1": "historian/v1", "pi-snapshot/v1": "snapshot/v1", "ua-pubsub/v1": "ua/v1"}


def _contract(envelope, doc):
    # In a PubSub file the first sequence is the local origin, not a permanent writer attribute.
    # Compare the full writer contract, including field order. For other formats the exporter
    # can change row order without changing the signal identities.
    if envelope["format"] == "ua-pubsub/v1":
        return {k: v for k, v in envelope["data"].items() if k != "frames"}
    return {k: {v["id"]: v for v in doc[k]} for k in ("assets", "points")}


def _binding(doc, index):
    projection = {k: v for k, v in doc.items() if k != "series"}
    return digest([interchange(projection), index["format"], index["windows"]])


def join(bundle, read):
    """Use the original readers. Replay the complete event stream once, without resetting alarms."""
    fields(bundle, "revision windows", "series-fields")
    require(bundle["revision"] == REVISION and len(encode(bundle)) <= MAX_INPUT, "series-size")
    exports = items(bundle["windows"], MAX_WINDOWS, "series-count", 2)
    windows, samples = [], []
    for n, envelope in enumerate(exports):
        require(type(envelope) is dict, "series-window")
        fmt = choice(envelope.get("format"), FORMATS, "series-format")
        doc = read(envelope)
        scope = [fmt, doc["owner"], doc["id"], doc["name"], doc["reference"]]
        if n == 0:
            identity, error = scope, envelope.get("clock_error_ms")
            contract = _contract(envelope, doc)
            initial = doc
        else:
            require(scope == identity, "series-scope")
            require(envelope.get("clock_error_ms") == error, "series-clock")
            require(_contract(envelope, doc) == contract, "series-map")
        samples.extend(doc["samples"])
        require(len(samples) <= MAX_SAMPLES, "sample-count")
        windows.append(dict(through=doc["now"], events=len(doc["samples"]),
                            source_sha256=doc["source_sha256"]))
    if fmt == "ua-pubsub/v1":
        # Re-read the original frames jointly to retain the writer's sequence origin and
        # detect reused message IDs or conflicting payloads across file boundaries.
        frames = [f for w in exports for f in w["data"]["frames"]]
        initial = read(dict(exports[-1], data=dict(contract, frames=frames)))
    else:
        initial.update(samples=samples, now=windows[-1]["through"])
    initial["source_sha256"] = digest(bundle)
    index = dict(revision=REVISION, format=fmt, windows=windows)
    initial["series"] = dict(index, binding=_binding(initial, index))
    return initial


def validate(site):
    """Keep window boundaries auditable after conversion. A digest cannot authenticate a file."""
    doc = site.doc
    if "series" not in doc:
        return
    index = fields(doc["series"], "revision format windows binding", "series-index")
    require(index["revision"] == REVISION and site.lane == "observed-export" and "source_sha256" in doc,
            "series-source")
    fmt = choice(index["format"], FORMATS, "series-format")
    require(site.points and all(p["codec"] == FORMATS[fmt] for p in site.points.values()), "series-map")
    require(all(p["clock"] == "export" and ("uncertainty_ms" not in p or p["uncertainty_ms"] > 0)
                for p in site.bindings.values()), "series-clock")
    cursor = previous = 0
    for window in items(index["windows"], MAX_WINDOWS, "series-count", 2):
        fields(window, "through events source_sha256", "series-window")
        hash_value(window["source_sha256"])
        end = instant(window["through"])
        stop = cursor + integer(window["events"], 1, MAX_SAMPLES, "series-events")
        require(end > previous and stop <= len(site.samples), "series-order")
        # New receipts only. An old source sample can still arrive late. The replay engine
        # will evaluate its quality, sequence, duplicate identity and freshness.
        for event in site.samples[cursor:stop]:
            require(type(event) is dict and previous < instant(event.get("received")) <= end,
                    "series-receipt")
        cursor, previous = stop, end
    require(cursor == len(site.samples) and previous == site.now, "series-coverage")
    require(hash_value(index["binding"]) == _binding(doc, index), "series-binding")
