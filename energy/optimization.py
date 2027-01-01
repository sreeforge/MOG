"""Economic re-scheduling with fixed loads served and a fixed turbine path."""
import importlib.metadata
import math

from lfe.catalog import ROOT, encode, require, sha
from review.core import digest
from . import dispatch, model, physics, study

PINS = {"highspy": "1.15.1", "numpy": "2.4.6"}
REVISION = "mog.energy-economic/v1"
# Keep the original rows for this small model. No automatic presolve or parallel search.
OPTIONS = dict(output_flag=False, threads=1, parallel="off", presolve="off",
               random_seed=0, time_limit=8.0,
               mip_max_nodes=2000, mip_rel_gap=0.0, mip_abs_gap=0.99,
               mip_feasibility_tolerance=1e-8)


def setup(base):
    require(base["selected"] is not None and len(base["calendar"]) <= 12, "optimizer-window")
    r = base["request"]
    stores = sorted([b for b in r["assets"] if b["kind"] in model.STORES],
                    key=lambda a: (a["enrolled"], a["wear_per_mwh"], a["id"]))
    require(1 <= len(stores) <= 2, "optimizer-storage-count")
    gas = next((a for a in r["assets"] if a["kind"] == model.GAS), None)
    rows = physics.prepare(r, r["sites"][0], "base")
    fixed = base["selected"]["intervals"]
    for row, step in zip(rows, fixed):
        w = step["power_w"]
        direct = min(row["solar_w"], row["available_load_w"])
        row.update(direct_w=direct, extra_w=row["solar_w"] - direct,
                   net_w=w["served"] - direct - w["turbine"],
                   protected_w=w["vpp_delivered"], served_w=w["served"])
        require(row["net_w"] >= 0, "fixed-load")
    return rows, stores, gas


def _restore(row, decision, stores, policy):
    """Derive every movement without a solver. Only battery W and PV sales cross the boundary."""
    model.fields(decision, "charge_w discharge_w solar_sale_w", "solution")
    charge = model.series(decision["charge_w"], len(stores), "charge-count")
    discharge = model.series(decision["discharge_w"], len(stores), "discharge-count")
    for value in charge + discharge:
        model.integer(value, 0, model.MAX_W, "storage-w")
    require(not (sum(charge) and sum(discharge)), "opposing-fleet-flows")
    sale = decision["solar_sale_w"]
    pv_charge = min(sum(charge), row["extra_w"])
    model.integer(sale, 0, row["extra_w"] - pv_charge, "solar-sale")
    require(policy["grid_charge"] or sum(charge) == pv_charge, "unauthorized-grid-charge")
    remaining = row["net_w"]
    moves = []
    release = policy["release_reserve"] and row["island"]
    for j, b in enumerate(stores):
        move = b.move(row["index"], release, charge[j], discharge[j])
        local = min(remaining, discharge[j])
        remaining -= local
        move.update(to_load_w=local, export_w=discharge[j] - local)
        require(not move["export_w"] or b.asset["enrolled"], "opted-out")
        moves.append(move)
    purchase = remaining + sum(charge) - pv_charge
    require(row["served_w"] == row["available_load_w"] or
            not (sum(charge) or sale or sum(b["export_w"] for b in moves)), "shedding-and-sale")
    return purchase, moves, sale, row["direct_w"] + pv_charge, row["served_w"]


