"""Offline continuity screening for one protected facility panel.

One-minute AC averages, W and Wh. Grid or one standby generator upstream,
then UPS (if present), distribution and ranked loads. No paralleling, restart,
transfer transients, protection model, nameplate inference or device writes.
"""
from energy.physics import Battery, nearest
from lfe.catalog import require
from ..values import choice, code, digest, fields, integer, items, label

FAULTS = ("normal", "grid-loss", "start-failed", "battery-loss", "cooling-loss", "panel-loss")
MAX_W = 100_000_000


def _asset(site, key, kinds):
    require(code(key) in site.assets and site.assets[key]["kind"] in kinds, "power-asset")
    return key


def _wire(site, a, b):
    require((a, b, "feeds") in site.edges, "unwired-panel")


def validate(site, plan):
    fields(plan, "reference minutes grid grid_w transfer ups standby panel loads", "panel-fields")
    label(plan["reference"], 120)
    integer(plan["minutes"], 1, 120, "power-horizon")
    grid = _asset(site, plan["grid"], ("bus", "grid-supply"))
    integer(plan["grid_w"], 1, MAX_W, "grid-rating")
    transfer = _asset(site, plan["transfer"], ("transfer-switch",))
    panel = _asset(site, plan["panel"], ("pdu", "rack-pdu", "busway"))
    _wire(site, grid, transfer)
    ups, gen = plan["ups"], plan["standby"]
    if ups is not None:
        fields(ups, "asset discharge_w eta_out initial_wh reserve_wh capacity_wh", "ups-fields")
        key = _asset(site, ups["asset"], ("ups",))
        integer(ups["discharge_w"], 1, MAX_W, "ups-rating")
        integer(ups["eta_out"], 1, 1000, "ups-efficiency")
        cap = integer(ups["capacity_wh"], 1, MAX_W, "ups-capacity")
        initial = integer(ups["initial_wh"], 0, cap, "ups-energy")
        integer(ups["reserve_wh"], 0, initial, "ups-reserve")
        _wire(site, transfer, key)
        _wire(site, key, panel)
    else:
        _wire(site, transfer, panel)
    if gen is not None:
        fields(gen, "asset tank rated_w delay_min ramp_w_per_min fuel_wh start_wh eta_out", "standby-fields")
        key = _asset(site, gen["asset"], ("generator-set", "generator"))
        tank = _asset(site, gen["tank"], ("fuel-tank", "fuel-supply"))
        integer(gen["rated_w"], 1, MAX_W, "generator-rating")
        integer(gen["delay_min"], 0, 120, "generator-delay")
        integer(gen["ramp_w_per_min"], 1, MAX_W, "generator-ramp")
        integer(gen["fuel_wh"], 0, 1_000_000_000, "fuel-energy")
        integer(gen["start_wh"], 0, 1_000_000_000, "start-fuel")
        integer(gen["eta_out"], 1, 1000, "fuel-efficiency")
        _wire(site, tank, key)
        _wire(site, key, transfer)
    names = set()
    for load in items(plan["loads"], 12, "panel-loads", 1):
        fields(load, "asset watts priority", "load-fields")
        key = _asset(site, load["asset"], ("server", "rack", "computing-load", "load", "chiller",
                                          "landing-light", "dock", "conveyor",
                                          "automated-storage", "cooling-loop", "network-switch"))
        require(key not in names, "duplicate-load")
        names.add(key)
        _wire(site, panel, key)
        integer(load["watts"], 1, MAX_W, "load-watts")
        integer(load["priority"], 1, 12, "load-priority")


def _available(site, key):
    return all(site.assets[k]["stage"] == "in-service" and site.assets[k].get("enabled", True)
               for k in site.prerequisites(key))


def _battery(up, minutes):
    if not up:
        return None
    return Battery(dict(up, id=up["asset"], charge_w=0, min_wh=0, max_wh=up["capacity_wh"],
                        eta_in=1000, availability=[1000]*minutes, wear_per_mwh=0, enrolled=False), 1)


