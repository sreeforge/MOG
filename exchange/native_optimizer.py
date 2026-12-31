"""Check one synthetic storage benchmark in a disconnected disposable Linux lab.

Run FlexMeasures in process with a new private PostgreSQL cluster. No jobs,
web services, live prices, equipment interfaces or external databases.
"""
import argparse
from contextlib import redirect_stdout
from datetime import timedelta
from importlib.metadata import version
import json
import math
import sys

from capacity import study
from postgres import qualification as postgres
from postgres.qualification import Withheld, require
from . import native_flexmeasures as flex

VERSIONS = {"flexmeasures": flex.VERSION, "timely-beliefs": flex.TIMELY,
            "psycopg-binary": flex.DRIVER, "highspy": "1.15.1", "pyomo": "6.8.2"}
PRICES = (100, 10, 20, 120, 90, 40)  # invented EUR/MWh, identical for imports and exports
START, HOUR = flex.START, flex.HOUR
END = START + len(PRICES) * HOUR
BACKENDS = ("highspy", "appsi_highs")


def fixture(reserve=4000):
    """Reuse only the battery and initial time of the built-in synthetic study."""
    request = study.defaults("constrained")
    require(request["reserve_kwh"] == 4000 and reserve in (4000, 6000), "changed-reserve")
    case = study.snapshot(dict(request, reserve_kwh=reserve))
    battery = case["battery"]
    require(case["mode"] == "synthetic" and case["duration_minutes"] == 60
            and case["start_utc"] == START.isoformat().replace("+00:00", "Z")
            and battery == {"id": "store-1", "bus": "district", "opening_kwh": 6000,
                            "capacity_kwh": 16000, "reserve_kwh": reserve, "power_limit_kw": 8000},
            "changed-study")
    return battery


def whole(value):
    """The unique optimum and all boundary values are integral in this fixture."""
    require(not isinstance(value, (bool, str)) and math.isfinite(value)
            and abs(value - round(value)) <= 1e-6, "unexpected-number")
    return int(round(value))


