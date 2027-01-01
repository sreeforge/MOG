"""Versioned user inputs. Validate dimensions and align every series to a pinned calendar."""
import re

from lfe.catalog import encode, require
from markets import clock
from review import core

REVISION = "mog.energy/v1"
MAX_INPUT = 60 * 1024
MAX_REPORT = 2 * 1024 * 1024
MAX_W = 100_000_000
MAX_WH = 500_000_000
MAX_INTERVALS = 48
STORES = ("home-storage", "industrial-storage")
GAS = "gas-turbine"
KINDS = ("load", "solar", *STORES, GAS)
OBJECTIVES = ("self-consumption", "cost", "peak", "arbitrage")
ROLES = ("inventory", "profiles", "prices", "connection", "fuel")
CURRENCIES = ("XTS", "USD", "EUR", "GBP", "INR")
IDENTIFIER = re.compile(r"[a-z][a-z0-9-]{0,30}")
GAS_PARAMETERS = {
    "ramp_w_per_min": (1, MAX_W), "start_steps": (0, MAX_INTERVALS),
    "start_fuel_wh": (0, MAX_WH), "start_milli": (0, 100_000_000),
    "heat_wh_per_kwh": (1000, 50000), "fuel_per_mwh": (0, 2000),
    "emissions_g_per_kwh_fuel": (0, 2000), "variable_per_mwh": (0, 2000),
}


def fields(item, names, label):
    require(type(item) is dict and item.keys() == set(names.split()), label + "-fields")


def integer(value, low, high, label, *, nullable=False):
    if nullable and value is None:
        return
    require(type(value) is int and low <= value <= high, label)


def series(seq, count, label):
    require(type(seq) is list and len(seq) == count, label)
    return seq


def identifier(item):
    key = item["id"]
    require(type(key) is str and IDENTIFIER.fullmatch(key) and key not in ("bus", "grid"),
            "invalid-id")
    label(item["name"])
    return key


def label(value):
    require(type(value) is str and re.fullmatch(r"[ -~]{1,80}", value) and value.strip(),
            "invalid-label")


def timeline(spec, count):
    fields(spec, "area zone day interval_minutes first", "time")
    integer(count, 1, MAX_INTERVALS, "period-count")
    result = clock.calendar(spec["area"], spec["zone"], spec["day"], spec["interval_minutes"])
    integer(spec["first"], 1, result["count"] - count + 1, "outside-day")
    offset = spec["first"] - 1
    return result["periods"][offset:offset + count]


def _resource(a, n, missing):
    require(type(a) is dict and a.get("kind") in KINDS, "asset-kind")
    kind = a["kind"]
    suffix = {
        "solar": "rated_w profile_w seed_w enrolled",
        "load": "rated_w profile_w seed_w priority cooling_permille",
        GAS: "maintenance rated_w " + " ".join(GAS_PARAMETERS),
    }.get(kind, "capacity_wh charge_w discharge_w min_wh reserve_wh initial_wh terminal_wh "
                "max_wh eta_in eta_out wear_per_mwh enrolled")
    fields(a, "id name kind availability " + suffix, "asset")
    key = identifier(a)
    for value in series(a["availability"], n, "availability-length"):
        integer(value, 0, 1000, "availability-permille")
    if "enrolled" in a:
        require(type(a["enrolled"]) is bool, "enrollment")
    if "rated_w" in a:
        integer(a["rated_w"], 1, MAX_W, "rated-w")
    if kind in ("load", "solar"):
        integer(a["seed_w"], 0, a["rated_w"], "seed-w", nullable=True)
        for i, value in enumerate(series(a["profile_w"], n, "profile-length")):
            integer(value, 0, a["rated_w"], "profile-w", nullable=True)
            if value is None:
                missing.append([key, "profile_w", i])
        if kind == "load":
            integer(a["priority"], 1, 3, "priority")
            integer(a["cooling_permille"], 0, 1000, "cooling-permille")
    elif kind == GAS:
        for flag in series(a["maintenance"], n, "maintenance-length"):
            require(type(flag) is bool, "maintenance-flag")
        for name, (low, high) in GAS_PARAMETERS.items():
            integer(a[name], low, high, name, nullable=True)
            if a[name] is None:
                missing.append([key, name, None])
    else:
        for name in ("charge_w", "discharge_w"):
            integer(a[name], 1, MAX_W, name)
        for name in ("eta_in", "eta_out"):
            integer(a[name], 1, 1000, name)
        integer(a["wear_per_mwh"], 0, 2000, "wear-price")
        integer(a["capacity_wh"], 1, MAX_WH, "capacity-wh")
        for name in ("min_wh", "reserve_wh", "initial_wh", "terminal_wh", "max_wh"):
            integer(a[name], 0, a["capacity_wh"], name)
        require(a["min_wh"] <= a["reserve_wh"] <= a["initial_wh"] <= a["max_wh"]
                and a["min_wh"] <= a["terminal_wh"] <= a["max_wh"]
                and a["min_wh"] < a["max_wh"], "storage-bounds")
    return key