def cases(plan, site):
    cooling = any(site.assets[v["asset"]]["kind"] in ("cooling-loop", "chiller") for v in plan["loads"])
    return [k for k in FAULTS if not (k == "start-failed" and not plan["standby"] or
                                      k == "battery-loss" and not plan["ups"] or
                                      k == "cooling-loss" and not cooling)]


def run(site, plan, fault):
    validate(site, plan)
    choice(fault, cases(plan, site), "power-case")
    n, gen, ups = plan["minutes"], plan["standby"], plan["ups"]
    loads = sorted(plan["loads"], key=lambda a: (a["priority"], a["asset"]))
    request = sum(a["watts"] for a in loads)
    available = {k for k in site.assets if _available(site, k)}
    panel = plan["panel"] in available and fault != "panel-loss"
    grid = fault in ("normal", "panel-loss", "cooling-loss") and plan["grid"] in available
    source = plan["transfer"] in available
    # UPS loss assumes zero backup and a working pass-through for ordinary grid/generator power.
    battery = _battery(ups, n)
    battery_ok = bool(ups and ups["asset"] in available and fault != "battery-loss")
    gen_ok = bool(gen and gen["asset"] in available and gen["tank"] in available and
                  fault != "start-failed" and source and panel and not grid)
    # Fuel bucket in equivalent output W-minutes scaled by 1000. Exact until reporting.
    scale = 60 * gen["eta_out"] if gen else 1
    original = gen["fuel_wh"] * scale if gen else 0
    fuel, last, started = original, 0, False
    rows = []
    interrupted = {}
    for minute in range(n):
        eligible = [a for a in loads if a["asset"] in available and panel and not
                    (fault == "cooling-loss" and site.assets[a["asset"]]["kind"] in ("cooling-loop", "chiller"))]
        demand = sum(a["watts"] for a in eligible)
        grid_w = min(demand, plan["grid_w"]) if grid and source else 0
        generator_w = storage_w = 0
        state = "absent" if not gen else "standby" if grid else "unavailable"
        if gen_ok and demand:
            if not started and fuel >= gen["start_wh"] * scale:
                fuel -= gen["start_wh"] * scale
                started = True
            if not started or fuel < 1000:
                state = "fuel-limit"
            elif minute < gen["delay_min"]:
                state = "starting"
            else:
                generator_w = min(gen["rated_w"], last + gen["ramp_w_per_min"], demand, fuel // 1000)
                fuel -= generator_w * 1000
                state = "generating"
        last = generator_w
        remainder = demand - grid_w - generator_w
        stored = None
        if battery:
            storage_w = min(battery.limits(minute, False)[1], remainder) if battery_ok else 0
            stored = battery.move(minute, False, 0, storage_w)
        supplied = grid_w + storage_w + generator_w
        spare, short = supplied, {}
        for a in loads:
            allocated = min(a["watts"], spare) if a in eligible else 0
            spare -= allocated
            if allocated < a["watts"]:
                short[a["asset"]] = a["watts"] - allocated
        require(spare == 0 and supplied + sum(short.values()) == request, "panel-balance")
        impacted = {item for k in short for item in (k, *site.dependents[k])}
        for k in impacted:
            interrupted.setdefault(k, minute)
        rows.append(dict(minute=minute, grid_w=grid_w, generator_w=generator_w, generator=state,
                         ups_w=storage_w, ups_wh=stored["soc_wh"] if stored else None,
                         ups_ticks=stored["after_ticks"] if stored else None,
                         fuel_ticks=str(fuel) if gen else None, unserved_w=sum(short.values()),
                         deficits_w=short, impacted=sorted(impacted)))
    total = sum(r["unserved_w"] for r in rows)
    return dict(case=fault, minutes=n, demand_w=request, rows=rows, first_interruption=interrupted,
                unserved_w_min=total, unserved_wh=nearest(total, 60), fuel_ticks_per_wh=scale if gen else None,
                fuel_used_wh=nearest(original-fuel, scale) if gen else None,
                ups_ticks_per_wh=battery.scale if battery else None, in_service=sorted(available),
                power_model_sha256=digest(plan), manual_recovery=bool(interrupted), operational_authority=False)