def verify(power, stock, cost, reserve=4000):
    battery = fixture(reserve)
    require(len(power) == 6 and len(stock) == 7, "wrong-length")
    power = list(map(whole, power))
    stock = list(map(whole, stock))
    require(stock[0] == stock[-1] == battery["opening_kwh"], "wrong-boundaries")
    require(all(battery["reserve_kwh"] <= s <= battery["capacity_kwh"] for s in stock),
            "storage-bounds")
    require(all(abs(p) <= battery["power_limit_kw"] for p in power), "power-bounds")
    require(all(b - a == p for a, b, p in zip(stock, stock[1:], power)), "energy-balance")
    charge = sum(p * rate for p, rate in zip(power, PRICES))
    require(1000 * whole(cost) == charge, "wrong-cost")

    # Bound the continuous optimum without relying on solver status. In kWh the
    # cost times 1000 is -60*s0 + 90*s1 - 10*s2 - 100*s3 + 30*s4 + 50*s5.
    # Use s2 <= s1 + limit, s4 >= s3 - limit, s1,s5 >= reserve and s3 <= capacity.
    limit = battery["power_limit_kw"]
    bound = (-60 * battery["opening_kwh"] + 130 * battery["reserve_kwh"]
             - 70 * battery["capacity_kwh"] - 40 * limit)
    require(charge == bound, "suboptimal")
    return {"power_kw": power, "energy_kwh": stock, "net_cost_eur": charge // 1000,
            "lower_bound_eur": bound // 1000}


def compute(power, stock, *, reserve=4000, unreachable=False, relax=False):
    return schedule(power, stock, fixture(reserve), PRICES, unreachable=unreachable, relax=relax)


def schedule(power, stock, battery, tariffs, *, unreachable=False, relax=False):
    """Run the same fixed six-hour synthetic storage model for checked integer tariffs."""
    from flexmeasures.data.models.planning.storage import StorageScheduler

    require(len(tariffs) == 6 and all(type(v) is int and 1 <= v <= 500 for v in tariffs),
            "invalid-tariffs")
    prices = [{"start": (START + i * HOUR).isoformat(), "duration": "PT1H",
               "value": f"{price} EUR/MWh"} for i, price in enumerate(tariffs)]
    targets = [{"datetime": END.isoformat(), "value": f"{battery['opening_kwh']} kWh"}]
    if unreachable:
        targets.insert(0, {"datetime": (START + HOUR).isoformat(),
                           "value": f"{battery['capacity_kwh']} kWh"})
    model = {"power-capacity": f"{battery['power_limit_kw']} kW",
             "soc-at-start": f"{battery['opening_kwh']} kWh",
             "soc-min": f"{battery['reserve_kwh']} kWh",
             "soc-max": f"{battery['capacity_kwh']} kWh",
             "soc-targets": targets, "state-of-charge": {"sensor": stock.id},
             "storage-efficiency": 1, "roundtrip-efficiency": 1,
             "prefer-charging-sooner": False}
    context = {"consumption-price": prices, "production-price": [dict(p) for p in prices],
               "site-power-capacity": "10 MW", "relax-constraints": False,
               "relax-soc-constraints": relax}
    return StorageScheduler(asset_or_sensor=power, start=START, end=END, resolution=HOUR,
                            belief_time=START, flex_model=model, flex_context=context,
                            return_multiple=True).compute()


def values(row, sensor, unit, count):
    data = row["data"]
    require(row["sensor"] is sensor and sensor.unit == row["unit"] == unit
            and sensor.timezone == "UTC"
            and sensor.event_resolution == (HOUR if unit == "kW" else timedelta(0)), "wrong-sensor")
    require(list(data.index) == [START + i * HOUR for i in range(count)]
            and all(t.utcoffset() == timedelta(0) for t in data.index), "wrong-time")
    return data.tolist()


def measurements(results, power, stock):
    rows = {r["name"]: r for r in results}
    require(len(rows) == len(results) == 4 and rows["scheduling_result"]["data"].unresolved == [],
            "unresolved-or-duplicate")
    costs = rows["commitment_costs"]
    require(costs["unit"] == "EUR" and all(whole(v) == 0 for key, v in costs["data"].items()
                                           if key != "electricity net energy"), "unexpected-cost")
    return (values(rows["storage_schedule"], power, "kW", 6),
            values(rows["state_of_charge"], stock, "kWh", 7),
            costs["data"]["electricity net energy"])


def inspect_result(results, power, stock, reserve=4000):
    return verify(*measurements(results, power, stock), reserve)


def controls(power, stock):
    from flexmeasures.data.models.planning.exceptions import InfeasibleProblemException

    # 6 MWh plus one hour at 8 MW cannot reach 16 MWh.
    try:
        compute(power, stock, unreachable=True)
    except InfeasibleProblemException:
        pass
    else:
        raise Withheld("unreachable-target-accepted")
    rows = compute(power, stock, unreachable=True, relax=True)
    result, = [r["data"] for r in rows if r["name"] == "scheduling_result"]
    require(result.unresolved == [{"asset": power.generic_asset.id, "soc-targets": [
        {"datetime": (START + HOUR).isoformat(), "violation": "2000.0 kWh"}]}],
        "wrong-violation")
    try:
        inspect_result(rows, power, stock)
    except Withheld as exc:
        require(str(exc) == "unresolved-or-duplicate", "wrong-rejection")
    else:
        raise Withheld("relaxed-target-accepted")


def exercise(connect, restart):
    app, db = flex.application(flex.provision(connect))
    app.config["FLEXMEASURES_LP_SOLVER_OPTIONS"] = {"time_limit": 15}
    with app.app_context():
        from flexmeasures import Asset, AssetType, Sensor

        try:
            db.create_all()
            asset = Asset(name="Harbor synthetic", generic_asset_type=AssetType(name="Battery"))
            power = Sensor(name="store-1 power", generic_asset=asset, unit="kW",
                           timezone="UTC", event_resolution=HOUR)
            stock = Sensor(name="store-1 energy", generic_asset=asset, unit="kWh",
                           timezone="UTC", event_resolution=timedelta(0))
            db.session.add_all([power, stock])
            db.session.commit()
            ids = (power.id, stock.id)
            results = []
            for backend in BACKENDS:
                app.config["FLEXMEASURES_LP_SOLVER"] = backend
                power, stock = (db.session.get(Sensor, uid) for uid in ids)
                schedules = []
                for reserve in (4000, 6000):
                    native = compute(power, stock, reserve=reserve)
                    checked = inspect_result(native, power, stock, reserve)
                    schedules.append(dict(checked, reserve_kwh=reserve))
                results.append(schedules)
                if backend == BACKENDS[0]:
                    controls(power, stock)
                    db.session.remove()
                    db.engine.dispose()
                    restart()
            require(results[0] == results[1], "backend-disagreement")
            require(db.session.execute(db.text("SELECT count(*) FROM timed_belief")).scalar_one()
                    == 0, "unexpected-write")
        finally:
            db.session.remove()
            db.engine.dispose()
    return dict(schedules=results[0], backends=list(BACKENDS), utc_start=START.isoformat(),
                prices_eur_per_mwh=list(PRICES), interval_minutes=60,
                matched_after_restart=True, infeasible_refused=True,
                relaxed_shortfall_kwh=2000, recorded_beliefs=0)


def qualify():
    require(all(version(name) == pin for name, pin in VERSIONS.items()), "unsupported-stack")
    with redirect_stdout(sys.stderr):
        checks = postgres.disposable(exercise, flex.DRIVER)
    return {"status": "matched", "mode": "synthetic", "native_optimization_verified": True,
            "operational_authority": False, "packages": VERSIONS,
            "postgresql": postgres.VERSION, "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-disposable-lab", action="store_true", required=True)
    parser.parse_args()
    try:
        result = qualify()
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Withheld) else type(exc).__name__
        print(json.dumps({"status": "withheld", "native_optimization_verified": False,
                          "reason": reason}))
        return 2
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