def _connection(site):
    fields(site, "id name import_w export_w request_import_w request_export_w "
           "derate_permille queue_months stage connection_cost upgrade_cost", "site")
    key = identifier(site)
    for k in ("import_w", "export_w", "request_import_w", "request_export_w"):
        integer(site[k], 0, MAX_W, "site-power")
    integer(site["derate_permille"], 0, 1000, "derate-permille")
    require(site["stage"] in ("unknown", "concept", "queued", "screened"), "queue-stage")
    integer(site["queue_months"], 0, 600, "queue-months", nullable=True)
    for k in ("connection_cost", "upgrade_cost"):
        integer(site[k], 0, 10**11, "site-cost", nullable=True)
    return key


def _policy(p):
    fields(p, "objective mode currency grid_charge allow_export release_reserve "
           "peak_milli_per_kw shed_per_mwh shortfall_per_mwh solar_stress_permille "
           "price_shift_per_mwh fuel_stress_permille", "policy")
    require(p["mode"] in ("grid", "islanded"), "grid-mode")
    require(p["objective"] in OBJECTIVES and p["currency"] in CURRENCIES, "objective-or-currency")
    for key in ("grid_charge", "allow_export", "release_reserve"):
        require(type(p[key]) is bool, "policy-switch")
    for key in ("shed_per_mwh", "shortfall_per_mwh"):
        integer(p[key], 0, 100_000, "penalty")
    integer(p["peak_milli_per_kw"], 0, 100_000, "peak-charge")
    integer(p["solar_stress_permille"], 0, 1000, "solar-stress")
    integer(p["fuel_stress_permille"], 0, 3000, "fuel-stress")
    integer(p["price_shift_per_mwh"], -2000, 2000, "price-shift")


def validate(request):
    names = "revision mode name time periods assets sites policy sources assumptions"
    fields(request, names + (" feeder" if type(request) is dict and "feeder" in request else ""), "input")
    require(request["revision"] == REVISION and request["mode"] == "synthetic", "revision-or-mode")
    label(request["name"])
    _policy(request["policy"])
    require(type(request["periods"]) is list, "period-list")
    n = len(request["periods"])
    times = timeline(request["time"], n)
    if "feeder" in request:
        from . import feeder
        feeder.validate(request["feeder"], n)
    missing = []
    for i, (period, slot) in enumerate(zip(request["periods"], times)):
        fields(period, "utc_start import_per_mwh export_per_mwh target_w outage quiet", "period")
        require(period["utc_start"] == slot["utc_start"], "interval-misaligned")
        require(type(period["outage"]) is bool and type(period["quiet"]) is bool, "period-state")
        integer(period["target_w"], 0, MAX_W, "vpp-target")
        for k in ("import_per_mwh", "export_per_mwh"):
            integer(period[k], -2000, 2000, "interval-price", nullable=True)
            if period[k] is None:
                missing.append(["periods", k, i])
    assets = request["assets"]
    require(type(assets) is list and 1 <= len(assets) <= 10, "asset-count")
    ids = [_resource(a, n, missing) for a in assets]
    kinds = [a["kind"] for a in assets]
    require(len(set(ids)) == len(ids) and "load" in kinds and kinds.count(GAS) <= 1
            and sum(k in STORES for k in kinds) <= 3, "asset-mix")
    require(sum(a["rated_w"] * (1000 + a["cooling_permille"]) for a in assets
                if a["kind"] == "load") <= 200_000_000 * 1000, "load-total")
    sites = request["sites"]
    require(type(sites) is list and 1 <= len(sites) <= 3, "site-count")
    require(len({_connection(s) for s in sites}) == len(sites), "site-id")
    expected = ROLES if GAS in kinds else ROLES[:-1]
    for role, claim in zip(expected, series(request["sources"], len(expected), "source-count")):
        fields(claim, "role reference origin recorded expires state", "source")
        require(core.source(**claim)["role"] == role, "source-order")
    notes = request["assumptions"]
    require(type(notes) is list and 1 <= len(notes) <= 8, "assumptions")
    for note in notes:
        label(note)
    require(len(encode(request)) <= MAX_INPUT, "input-size")
    return times, missing
