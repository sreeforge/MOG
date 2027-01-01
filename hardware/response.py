"""One deliberately simple thermal counterfactual. No plant model, setpoint or command."""
from lfe.catalog import require
from .values import code, fields, integer, label, scaled

FAULTS = ("none", "no-removal", "sensor-loss", "local-hold", "unknown-outcome")
KEYS = ("point cooler coolant source capacity_j_per_k gain_w removal_w auxiliary_w "
        "budget_wh seconds steps ceiling_milli")


def validate(policy, site):
    fields(policy, KEYS, "thermal-policy")
    target, cooler, coolant = (code(policy[k]) for k in ("point", "cooler", "coolant"))
    require(target in site.points and coolant in site.points and cooler in site.assets
            and "inspection" in site.doc, "thermal-binding")
    p = site.points[target]
    q = site.points[coolant]
    require(p["unit"] == q["unit"] == "C" and p.get("alarm") and q["asset"] == cooler and
            site.assets[cooler]["kind"] == "cooling-loop" and (cooler, p["asset"], "cools")
            in site.edges, "thermal-dependency")
    label(policy["source"], 96)
    require(scaled(policy["ceiling_milli"], "C") > p["alarm"]["high_milli"], "thermal-ceiling")
    for k, low, high in (("capacity_j_per_k", 1000, 10**10), ("gain_w", 0, 10**8),
                         ("removal_w", 1, 10**8), ("auxiliary_w", 1, 10**8),
                         ("budget_wh", 0, 10**7), ("seconds", 1, 300), ("steps", 2, 24)):
        integer(policy[k], low, high, "thermal-range")


def run(policy, alarm, start, floor, fault):
    """Integrate net joules exactly. Display values rounded upward to the next milli-degree."""
    capacity, dt = policy["capacity_j_per_k"], policy["seconds"]
    stored = start * capacity
    reset = alarm["reset_milli"]
    baseline = stored
    used, consecutive = 0, 0
    trace = []
    outcome = "window-ended"
    if floor >= start:
        outcome = "no-temperature-margin"
    elif start >= policy["ceiling_milli"]:
        outcome = "temperature-limit"
    else:
        for step in range(1, policy["steps"] + 1):
            if step == 2 and fault in ("sensor-loss", "local-hold", "unknown-outcome"):
                outcome = fault
                break
            running = stored > reset * capacity
            demand = policy["auxiliary_w"] if running else 0
            if used + demand * dt > 3600 * policy["budget_wh"]:
                outcome = "energy-limit"
                break
            used += demand * dt
            heat = policy["gain_w"] * dt * 1000
            baseline += heat
            stored += heat
            removable = max(0, stored - floor * capacity)
            removed = min(removable, policy["removal_w"] * dt * 1000) if (
                running and fault != "no-removal") else 0
            stored -= removed
            projected = -(-stored // capacity)
            consecutive = consecutive+1 if projected <= reset else 0
            trace.append(dict(seconds=step*dt, projected_milli=projected,
                              without_response_milli=-(-baseline // capacity),
                              input_heat_millijoules=heat, removed_millijoules=removed, auxiliary_w=demand, used_ws=used))
            if projected >= policy["ceiling_milli"]:
                outcome = "temperature-limit"
                break
            if consecutive == 2:
                outcome = "two-samples-at-or-below-reset"
                break
    reached = consecutive == 2
    return dict(method="lumped-thermal/v1", source=policy["source"], before_milli=start, unit="C",
                projected_milli=-(-stored // capacity), reset_milli=reset, reaches_reset=reached,
                coolant_milli=floor, used_ws=used, trace=trace, fault=fault, outcome=outcome,
                next="independent-verification" if reached else "escalate", physical_change=False)
