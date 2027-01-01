"""Bounded portfolio of feasible policies for a single meter. No physical controls."""
from lfe.catalog import require
from . import model
from .physics import Battery, nearest, prepare, turbine_plan

# One money tick is 1/60,000 of a micro currency unit. One fuel tick is 1/60,000 Wh.
TICKS = 60_000
MONEY = ("imports", "export_revenue", "wear", "fuel", "variable", "starts", "unserved",
         "vpp_shortfall", "peak")
ENERGY = ("requested", "served", "unserved", "solar", "curtailed", "charge", "discharge",
          "turbine", "import", "export", "vpp_target", "vpp_delivered", "vpp_shortfall")


def total(costs):
    return sum(costs.values()) - 2 * costs["export_revenue"]


def _tariff(row, gas, minutes, peak_increase, policy):
    """Keep signed imports and revenue separate. Include start fuel once on the first step."""
    w = row["power_w"]
    g = row["gas"]
    start = g and g["start"]
    thermal = w["turbine"] * minutes * gas["heat_wh_per_kwh"] if g else 0
    if start:
        thermal += gas["start_fuel_wh"] * TICKS
    wear = sum((s["charge_w"] + s["discharge_w"]) * s["wear_per_mwh"] for s in row["storage"])
    factor = minutes * 1000
    # peak_milli_per_kw * W equals micro currency for this horizon.
    costs = dict(imports=w["import"] * row["import_per_mwh"] * factor,
                 export_revenue=w["export"] * row["export_per_mwh"] * factor,
                 wear=wear * factor, fuel=thermal * g["fuel_per_mwh"] if g else 0,
                 variable=w["turbine"] * gas["variable_per_mwh"] * factor if g else 0,
                 starts=gas["start_milli"] * 1000 * TICKS if start else 0,
                 unserved=w["unserved"] * policy["shed_per_mwh"] * factor,
                 vpp_shortfall=w["vpp_shortfall"] * policy["shortfall_per_mwh"] * factor,
                 peak=peak_increase * policy["peak_milli_per_kw"] * TICKS)
    emissions = thermal * gas["emissions_g_per_kwh_fuel"] if g else 0
    return costs, thermal, emissions


