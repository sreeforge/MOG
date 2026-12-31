"""Closed numeric study inputs. No URLs, identifiers, commands, time zones or paths."""
from dataclasses import dataclass
from typing import Optional

from .catalog import HEX, decode, require

MAX_TASK = 4096
MAX_STUDY = 32768


@dataclass(frozen=True)
class Field:
    low: int
    high: int
    standard: object
    alternate: object
    length: Optional[int] = None
    step: int = 1

    def check(self, value):
        if self.length is None:
            values = [value]
        else:
            require(type(value) is list and len(value) == self.length, "wrong-sample-count")
            values = value
        require(all(type(x) is int and self.low <= x <= self.high and
                    (x - self.low) % self.step == 0 for x in values), "invalid-study-value")


# Integers put scale, rounding and units in the contract. All vectors have fixed lengths.
FIELDS = {
    "readings_kwh": Field(1, 900, [420, 450, 480, 450], [600, 500, 660, 540], 4),
    "history_kwh": Field(1, 900, [405, 435, 465, 495], [430, 510, 540, 660], 4),
    "reactive_kvar": Field(1, 1800, 650, 825),
    "line_milliohm": Field(100, 800, 400, 530),
    "reactance_milliohm": Field(100, 800, 300, 375),
    "nominal_kv": Field(8, 20, 10, 11),
    "limit_a": Field(1, 600, 120, 107),
    "active_limit_kw": Field(1000, 10000, 2500, 2100),
    "reactive_limit_kvar": Field(1, 10000, 900, 740),
    "prices_eur_per_mwh": Field(1, 500, [100, 10, 20, 120, 90, 40], [35, 190, 95, 55, 130, 25], 6),
    "reserve_mwh": Field(4, 6, 4, 5),
    "charge_ma": Field(250, 8000, 7500, 6250, step=125),
    "reference_scores": Field(1, 1000, [90, 100, 110], [90, 105, 120], 3),
    "shifted_scores": Field(1, 1000, [75, 80, 85], [89, 92, 98], 3),
    "weibull_scale_years": Field(5, 100, 20, 35),
    "weibull_shape": Field(1, 4, 2, 3),
    "cell_mv": Field(2500, 4250, [3700, 3800, 3900], [3950, 3900, 3780], 3),
    "cell_ma": Field(-2500, 2500, [1000, 1000, 1000], [-400, -400, -400], 3),
    "sample_seconds": Field(1, 300, 60, 30),
    "metadata_age_days": Field(0, 30, 1, 7),
    "peaks_a": Field(1, 600, [96, 112, 120, 145], [60, 88, 117, 184], 4),
    "frequency_hz": Field(50, 60, 50, 60, step=10),
    "dip_mv": Field(0, 500000, 100000, 145000),
    "four_bus_load_pct": Field(80, 110, 100, 90, step=10),
    "path_vertices": Field(3, 20, 4, 7),
    "separation_after": Field(1, 19, 2, 4),
    "simulation_steps": Field(1, 8, 1, 4),
    "emulator_intervals": Field(1, 8, 8, 6),
    "incentive_count": Field(1, 20, 1, 3),
    "hourly_kwh": Field(1, 900, [420, 450, 480, 450], [360, 400, 385, 425], 4),
    "hourly_baseline_kwh": Field(1, 900, [430, 440, 475, 455], [350, 410, 380, 440], 4),
    "reply_limit": Field(1, 10, 2, 5),
    "reminder_interval_s": Field(60, 1800, 900, 300),
    "latency_us": Field(1, 180, [8, 10, 9, 7], [12, 11, 12, 10], 4),
    "first_isp": Field(1, 96, 5, 19),
    "isp_count": Field(1, 96, 2, 6),
    "billing_start_day": Field(1, 31, 1, 20),
    "span_m": Field(40, 300, 100, 160),
    "sag_m": Field(1, 10, 5, 3),
    # Internal ports. Only the study compiler derives these from public assumptions.
    "energy_kwh": Field(4, 3600, None, None),
    "forecast_wh": Field(1000, 900000, None, None, 4),
    "power_kw": Field(-8000, 8000, None, None, 6, 1000),
    "meter_w": Field(60, 1920, None, None, step=30),
}
FLOW = ("energy_kwh", "reactive_kvar", "line_milliohm", "reactance_milliohm", "nominal_kv")
STORAGE = ("prices_eur_per_mwh", "reserve_mwh")
# Each image sees only its own arguments. The two isolated service labs use fixed checks only.
PORTS = {
    "ainetus": ("reference_scores", "shifted_scores"),
    "arras": FLOW,
    "assetlife": ("weibull_scale_years", "weibull_shape"),
    "battery-data-alliance": ("cell_mv", "cell_ma", "sample_seconds"),
    "cds-customer-data": ("readings_kwh",),
    "cds-power-systems-data": ("energy_kwh",),
    "cds-registration": ("metadata_age_days",),
    "citrineos": ("meter_w",),
    "citylearn": ("power_kw",),
    "compas": ("nominal_kv",),
    "covxtreme": ("peaks_a", "limit_a"),
    "cupid": ("energy_kwh", "reactive_kvar"),
    "dynawo": ("nominal_kv", "frequency_hz", "dip_mv"),
    "energnn": ("line_milliohm",),
    "everest": ("meter_w",),
    "fidopower": ("four_bus_load_pct",),
    "flexmeasures": STORAGE,
    "geisa": ("charge_ma",),
    "grid-vantage": ("path_vertices", "separation_after"),
    "grid2op": ("simulation_steps",),
    "hyphae": ("emulator_intervals",),
    "node-collective": ("incentive_count",),
    "opendsm": ("hourly_kwh", "hourly_baseline_kwh"),
    "opengridfm": FLOW,
    "openleadr": ("reply_limit",),
    "openstef": ("history_kwh",),
    "opensynth": ("readings_kwh",),
    "operatorfabric": ("reminder_interval_s",),
    "ores": ("frequency_hz",),
    "p-swamp": ("nominal_kv", "frequency_hz"),
    "power-grid-model": FLOW,
    "powsybl": FLOW,
    "rtc-tools": STORAGE,
    "rtdip": ("readings_kwh",),
    "seapath": ("latency_us",),
    "sef": ("energy_kwh",),
    "shapeshifter": ("first_isp", "isp_count"),
    "smart-hems-benchmark": ("readings_kwh", "forecast_wh"),
    "sogno": FLOW,
    "trolie": ("limit_a", "active_limit_kw", "reactive_limit_kvar"),
    "urpx": ("billing_start_day",),
    "varen": ("span_m", "sag_m"),
}


