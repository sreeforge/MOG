"""Local AC-bus arithmetic. All internal powers are integer W, time is elapsed minutes."""
from lfe.catalog import require


def ceil_div(a, b):
    return -(-a // b)


def nearest(a, b):
    """Round once to nearest integer, ties away from zero."""
    return (1 if a >= 0 else -1) * ((abs(a) + b // 2) // b)


def cooling(asset, base_w):
    return ceil_div(base_w * asset.get("cooling_permille", 0), 1000)


def forecast(asset):
    """One-step persistence of pre-availability demand or solar potential. Never look ahead."""
    observed = asset["profile_w"]
    predicted = [asset["seed_w"], *observed[:-1]]
    errors = [p - y if p is not None and y is not None else None
              for p, y in zip(predicted, observed)]
    paired = [e for e in errors if e is not None]
    return dict(id=asset["id"], method="previous-interval/v1", predicted_w=predicted,
                actual_input_w=observed.copy(), error_w=errors, pairs=len(paired),
                missing_input_indices=[i for i, y in enumerate(observed) if y is None],
                unscored_indices=[i for i, e in enumerate(errors) if e is None],
                mae_w=nearest(sum(map(abs, paired)), len(paired)) if paired else None,
                bias_w=nearest(sum(paired), len(paired)) if paired else None)


def prepare(request, site, stress):
    """One immutable input per interval and candidate site. Apply one explicit change at a time."""
    policy = request["policy"]
    assets = sorted(request["assets"], key=lambda a: a["id"])
    loads = sorted((a for a in assets if a["kind"] == "load"), key=lambda a: a["priority"])
    arrays = sorted((a for a in assets if a["kind"] == "solar"), key=lambda a: a["enrolled"])
    ratio = site["derate_permille"] if stress == "connection" else 1000
    pv_scale = policy["solar_stress_permille"] if stress == "solar" else 1000
    import_shift = policy["price_shift_per_mwh"] if stress == "prices" else 0
    rows = []
    for i, period in enumerate(request["periods"]):
        island = policy["mode"] == "islanded" or stress == "island" or period["outage"]
        demand, production = [], []
        for a in loads:
            base = a["profile_w"][i]
            extra = cooling(a, base)
            maximum = (base + extra) * a["availability"][i] // 1000
            demand.append(dict(id=a["id"], priority=a["priority"], base_w=base,
                               cooling_w=extra, requested_w=base + extra, available_w=maximum))
        for a in arrays:
            potential = a["profile_w"][i] * pv_scale // 1000
            limit = a["rated_w"] * a["availability"][i] // 1000
            production.append(dict(id=a["id"], enrolled=a["enrolled"], potential_w=potential,
                                   available_w=min(limit, potential)))
        rows.append(dict(index=i, island=island, quiet=period["quiet"],
                         import_cap_w=0 if island else site["import_w"] * ratio // 1000,
                         export_cap_w=0 if island or not policy["allow_export"]
                         else site["export_w"] * ratio // 1000,
                         import_per_mwh=period["import_per_mwh"] + import_shift,
                         export_per_mwh=period["export_per_mwh"], target_w=period["target_w"],
                         loads=demand, solar=production,
                         requested_w=sum(x["requested_w"] for x in demand),
                         available_load_w=sum(x["available_w"] for x in demand),
                         solar_w=sum(x["available_w"] for x in production)))
    return rows


class Battery:
    """Exact energy ticks. An integer W-minute adds eta_in * eta_out or draws 1,000,000."""

    def __init__(self, asset, minutes):
        self.asset = asset
        self.step = minutes
        self.scale = 60 * 1000 * asset["eta_out"]  # ticks per Wh
        self.add = minutes * asset["eta_in"] * asset["eta_out"]
        self.take = minutes * 1_000_000
        self.energy = asset["initial_wh"] * self.scale

    def limits(self, index, release):
        a = self.asset
        availability = a["availability"][index]
        floor = self.scale * a["min_wh" if release else "reserve_wh"]
        charge = min(a["charge_w"] * availability // 1000,
                     (a["max_wh"] * self.scale - self.energy) // self.add)
        discharge = min(a["discharge_w"] * availability // 1000,
                        max(0, self.energy - floor) // self.take)
        return charge, discharge

    def move(self, index, release, charge, discharge):
        a = self.asset
        up, down = self.limits(index, release)
        require(type(charge) is int and type(discharge) is int and not (charge and discharge)
                and 0 <= charge <= up and 0 <= discharge <= down, "storage-limit")
        prior = self.energy
        self.energy += charge * self.add - discharge * self.take
        require(a["min_wh"] * self.scale <= self.energy <= a["max_wh"] * self.scale,
                "storage-balance")
        return dict(id=a["id"], enrolled=a["enrolled"], charge_w=charge, discharge_w=discharge,
                    charge_limit_w=up, discharge_limit_w=down, before_ticks=str(prior),
                    after_ticks=str(self.energy), ticks_per_wh=self.scale,
                    soc_wh=nearest(self.energy, self.scale),
                    below_reserve=self.energy < a["reserve_wh"] * self.scale,
                    wear_per_mwh=a["wear_per_mwh"])

    def deficit_milliwh(self, arbitrage):
        target = self.asset["terminal_wh"]
        if arbitrage:
            target = max(target, self.asset["initial_wh"])
        return ceil_div(max(0, target * self.scale - self.energy) * 1000, self.scale)


def turbine_plan(rows, gas, minutes, rule, stress, policy):
    """One on-window per uninterrupted availability block. Standby consumes no modeled fuel."""
    size = len(rows)
    if gas is None:
        return [None] * size
    fuel_price = gas["fuel_per_mwh"]
    if stress == "fuel":
        fuel_price = nearest(fuel_price * policy["fuel_stress_permille"], 1000)
    marginal = fuel_price * gas["heat_wh_per_kwh"] + 1000 * gas["variable_per_mwh"]
    ramp = gas["ramp_w_per_min"] * minutes
    steps = gas["start_steps"]
    plan = []
    for i, row in enumerate(rows):
        capacity = gas["rated_w"] * gas["availability"][i] // 1000
        blocked = ("outage" if stress == "turbine-out" or not capacity else
                   "maintenance" if gas["maintenance"][i] else "quiet" if row["quiet"] else None)
        plan.append(dict(id=gas["id"], available_w=0 if blocked else capacity,
                         reason=blocked, state="unavailable" if blocked else "off",
                         output_w=0, start=False, fuel_per_mwh=fuel_price, ramp_limited=False))
    if rule == "off":
        return plan
    i = 0
    while i < size:
        if not plan[i]["available_w"]:
            i += 1
            continue
        begin = i
        while i < size and plan[i]["available_w"]:
            i += 1
        stop = i
        desired = []
        for t in range(begin, stop):
            row = rows[t]
            net = max(0, row["available_load_w"] - row["solar_w"])
            full = rule == "follow" or (rule == "economic" and
                                        row["import_per_mwh"] * 1000 > marginal)
            target = net if full else max(0, net - row["import_cap_w"])
            desired.append(min(target, plan[t]["available_w"]))
        # Derate ahead of impending low demand, maintenance or a quiet period.
        # Zero is required at stopped boundaries. No fictitious sink for surplus.
        powers = []
        for j, target in enumerate(desired):
            now = 0 if j < steps else min(target, (powers[-1] if powers else 0) + ramp)
            powers.append(now)
        for j in reversed(range(len(powers))):
            if j + 1 < len(powers) or stop < size:
                powers[j] = min(powers[j], (powers[j + 1] if j + 1 < len(powers) else 0) + ramp)
        on = [j for j, p in enumerate(powers) if p]
        if not on:
            continue
        start = on[0] - steps
        for j, power in enumerate(powers):
            step = plan[begin + j]
            if start <= j <= on[-1]:
                step.update(start=(j == start), state="starting" if j < on[0] else
                            "generating" if power else "standby")
            step.update(output_w=power, ramp_limited=(j >= steps and power < desired[j]))
    return plan