def assessment(base, decisions):
    rows, batteries, gas = setup(base)
    request = base["request"]
    model.series(decisions, len(rows), "schedule-length")
    generation = [s["gas"] for s in base["selected"]["intervals"]]

    def restore(i, row, stores):
        return _restore(row, decisions[i], stores, request["policy"])

    _, summary, schedule = dispatch.evaluate(rows, request, gas, generation, batteries, None,
                                             fixed=restore)
    for row, step in zip(rows, schedule):
        require(step["power_w"]["vpp_delivered"] >= row["protected_w"], "reduced-vpp")
    require(not any(summary["terminal_deficit_milliwh"].values()), "terminal-floor")
    original = base["selected"]["summary"]
    value = dict(revision=REVISION, mode="synthetic", operational_authority=False,
                 engineering_signoff=False, execution_attested=False, method="fixed-service-mip",
                 objective="minimum modeled net cost at fixed service and turbine path",
                 request=request, as_of=base["as_of"], original_sha256=digest(base),
                 source_sha256=sha((ROOT / "energy/optimization.py").read_bytes()),
                 packages=PINS.copy(), options=OPTIONS.copy(),
                 objective_units_per_micro=60 // request["time"]["interval_minutes"],
                 decisions=decisions, storage_order=[b["id"] for b in batteries],
                 intervals=schedule, summary=summary, baseline=original,
                 delta_cost_micro=summary["cost_micro"]["net"] - original["cost_micro"]["net"],
                 limits=["primal constraints replayed in integer W", "no independent optimality proof",
                         "fixed local solar priority and VPP delivery floor",
                         "no change to load served, site, outages or turbine path",
                         "no field validation, market transactions or control"])
    return value


def replay(report, expected):
    require(type(report) is dict and report.get("revision") == REVISION
            and digest(report) == expected, "economic-receipt")
    base = study.plan(report["request"], report["as_of"])
    fresh = assessment(base, report["decisions"])
    require(encode(fresh) == encode(report), "economic-mismatch")
    return fresh


def _economic_ticks(value):
    """Cost that can change, excluding the constant target penalty, served load and turbine."""
    r, summary = value["request"], value["summary"]
    minutes = r["time"]["interval_minutes"]
    policy = r["policy"]
    total = summary["peak_import_w"] * policy["peak_milli_per_kw"] * dispatch.TICKS
    for step in value["intervals"]:
        w = step["power_w"]
        wear = sum((b["charge_w"] + b["discharge_w"]) * b["wear_per_mwh"]
                   for b in step["storage"])
        total += minutes * 1000 * (
            w["import"] * step["import_per_mwh"] - w["export"] * step["export_per_mwh"]
            - w["vpp_delivered"] * policy["shortfall_per_mwh"] + wear)
    return total


def terminal_rows(stores, policy, minutes):
    """A redundant exact integer bound for each group with identical efficiencies."""
    for eta_in, eta_out in sorted({(b["eta_in"], b["eta_out"]) for b in stores}):
        members = [i for i, a in enumerate(stores)
                   if a["eta_in"] == eta_in and a["eta_out"] == eta_out]
        inventory = 0
        for i in members:
            a = stores[i]
            floor = a["terminal_wh"]
            if policy["objective"] == "arbitrage":
                floor = max(floor, a["initial_wh"])
            inventory += a["initial_wh"] - floor
        # Same exact energy ticks as Battery. The left side is an integer
        # multiple of gcd. Round the right side down, including for net charging.
        c_ticks = minutes * eta_in * eta_out
        d_ticks = minutes * 1_000_000
        divisor = math.gcd(c_ticks, d_ticks)
        yield members, c_ticks // divisor, d_ticks // divisor, inventory * 60_000 * eta_out // divisor


