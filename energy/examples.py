"""Editable invented profiles. Only round-number sizing references, no device models."""
from lfe.catalog import require
from review.core import source
from . import model

EXAMPLES = ("home", "fleet", "compute")
NAMES = ("Solar home", "Community fleet", "Superpower-inspired compute site")
RECORDED = 1796083200  # 2026-12-01 UTC
EXPIRES = 1830297600   # 2028-01-01 UTC


def claims(gas=False):
    return [source(k, "illustration-v1", "simulation", RECORDED, EXPIRES)
            for k in (model.ROLES if gas else model.ROLES[:-1])]


def load(key, name, profile, priority, cooling=0):
    return dict(id=key, name=name, kind="load", rated_w=max(profile), profile_w=profile,
                seed_w=None, priority=priority, cooling_permille=cooling,
                availability=[1000] * len(profile))


def solar(key, name, rating):
    return dict(id=key, name=name, kind="solar", rated_w=rating, seed_w=0,
                profile_w=[rating * v // 100 for v in (10, 45, 85, 100, 95, 55, 15, 0)],
                availability=[1000] * 8, enrolled=True)


def battery(key="battery", name="Home battery", *, industrial=False, units=1):
    wh = (3_916_000 if industrial else 13_500) * units
    power = (979_000 if industrial else 5000) * units
    return dict(id=key, name=name, kind=model.STORES[int(industrial)],
                capacity_wh=wh, charge_w=power, discharge_w=power, min_wh=wh // 20,
                max_wh=wh, initial_wh=wh // 2, reserve_wh=wh // 4, terminal_wh=wh // 4,
                eta_in=950, eta_out=950, wear_per_mwh=12, enrolled=True,
                availability=[1000] * 8)


def turbine():
    return dict(id="turbine", name="Gas turbine", kind=model.GAS, rated_w=42_000_000,
                availability=[1000] * 8, maintenance=[False] * 8,
                start_steps=1, start_fuel_wh=2_000_000, start_milli=100_000,
                ramp_w_per_min=1_000_000, heat_wh_per_kwh=3000, fuel_per_mwh=32,
                emissions_g_per_kwh_fuel=200, variable_per_mwh=8)


def site(key, name, buy, sell):
    return dict(id=key, name=name, import_w=buy, export_w=sell,
                request_import_w=buy, request_export_w=sell, derate_permille=850,
                stage="unknown", queue_months=None, connection_cost=None, upgrade_cost=None)


def example(key="home", interval=60):
    require(key in EXAMPLES, "unknown-example")
    time = dict(area="US", zone="UTC", day="2027-01-15",
                interval_minutes=interval, first=1)
    model.timeline(time, 8)
    time["first"] = 1 + 8 * 60 // interval
    objective = "self-consumption" if key == "home" else "cost"
    policy = dict(objective=objective, mode="grid", currency="XTS", grid_charge=key != "home",
                  allow_export=True, release_reserve=True, peak_milli_per_kw=50,
                  shed_per_mwh=10000, shortfall_per_mwh=500, solar_stress_permille=600,
                  price_shift_per_mwh=60, fuel_stress_permille=1500)
    times = model.timeline(time, 8)
    periods = [dict(utc_start=times[i]["utc_start"], import_per_mwh=price,
                    export_per_mwh=35 if i < 6 else 145, quiet=False, outage=False, target_w=0)
               for i, price in enumerate((70, 40, -20, 45, 90, 190, 320, 230))]
    assumptions = ["Invented AC bus, interval averages and test currency. No tariff entitlement.",
                   "No prior load is supplied. PV starts with assumed zero prior generation.",
                   "Storage Wh are modeled internal energy. Efficiencies and wear are assumptions."]
    if key == "home":
        assets = [load("essentials", "Essentials", [2000, 2200, 2100, 1950, 1800, 2100, 2400, 2300], 1),
                  load("flexible", "Flexible", [500, 600, 500, 800, 700, 900, 1200, 1100], 2),
                  solar("rooftop", "Rooftop", 6000), battery()]
        sites = [site("home", "Home service", 7000, 3500)]
    elif key == "fleet":
        assets = [load("service", "Shared service", [230000, 210000, 170000, 210000, 250000,
                                                      360000, 330000, 300000], 1),
                  solar("west", "West array", 550_000), solar("east", "East array", 290_000),
                  battery("district", "District battery", industrial=True), battery()]
        assets[2]["enrolled"] = False
        assets[3]["availability"][6] = 650
        periods[6]["target_w"] = 360000
        periods[7]["target_w"] = 160000
        sites = [site("station", "Shared connection", 700000, 450000),
                 site("limited", "Lower injection limit", 450000, 180000)]
        assumptions.append("Single metered VPP. East array supplies local demand but opts out.")
    else:
        assets = [load("compute", "Compute", [v * 10**6 for v in (21, 24, 28, 30, 32, 30, 28, 25)],
                       1, cooling=250), load("aux", "Deferrable services", [2_000_000] * 8, 3),
                  solar("south", "South array", 8_000_000),
                  battery("blocks", "Four storage blocks", industrial=True, units=4), turbine()]
        periods[0]["quiet"] = True
        periods[4]["outage"] = periods[5]["outage"] = True
        assets[-1]["maintenance"][-1] = True
        sites = [dict(site("north", "North site", 24_000_000, 4_000_000), stage="concept",
                      queue_months=30, connection_cost=5_000_000, upgrade_cost=2_000_000),
                 dict(site("south", "South site", 38_000_000, 2_000_000), stage="queued",
                      queue_months=42, connection_cost=6_000_000)]
        for item in sites:
            item.update(request_import_w=32_000_000, request_export_w=4_000_000)
        assumptions.extend(["Only 42 MW is a vendor sizing claim. This is a generic turbine.",
                            "Fuel, emissions, ramp, start, availability and costs are invented.",
                            "Cooling adds 25% to compute. Both shed as a single priority bundle."])
    value = dict(revision=model.REVISION, mode="synthetic", name=NAMES[EXAMPLES.index(key)],
                 time=time, periods=periods, policy=policy, sites=sites, assets=assets,
                 sources=claims(key == "compute"), assumptions=assumptions)
    if key == "compute":
        from . import feeder
        value["feeder"] = dict(template=feeder.TEMPLATE, pairs=12, meter_var=[7_800_000] * 8)
        assumptions.append("Independent 10 kV pairs share the meter equally. Q is an assumed 7.8 Mvar.")
    return value
