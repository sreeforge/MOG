"""Exchange only the synthetic JSON shapes used in these finite studies."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import json

from . import evidence, study
from .catalog import decode, encode, require

MAX_SAMPLE = 16384
START = "2025-01-01T00:00:00Z"
END = "2025-01-01T01:00:00Z"
ORIGIN = 1735689600
WRITERS = {
    "cds-usage": ("cds-customer-data",),
    "rtdip-usage": ("rtdip",),
    "geisa": ("geisa",),
    "ocpp-meter-values": ("everest", "citrineos"),
    "battery-trace": ("battery-data-alliance",),
    "trolie-limits": ("trolie",),
    "cds-demand": ("cds-power-systems-data",),
    "power-grid-model": ("power-grid-model",),
}
READERS = sorted(WRITERS.keys() - {"cds-demand", "power-grid-model"})


def sample(name, params):
    """Reconstruct one interchange example from the bounded numeric study fields."""
    if name == "cds-usage":
        fmt = dict(id="read", type="electric_usage", units="kWh", direction="net", quality="raw")
        return dict(cds_usagesegment_id="synthetic", cds_created=END, cds_modified=END, cds_synced=END,
                    related_aggregations=[], related_accounts=[], related_servicecontracts=[],
                    related_servicepoints=["site"], related_meterdevices=["meter"], related_billsections=[],
                    segment_start=START, segment_end=END, interval=900, formats=[fmt],
                    values=[[{"eu": float(x)}] for x in params["readings_kwh"]])
    if name == "rtdip-usage":
        return [dict(Uid="site", SeriesId="electricity", Timestamp=ORIGIN + (i + 1) * 900,
                     IntervalTimestamp=ORIGIN + i * 900, Value=float(x))
                for i, x in enumerate(params["readings_kwh"])]
    if name == "geisa":
        phase = {"message-version": 1, "phase": "PHASE_A", "voltage-micro-v": 240000000,
                 "current-micro-a": params["charge_ma"] * 1000,
                 "active-power-micro-w-sum": 240000 * params["charge_ma"]}
        return {"geisa-instantaneous-quantities": {
            "message-version": 1, "timestamp-us": ORIGIN * 1000000, "phase-a": phase}}
    if name == "ocpp-meter-values":
        item = dict(value=float(study.derived("meter_w", params)), measurand="Power.Active.Import",
                    unitOfMeasure=dict(unit="W"))
        return dict(evseId=1, meterValue=[dict(timestamp="2025-01-01T00:00:00.000Z", sampledValue=[item])])
    if name == "battery-trace":
        return [{"Test Time / s": float(i * params["sample_seconds"]), "Voltage / V": v / 1000,
                 "Current / A": a / 1000}
                for i, (v, a) in enumerate(zip(params["cell_mv"], params["cell_ma"], strict=True))]
    if name == "trolie-limits":
        return [{"amps": params["limit_a"]}, {"mw": params["active_limit_kw"] / 1000},
                {"mvar": params["reactive_limit_kvar"] / 1000}, {"voltage-pu-max": 1.05}, {"voltage-pu-min": .95}]
    if name == "cds-demand":
        return dict(id="site", unit="MWh", demand=[dict(startDatetime=START, endDatetime=END,
                                                         value=sum(params["readings_kwh"]) / 1000)])
    raise ValueError("unknown-sample")


def export(name, doc, records):
    """Only export values for a selected project after verifying the entire run."""
    projects = study.check_study(doc)["projects"]
    rows = list(records)
    evidence.compose(projects, rows, study=doc)
    selected = {r["project"]: r["result"] for r in rows if r["project"] in WRITERS.get(name, ())}
    require(selected, "sample-project-required")
    if name == "power-grid-model":
        from .checks.feeder import feeder

        return feeder(**study.task(doc, name)["parameters"])
    payload = sample(name, doc["parameters"])
    for result in selected.values():
        if name == "ocpp-meter-values":
            require(result["request"] == payload, "different-ocpp-sample")
        if name == "trolie-limits":
            require(result["limits"] == payload, "different-limit-sample")
        if name in ("cds-usage", "rtdip-usage"):
            require(result["readings_kwh"] == doc["parameters"]["readings_kwh"], "different-usage-sample")
    return payload


def integer(value, numerator=1, denominator=1):
    require(type(value) in (int, float), "sample-quantity")
    scaled = Fraction(str(value)) * numerator / denominator
    require(scaled.denominator == 1, "fractional-sample")
    return scaled.numerator


def inputs(name, data):
    if name == "cds-usage":
        return dict(readings_kwh=[integer(row[0]["eu"]) for row in data["values"]])
    if name == "rtdip-usage":
        return dict(readings_kwh=[integer(row["Value"]) for row in data])
    if name == "geisa":
        phase = data["geisa-instantaneous-quantities"]["phase-a"]
        return dict(charge_ma=integer(phase["current-micro-a"], 1, 1000))
    if name == "ocpp-meter-values":
        value = data["meterValue"][0]["sampledValue"][0]["value"]
        return dict(charge_ma=integer(value, 1000, 240))
    if name == "battery-trace":
        return dict(sample_seconds=integer(data[1]["Test Time / s"]),
                    cell_mv=[integer(r["Voltage / V"], 1000) for r in data],
                    cell_ma=[integer(r["Current / A"], 1000) for r in data])
    if name == "trolie-limits":
        return dict(limit_a=integer(data[0]["amps"]), active_limit_kw=integer(data[1]["mw"], 1000),
                    reactive_limit_kvar=integer(data[2]["mvar"], 1000))
    raise ValueError("sample-not-importable")


def numeric_shape(value):
    """JSON booleans are distinct from numbers even when compared with zero or one."""
    if type(value) is dict:
        return all(numeric_shape(v) for v in value.values())
    if type(value) is list:
        return all(map(numeric_shape, value))
    return type(value) in (int, float, str)


def read(name, doc, stream):
    """Copy only the numeric fields. Rebuild and match the complete sample without rounding."""
    require(name in READERS, "sample-not-importable")
    target = deepcopy(study.check_study(doc))
    raw = stream.read(MAX_SAMPLE + 1)
    data = decode(raw, MAX_SAMPLE)
    require(numeric_shape(data), "sample-type")
    try:
        changes = inputs(name, data)
    except (IndexError, KeyError, TypeError):
        raise ValueError("sample-shape") from None
    require(changes.keys() <= target["parameters"].keys(), "sample-target-mismatch")
    target["parameters"].update(changes)
    study.check_study(target)
    # The first decode bounded the document and rejected duplicate keys. Compare
    # exact decimal values so tiny differences cannot disappear during float parsing.
    expected = encode(sample(name, target["parameters"]))
    try:
        require(json.loads(raw.decode("utf-8"), parse_float=Decimal) == json.loads(expected, parse_float=Decimal),
                "sample-profile-mismatch")
    except InvalidOperation:
        raise ValueError("sample-quantity") from None
    return target