def _policies(rows, batteries, allow_charge):
    """Generate demand caps and tariff thresholds from this horizon only."""
    zero = dict(name="reserve", demand_cap=None, buy=None, sell=None, sale=None)
    if not batteries:
        return [zero]
    net = sorted(max(0, x["available_load_w"] - x["solar_w"]) for x in rows)
    buys = sorted(x["import_per_mwh"] for x in rows)
    sales = sorted(x["export_per_mwh"] for x in rows)
    options = [zero, dict(zero, name="local", demand_cap=0)]
    for cap in sorted({net[len(net) // 2], net[-1] * 3 // 4, sum(net) // len(net)} - {0}):
        options.append(dict(zero, name="cap-" + str(cap), demand_cap=cap))
    for div in (2, 4):
        low, high = buys[(len(rows) - 1) // div], buys[-1 - (len(rows) - 1) // div]
        if low == high:
            low = min(low - 1, 0)
        sell = max(1, high)
        for sales_mode in (False, True):
            options.append(dict(name=("trade-" if sales_mode else "tariff-") + str(div),
                                demand_cap=None, buy=low if allow_charge else None, sell=sell,
                                sale=max(1, sales[-1 - (len(rows) - 1) // div]) if sales_mode else None))
    options.append(dict(zero, name="negative-import", buy=-1 if allow_charge else None))
    return options


def _flows(row, gas_w, stores, rule, policy):
    """Local PV and generator first. Site loads precede battery export. Never net opposing flows."""
    i = row["index"]
    release = row["island"] and policy["release_reserve"]
    maxima = [b.limits(i, release) for b in stores]
    demand = row["available_load_w"]
    local_solar = min(demand, row["solar_w"])
    net = demand - local_solar - gas_w
    require(net >= 0, "generation-overrun")
    extra = row["solar_w"] - local_solar
    eligible = min(extra, sum(a["available_w"] for a in row["solar"] if a["enrolled"]))
    sell = row["export_per_mwh"]
    buy = row["import_per_mwh"]
    sale = rule["sale"] is not None and sell >= rule["sale"]
    target = min(row["target_w"], row["export_cap_w"]) if sell + policy["shortfall_per_mwh"] > 0 else 0
    contracted = min(target, eligible)
    cap = row["import_cap_w"]
    if rule["demand_cap"] is not None:
        cap = min(cap, rule["demand_cap"])
    if (rule["sell"] is not None and buy >= rule["sell"]) or sale or target > contracted:
        cap = 0
    # Nonparticipants go first for local service. An opted-out battery never exports.
    left = max(0, net - cap)
    load_w, export_w, charge_w = [], [], []
    for _, limit in maxima:
        load_w.append(min(left, limit))
        left -= load_w[-1]
    net -= sum(load_w)
    grid_w = min(row["import_cap_w"], net)
    shed = net - grid_w
    # Protect solar export committed to a target. Otherwise use storage before residual sale.
    direct = min(row["export_cap_w"], extra) if sale else contracted
    can_charge = not sum(load_w) and not shed
    grid_room = row["import_cap_w"] - grid_w if (policy["grid_charge"] and not direct and
                rule["buy"] is not None and buy <= rule["buy"]) else 0
    available = extra - direct + grid_room if can_charge else 0
    for limit, _ in maxima:
        charge_w.append(min(limit, available))
        available -= charge_w[-1]
    solar_charge = min(extra - direct, sum(charge_w))
    grid_w += sum(charge_w) - solar_charge
    solar_sale = min(extra - solar_charge, row["export_cap_w"]) if sell >= 0 else contracted
    room = (row["export_cap_w"] - solar_sale) if not (grid_w or shed or sum(charge_w)) else 0
    if not sale:
        room = min(room, max(0, target - min(solar_sale, eligible)))
    for j, b in enumerate(stores):
        power = min(room, maxima[j][1] - load_w[j]) if b.asset["enrolled"] else 0
        export_w.append(power)
        room -= power
    storage = []
    for j, b in enumerate(stores):
        move = b.move(i, release, charge_w[j], load_w[j] + export_w[j])
        move.update(to_load_w=load_w[j], export_w=export_w[j])
        storage.append(move)
    return grid_w, storage, solar_sale, local_solar + solar_charge, demand - shed


def _allocate(row, storage, sale, local, served):
    loads, solar = [], []
    for a in row["loads"]:
        power = min(a["available_w"], served)
        served -= power
        loads.append(dict(a, served_w=power, unserved_w=a["requested_w"] - power))
    # Reserve export shares in reverse membership order, then allocate local consumption.
    remaining = row["target_w"]
    shares = {}
    for a in reversed(row["solar"]):
        power = min(a["available_w"], sale)
        shares[a["id"]] = power
        sale -= power
    for a in row["solar"]:
        exported = shares[a["id"]]
        used = min(a["available_w"] - exported, local)
        local -= used
        credited = min(remaining, exported) if a["enrolled"] else 0
        remaining -= credited
        solar.append(dict(a, local_w=used, export_w=exported, credited_w=credited,
                          curtailed_w=a["available_w"] - used - exported))
    for b in storage:
        b["credited_w"] = min(b["export_w"], remaining) if b["enrolled"] else 0
        remaining -= b["credited_w"]
    require(not (served or sale or local), "allocation")
    return loads, solar, remaining


def interval(row, gas_step, stores, rule, policy, *, fixed=None):
    gas_w = gas_step["output_w"] if gas_step else 0
    grid_w, storage, sale, local, served = (_flows(row, gas_w, stores, rule, policy)
                                             if fixed is None else fixed)
    loads, solar, shortfall = _allocate(row, storage, sale, local, served)
    w = dict(requested=row["requested_w"], served=served, unserved=row["requested_w"] - served,
             solar=local + sale, curtailed=row["solar_w"] - local - sale,
             charge=sum(b["charge_w"] for b in storage), discharge=sum(b["discharge_w"] for b in storage),
             turbine=gas_w, export=sale + sum(b["export_w"] for b in storage),
             vpp_target=row["target_w"], vpp_delivered=row["target_w"] - shortfall,
             vpp_shortfall=shortfall)
    w["import"] = grid_w
    require(w["solar"] + w["turbine"] + w["discharge"] + grid_w ==
            w["served"] + w["charge"] + w["export"], "bus-balance")
    require(0 <= grid_w <= row["import_cap_w"] and 0 <= w["export"] <= row["export_cap_w"]
            and not (grid_w and w["export"]) and not (w["charge"] and w["discharge"])
            and 0 <= w["vpp_delivered"] <= w["export"] and min(w.values()) >= 0,
            "meter-limit")
    flags = []
    for active, name in (
        (row["island"], "islanded"), (row["quiet"], "quiet"),
        (not row["island"] and grid_w == row["import_cap_w"], "import-limit"),
        (not row["island"] and w["export"] == row["export_cap_w"], "export-limit"),
        (w["unserved"], "load-shed"), (shortfall, "vpp-shortfall"),
        (w["curtailed"], "solar-curtailment"), (gas_step and gas_step["start"], "start"),
        (gas_step and gas_step["ramp_limited"], "ramp-limit"),
        (any(b["below_reserve"] for b in storage), "reserve-used"),
    ):
        if active:
            flags.append(name)
    for b in storage:
        for direction in ("charge", "discharge"):
            if b[direction + "_w"] == b[direction + "_limit_w"] and b[direction + "_w"]:
                flags.append(b["id"] + "-" + direction + "-limit")
    return dict(power_w=w, gas=gas_step, storage=storage, loads=loads, solar=solar, flags=flags,
                **{k: row[k] for k in ("index", "island", "quiet", "import_cap_w", "export_cap_w",
                                      "import_per_mwh", "export_per_mwh")})


def _costs(costs):
    return dict(**{k: nearest(v, TICKS) for k, v in costs.items()}, net=nearest(total(costs), TICKS))


def evaluate(rows, request, gas, generator, batteries, rule, *, fixed=None):
    policy = request["policy"]
    minutes = request["time"]["interval_minutes"]
    stores = [Battery(b, minutes) for b in batteries]
    peak = thermal = carbon = 0
    amounts = dict.fromkeys(ENERGY, 0)
    costs = dict.fromkeys(MONEY, 0)
    shed = [0, 0, 0]
    schedule = []
    for i, row in enumerate(rows):
        movement = None if fixed is None else fixed(i, row, stores)
        step = interval(row, generator[i], stores, rule, policy, fixed=movement)
        w = step["power_w"]
        for load in step["loads"]:
            shed[load["priority"] - 1] += minutes * load["unserved_w"]
        for k in amounts:
            amounts[k] += w[k] * minutes
        cash, heat, emitted = _tariff(step, gas, minutes, max(0, w["import"] - peak), policy)
        for k in costs:
            costs[k] += cash[k]
        peak = max(peak, w["import"])
        thermal += heat
        carbon += emitted
        step.update(cost_micro=_costs(cash), thermal_wh=nearest(heat, TICKS),
                    emissions_g=nearest(emitted, TICKS * 1000))
        schedule.append(step)
    objective = policy["objective"]
    deficits = {b.asset["id"]: b.deficit_milliwh(objective == "arbitrage") for b in stores}
    deficit = sum(deficits.values())
    issues = []
    if sum(shed):
        issues.append("unserved-load")
    if deficit:
        issues.append("terminal-energy")
    if amounts["vpp_shortfall"]:
        issues.append("vpp-target")
    summary = dict(status="constraints-unmet" if issues else "modeled", issues=issues,
                   energy_w_min=amounts, peak_import_w=peak,
                   peak_export_w=max(step["power_w"]["export"] for step in schedule),
                   priority_unserved_w_min=shed, terminal_deficit_milliwh=deficits,
                   cost_micro=_costs(costs), thermal_wh=nearest(thermal, TICKS),
                   emissions_g=nearest(carbon, TICKS * 1000),
                   starts=sum(bool(s["gas"] and s["gas"]["start"]) for s in schedule))
    # All objectives prioritize service, then a requested terminal floor. Exact integer
    # cost breaks ties before presentation rounding. Stable input-independent asset order.
    score = [*shed, deficit]
    if objective == "self-consumption":
        score.extend([amounts["import"] + amounts["turbine"],
                      amounts["curtailed"] + amounts["export"]])
    elif objective == "peak":
        score.append(peak)
    score.extend([total(costs), peak, amounts["charge"] + amounts["discharge"]])
    return score, summary, schedule


def best(request, site, stress="base"):
    require(stress in ("base", "connection", "solar", "prices", "fuel", "island",
                        "turbine-out", "without-storage"), "stress")
    rows = prepare(request, site, stress)
    minutes = request["time"]["interval_minutes"]
    policy = request["policy"]
    gas = next((a for a in request["assets"] if a["kind"] == model.GAS), None)
    batteries = sorted((a for a in request["assets"] if a["kind"] in model.STORES),
                       key=lambda a: (a["enrolled"], a["wear_per_mwh"], a["id"]))
    if stress == "without-storage":
        batteries = []
    choices = _policies(rows, batteries, policy["grid_charge"])
    gas_options = ("off", "backup", "economic", "follow") if gas else ("off",)
    winner = None
    ranking = []
    for strategy in gas_options:
        generation = turbine_plan(rows, gas, minutes, strategy, stress, policy)
        for rule in choices:
            score, summary, schedule = evaluate(rows, request, gas, generation, batteries, rule)
            entry = dict(turbine=strategy, storage=rule, status=summary["status"],
                         cost_micro=summary["cost_micro"]["net"], peak_import_w=summary["peak_import_w"],
                         unserved_w_min=summary["energy_w_min"]["unserved"],
                         terminal_deficit_milliwh=sum(summary["terminal_deficit_milliwh"].values()))
            ranking.append(entry)
            if winner is None or score < winner[0]:
                winner = (score, dict(dispatch=entry, summary=summary, intervals=schedule))
    return dict(winner[1], candidates=ranking)
