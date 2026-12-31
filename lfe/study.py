"""Compile a selection and numeric assumptions into one small task per component."""
from copy import deepcopy
from dataclasses import asdict
from statistics import median

from .catalog import decode, encode, require, select, sha
from .parameters import FIELDS, MAX_STUDY, MAX_TASK, PORTS, STORAGE, validate, validate_task

# Publications only exist after the producer has returned a verified result.
# The order also fixes which equivalent producer a downstream step will use.
STAGES = (
    ("cds-customer-data", "openstef", "geisa", "flexmeasures", "rtc-tools", "compas"),
    ("rtdip", "everest", "citylearn"),
    ("cds-power-systems-data", "opensynth", "smart-hems-benchmark", "citrineos"),
    ("sef", "cupid"),
    ("sogno",),
    ("arras", "power-grid-model", "powsybl"),
)
DERIVED = {
    "energy_kwh": ("readings_kwh",),
    "forecast_wh": ("history_kwh",),
    "power_kw": STORAGE,
    "meter_w": ("charge_ma",),
}


def ordered(names):
    sequence = [p for stage in STAGES for p in stage if p in names]
    return sequence + sorted(set(names) - set(sequence))


def fields(names):
    return sorted({key for name in names for port in PORTS[name]
                   for key in DERIVED.get(port, (port,))})


def describe(names):
    return {key: asdict(FIELDS[key]) for key in fields(select(names))}


def template(names, *, alternate=False):
    names = select(names)
    require(type(alternate) is bool, "invalid-variant")
    params = {k: deepcopy(FIELDS[k].alternate if alternate else FIELDS[k].standard)
              for k in fields(names)}
    return dict(revision="mog.lfe-study/v1", mode="synthetic", projects=names, parameters=params)


def check_study(doc, names=None):
    require(type(doc) is dict and set(doc) == {"revision", "mode", "projects", "parameters"}
            and doc["revision"] == "mog.lfe-study/v1" and doc["mode"] == "synthetic"
            and type(doc["projects"]) is list, "invalid-study")
    selected = select(doc["projects"])
    require(doc["projects"] == selected and (names is None or selected == select(names)),
            "study-selection")
    validate(doc["parameters"], fields(selected), selected)
    return doc


def read_study(path, names=None):
    with path.open("rb") as stream:
        return check_study(decode(stream.read(MAX_STUDY + 1), MAX_STUDY), names)


def storage(prices_eur_per_mwh, reserve_mwh):
    """Independent one-hour, lossless storage optimum on an integer MWh grid."""
    states = {6: (0, [6])}
    for price in prices_eur_per_mwh:
        following = {}
        for start, (cost, path) in states.items():
            for end in range(max(reserve_mwh, start - 8), min(16, start + 8) + 1):
                candidate = cost + (end - start) * price, path + [end]
                if end not in following or candidate < following[end]:
                    following[end] = candidate
        states = following
    total, path = states[6]
    energy = [1000 * s for s in path]
    return dict(energy_kwh=energy, power_kw=[b - a for a, b in zip(energy, energy[1:])],
                net_cost_eur=total, reserve_kwh=1000 * reserve_mwh)


def derived(port, values):
    if port == "energy_kwh":
        # Four consecutive 15-minute readings constitute exactly one hour.
        return sum(values["readings_kwh"])
    if port == "forecast_wh":
        return [int(1000 * median(values["history_kwh"]))] * 4
    if port == "power_kw":
        return storage(*(values[k] for k in STORAGE))["power_kw"]
    if port == "meter_w":
        return 240 * values["charge_ma"] // 1000
    return values[port]


def task(doc, key, *, ports=None):
    """Project only the necessary fields. A routed result must equal the standalone input."""
    check_study(doc)
    require(key in doc["projects"], "unselected-component")
    values = {k: derived(k, doc["parameters"]) for k in PORTS[key]}
    if ports is not None:
        for k in values.keys() & ports.keys():
            value = ports[k]["value"]
            require(encode(value) == encode(values[k]), "inconsistent-port-" + k)
            values[k] = value
    result = dict(revision="mog.lfe-task/v1", mode="synthetic", project=key,
                  study_sha256=sha(encode(doc)), parameters=deepcopy(values))
    require(len(encode(result)) <= MAX_TASK, "task-too-large")
    return validate_task(key, result)