def validate(values, keys, projects):
    require(type(values) is dict and values.keys() == set(keys), "wrong-study-fields")
    for key, value in values.items():
        FIELDS[key].check(value)
    if "prices_eur_per_mwh" in values:
        require(len(set(values["prices_eur_per_mwh"])) == 6, "distinct-prices-required")
    if "power_kw" in values:
        total = 6000
        for p in values["power_kw"]:
            total += p
            require(4000 <= total <= 16000, "storage-bounds")
        require(total == 6000, "storage-endpoint")
    if "first_isp" in values:
        require(values["first_isp"] + values["isp_count"] <= 97, "isp-day-boundary")
    if "path_vertices" in values:
        require(values["separation_after"] < values["path_vertices"], "unknown-path-link")
    if "peaks_a" in values:
        require(values["peaks_a"] == sorted(set(values["peaks_a"])), "ordered-peaks-required")
    if {"smart-hems-benchmark", "opensynth"} & set(projects):
        require(len(set(values["readings_kwh"])) > 1, "variable-readings-required")


def validate_task(key, task):
    require(key in PORTS and type(task) is dict and set(task) == {
        "revision", "mode", "project", "study_sha256", "parameters"}, "invalid-task")
    require(task["revision"] == "mog.lfe-task/v1" and task["mode"] == "synthetic"
            and task["project"] == key and type(task["study_sha256"]) is str
            and HEX.fullmatch(task["study_sha256"]), "task-mismatch")
    validate(task["parameters"], PORTS[key], [key])
    return task


def read_task(key, raw):
    return validate_task(key, decode(raw, MAX_TASK))
