"""Route verified outputs between independent images without sharing packages or filesystems."""
from copy import deepcopy

from .catalog import encode, identity, require, sha
from .compose import compare
from .parameters import PORTS
from .reference import verify_result
from .study import check_study, ordered, task


def integer(value):
    # All publisher units map exactly to integers at the receiving scale.
    converted = round(value)
    require(abs(converted - value) < 1e-7, "lossy-conversion")
    return converted


def publish(key, result):
    """Explicit mappings for this synthetic hour, total three-phase power and SI quantities."""
    if key in ("cds-customer-data", "rtdip"):
        yield "readings_kwh", list(map(integer, result["readings_kwh"]))
        yield "energy_kwh", integer(result["energy_kwh"])
    elif key == "cds-power-systems-data":
        require(result["duration_s"] == 3600, "wrong-interval")
        yield "energy_kwh", integer(result["mean_w"] / 1000)
    elif key == "openstef":
        yield "forecast_wh", [integer(x * 1000) for x in result["forecast_kwh"]]
    elif key == "compas":
        yield "nominal_kv", integer(result["nominal_v"] / 1000)
    elif key in ("cupid", "sogno"):
        yield "energy_kwh", integer(result["load_w"] / 1000)
        yield "reactive_kvar", integer(result["load_var"] / 1000)
        if key == "sogno":
            yield "nominal_kv", integer(result["nominal_v"] / 1000)
            yield "line_milliohm", integer(result["line_r_ohm"] * 1000)
            yield "reactance_milliohm", integer(result["line_x_ohm"] * 1000)
    elif key in ("rtc-tools", "flexmeasures"):
        yield "power_kw", list(result["power_kw"])
    elif key == "geisa":
        yield "meter_w", integer(result["power_w"])
    elif key == "everest":
        entry, = result["request"]["meterValue"]
        reading, = entry["sampledValue"]
        require(reading["unitOfMeasure"] == {"unit": "W"}, "meter-unit")
        yield "meter_w", integer(reading["value"])


def verify(request, record):
    key = request["project"]
    require(type(record) is dict and type(record.get("result")) is dict,
            "invalid-observation")
    envelope = dict(identity(key, record.get("architecture")), revision="mog.lfe-observation/v1", mode="synthetic",
                    operational_authority=False, task_sha256=sha(encode(request)),
                    study_sha256=request["study_sha256"], result=record["result"])
    require(encode(record) == encode(dict(envelope, record_sha256=sha(encode(envelope)))),
            "observation-mismatch")
    verify_result(request, record["result"])


class Pipeline:
    """Only checked results can advance the cursor. Stored receipts also replay in this order."""

    def __init__(self, doc):
        self.doc = deepcopy(check_study(doc))
        self.sequence = ordered(self.doc["projects"])
        self.records = {}
        self.ports = {}
        self.routes = {}

    def next_task(self):
        if len(self.records) == len(self.sequence):
            return None
        return task(self.doc, self.sequence[len(self.records)], ports=self.ports)

    def accept(self, record):
        request = self.next_task()
        require(request is not None, "unexpected-observation")
        verify(request, record)
        key = request["project"]
        links = {k: self.ports[k]["source"] for k in PORTS[key] if k in self.ports}
        updates = {}
        for port, value in publish(key, record["result"]):
            if port in self.ports:
                require(encode(self.ports[port]["value"]) == encode(value), "conflicting-publishers")
            updates[port] = {"source": key, "value": value}
        if links:
            self.routes[key] = links
        self.ports.update(updates)
        self.records[key] = deepcopy(record)

    def report(self):
        require(self.next_task() is None, "missing-observation")
        summary = compare({k: row["result"] for k, row in self.records.items()})
        proof = dict(revision="mog.lfe-comparison/v1", mode="synthetic", operational_authority=False,
                     verification="study-match", study_sha256=sha(encode(self.doc)), routes=self.routes,
                     records={k: r["record_sha256"] for k, r in self.records.items()}, **summary)
        return dict(proof, comparison_sha256=sha(encode(proof)))


def collect(names, doc, records):
    run = Pipeline(check_study(doc, names))
    by_name = {}
    for record in records:
        require(type(record) is dict and record.get("project") in run.sequence, "unexpected-observation")
        key = record["project"]
        require(key not in by_name, "duplicate-observation")
        by_name[key] = record
    require(len(by_name) == len(run.sequence), "missing-observation")
    for name in run.sequence:
        run.accept(by_name[name])
    return run.report()