def solve(base):
    """Optional isolated HiGHS worker. No dependency loading during standard planning or replay."""
    for name, version in PINS.items():
        require(importlib.metadata.version(name) == version, "optimizer-pin")
    import highspy

    rows, stores, _ = setup(base)
    r = base["request"]
    policy = r["policy"]
    minutes = r["time"]["interval_minutes"]
    h = highspy.Highs()
    ok = highspy.HighsStatus.kOk
    require(h.version() == PINS["highspy"], "solver-version")
    for key, value in OPTIONS.items():
        require(h.setOptionValue(key, value) == ok, "solver-option")
    add = h.addConstr
    peak = h.addVariable(ub=max(row["import_cap_w"] for row in rows))
    metric = peak * policy["peak_milli_per_kw"]
    states = [a["initial_wh"] for a in stores]
    variables = []

    def watts(limit):
        return h.addVariable(ub=limit, type=highspy.HighsVarType.kInteger)

    for i, row in enumerate(rows):
        supplied = row["served_w"] == row["available_load_w"]
        surplus = row["extra_w"]
        net = row["net_w"]
        incoming = row["import_cap_w"]
        outgoing = row["export_cap_w"] if supplied else 0
        buying = h.addBinary()
        charging = h.addBinary()
        charge, discharge = [], []
        wear = h.expr()
        for j, a in enumerate(stores):
            avail = a["availability"][i]
            up = a["charge_w"] * avail // 1000 if supplied else 0
            down = a["discharge_w"] * avail // 1000
            c, d = watts(up), watts(down)
            charge.append(c)
            discharge.append(d)
            add(c <= up * charging)
            drawing = h.addBinary()
            add(d <= down * drawing)
            add(drawing + charging <= 1)
            end = h.addVariable(lb=a["min_wh"], ub=a["max_wh"])
            add(end == states[j] + (minutes * a["eta_in"] / 60000) * c -
                (minutes * 1000 / (60 * a["eta_out"])) * d)
            if not (row["island"] and policy["release_reserve"]):
                add(end >= a["min_wh"] + (a["reserve_wh"] - a["min_wh"]) * drawing)
            states[j] = end
            wear += (c + d) * a["wear_per_mwh"]
        buy = h.addVariable(ub=incoming)
        sell = h.addVariable(ub=outgoing)
        farm = watts(min(outgoing, surplus))
        local_pv = h.addVariable(ub=surplus)
        battery_sale = h.addVariable(ub=outgoing)
        eligible = h.expr()
        for j, a in enumerate(stores):
            if a["enrolled"]:
                eligible += discharge[j]
        add(battery_sale <= eligible)
        add(battery_sale <= sum(discharge))
        add(sum(discharge) - battery_sale <= net)
        add(local_pv + farm <= surplus)
        add(local_pv + farm >= surplus * buying)
        add(local_pv <= sum(charge))
        if not policy["grid_charge"]:
            add(local_pv == sum(charge))
        add(buy == net - sum(discharge) + battery_sale + sum(charge) - local_pv)
        add(sell == farm + battery_sale)
        add(buy <= incoming * buying)
        add(sell <= outgoing * (1 - buying))
        add(peak >= buy)
        target = h.addVariable(lb=row["protected_w"], ub=row["target_w"])
        add(target <= sell)
        add(target <= battery_sale + sum(a["available_w"] for a in row["solar"] if a["enrolled"]))
        metric += (minutes / 60) * (buy * row["import_per_mwh"] - sell * row["export_per_mwh"]
                                    + wear - target * policy["shortfall_per_mwh"])
        variables.append((charge, discharge, farm))
    for end, a in zip(states, stores):
        add(end >= a["terminal_wh"])
        if policy["objective"] == "arbitrage":
            add(end >= a["initial_wh"])
    # Show the solver the integer bound across the horizon. Per-device energy
    # and availability constraints above still apply at every interval.
    for members, c_unit, d_unit, limit in terminal_rows(stores, policy, minutes):
        charged = watts(len(rows) * sum(stores[i]["charge_w"] for i in members))
        discharged = watts(len(rows) * sum(stores[i]["discharge_w"] for i in members))
        add(charged == sum(c[i] for c, _, _ in variables for i in members))
        add(discharged == sum(d[i] for _, d, _ in variables for i in members))
        add(discharged * d_unit - charged * c_unit <= limit)
    # All supported intervals divide an hour. Whole W, integer prices and a
    # milli-per-kW peak rate put the best cost for each fixed power schedule on
    # this integer lattice. Use an absolute gap smaller than one such unit.
    scale = 60 // minutes
    require(h.minimize(metric * scale) == ok and h.getModelStatus() == highspy.HighsModelStatus.kOptimal,
            "economic-solve-withheld")

    def integral(variable):
        v = h.val(variable)
        require(math.isfinite(v) and abs(v - round(v)) < 1e-5, "noninteger-power")
        return round(v)

    decisions = [dict(charge_w=list(map(integral, c)), discharge_w=list(map(integral, d)),
                      solar_sale_w=integral(pv)) for c, d, pv in variables]
    result = assessment(base, decisions)
    measure, remainder = divmod(_economic_ticks(result) * scale, dispatch.TICKS)
    bound = h.getInfo().mip_dual_bound
    require(not remainder and abs(measure - h.getObjectiveValue()) <= 0.01
            and -0.01 <= measure - bound < 1, "objective-mismatch")
    return result
