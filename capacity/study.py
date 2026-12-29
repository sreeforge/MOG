"""A one-interval, lossless transport upper bound. No equipment commands."""
from collections import deque
import hashlib
import json

REVISION = "mog.transfer/v1"
SCENARIOS = {
    # Net generator availability and transfer limits are independent assumptions.
    "constrained": (36000, 8000, 20000, 21000),
    "low-supply": (12000, 6000, 40000, 30000),
    "headroom": (36000, 8000, 40000, 30000),
}


class Invalid(ValueError):
    pass


def require(value, reason):
    if not value:
        raise Invalid(reason)


def encoded(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def decode(raw):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate-field")
        return obj

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                          parse_constant=lambda _: None)
    except Invalid:
        raise
    except (ValueError, RecursionError) as exc:
        raise Invalid("invalid-json") from exc


def template(case):
    require(type(case) is str and case in SCENARIOS, "unknown-scenario")
    reactor, turbine, tie, feeder = SCENARIOS[case]
    return {
        "revision": REVISION, "scenario": case, "topology_revision": "harbor/v1",
        "mode": "synthetic", "source": "built-in-assumptions/v1",
        "start_utc": "2030-01-15T17:00:00Z", "duration_minutes": 60,
        "buses": ["plant", "junction", "district"],
        "generation": [
            {"id": "gen-1", "kind": "nuclear", "bus": "plant", "net_limit_kw": reactor},
            {"id": "gen-2", "kind": "gas-turbine", "bus": "junction", "net_limit_kw": turbine}],
        "links": [
            {"id": "tx-1", "kind": "transmission", "from": "plant", "to": "junction",
             "limit_kw": tie},
            {"id": "dx-1", "kind": "distribution", "from": "junction", "to": "district",
             "limit_kw": feeder}],
        "battery": {"id": "store-1", "bus": "district", "capacity_kwh": 16000,
                    "opening_kwh": 6000, "reserve_kwh": 4000, "power_limit_kw": 8000},
        "loads": [{"id": "load-1", "bus": "junction", "demand_kw": 7000},
                  {"id": "load-2", "bus": "district", "demand_kw": 25000}],
    }


def defaults(case):
    base = template(case)
    return {"scenario": case, "template_sha256": digest(base),
            "district_kw": base["loads"][1]["demand_kw"],
            "reserve_kwh": base["battery"]["reserve_kwh"]}


def snapshot(request):
    require(type(request) is dict and set(request) == set(defaults("headroom")), "invalid-fields")
    base = template(request["scenario"])
    require(request["template_sha256"] == digest(base), "stale-template")
    for name, upper in (("district_kw", 100000), ("reserve_kwh", base["battery"]["opening_kwh"])):
        require(type(request[name]) is int and 0 <= request[name] <= upper, "invalid-" + name)
    base["loads"][1]["demand_kw"] = request["district_kw"]
    base["battery"]["reserve_kwh"] = request["reserve_kwh"]
    return base


def capacities(model):
    # Only validated, server-owned templates can reach this internal conversion.
    arcs = [(x["id"], "+", x["bus"], x["net_limit_kw"]) for x in model["generation"]]
    b = model["battery"]
    limit = min(b["power_limit_kw"], (b["opening_kwh"] - b["reserve_kwh"])
                * 60 // model["duration_minutes"])
    arcs.append((b["id"], "+", b["bus"], limit))
    arcs.extend((x["id"], x["from"], x["to"], x["limit_kw"]) for x in model["links"])
    arcs.extend((x["id"], x["bus"], "-", x["demand_kw"]) for x in model["loads"])
    return arcs


def bound(arcs):
    """Edmonds-Karp with a cut certificate. Parallel edges have independent residuals."""
    graph = {}
    residual = []
    for _, start, end, limit in arcs:
        i = len(residual)
        graph.setdefault(start, []).append((end, i))
        graph.setdefault(end, []).append((start, i + 1))
        residual.extend((limit, 0))
    total = 0
    while True:
        queue = deque(["+"])
        visited = {"+": None}
        while queue and "-" not in visited:
            u = queue.popleft()
            for v, index in graph.get(u, []):
                if v not in visited and residual[index] > 0:
                    visited[v] = u, index
                    queue.append(v)
        if "-" not in visited:
            break
        path, node = [], "-"
        while node != "+":
            node, index = visited[node]
            path.append(index)
        increment = min(residual[i] for i in path)
        total += increment
        for i in path:
            residual[i] -= increment
            residual[i ^ 1] += increment
    cut = [{"id": key, "capacity_kw": limit} for key, u, v, limit in arcs
           if u in visited and v not in visited]
    require(sum(x["capacity_kw"] for x in cut) == total, "inconsistent-cut")
    return total, cut


def calculate(request):
    model = snapshot(request)
    arcs = capacities(model)
    maximum, cut = bound(arcs)
    demand = sum(x["demand_kw"] for x in model["loads"])
    supply = sum(cap for _, u, _, cap in arcs if u == "+")
    gap = demand - maximum
    result = {"demand_kw": demand, "available_kw": supply, "deliverable_upper_kw": maximum,
              "shortfall_lower_kw": gap, "supply_gap_kw": max(0, demand - supply),
              "transfer_gap_kw": min(supply, demand) - maximum,
              "battery_limit_kw": next(c for key, _, _, c in arcs if key == model["battery"]["id"]),
              "minimum_cut": cut}
    return {"mode": "synthetic", "revision": REVISION, "request": request, "snapshot": model,
            "snapshot_sha256": digest(model), "result": result, "result_sha256": digest(result),
            "operational_authority": False, "telemetry": False, "native_import_verified": False,
            "limits": ["directed lossless capacity only", "no power flow or plant dynamics",
                       "ideal one-hour discharge", "no dispatch or safety determination"]}


def flex_csv(report, series):
    """One aggregate per file. The receiving sensor would need a matching unit/resolution."""
    require(series in ("demand_kw", "deliverable_upper_kw", "shortfall_lower_kw"), "unknown-series")
    require(encoded(calculate(report["request"])) == encoded(report), "replay-mismatch")
    return ("event_start,event_value\r\n" + report["snapshot"]["start_utc"] + "," +
            str(report["result"][series]) + "\r\n").encode("ascii")
