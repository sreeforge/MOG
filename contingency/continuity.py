"""Bounded four-bus example. Keep loss of supply distinct from numerical failure."""
import argparse
import math
import sys

from electrical import radial
from electrical.native import PINS
from lfe.catalog import ROOT, decode, encode, require, sha
from . import native
from .model import digest

REVISION = "mog.continuity/v1"
FILES = ("contingency/continuity.py", "contingency/native.py", "contingency/model.py",
         "electrical/native.py", "electrical/radial.py", "lfe/catalog.py")
OMISSIONS = (None, 31, 32, 33, 34, 21)
DEMAND = (1450, 1800, 2150)
LIMIT = 256 * 1024


def scenario(method="screen"):
    require(method in ("screen", "pgm"), "method")
    grid = radial.pgm_input("loaded")
    data = grid["data"]
    data["node"] += [dict(data["node"][0], id=i) for i in (13, 14)]
    data["line"] = [
        dict(data["line"][0], id=i, from_node=u, to_node=v, r1=r, x1=x, i_n=amps)
        for i, u, v, r, x, amps in (
            (31, 11, 12, 0.40, 0.30, 110.0), (32, 11, 13, 0.55, 0.40, 115.0),
            (33, 12, 13, 0.28, 0.24, 65.0), (34, 13, 14, 0.22, 0.27, 50.0))]
    data["sym_load"] += [
        dict(data["sym_load"][0], id=i, node=bus, p_specified=p, q_specified=q)
        for i, bus, p, q in ((42, 13, 350000.0, 120000.0), (43, 14, 240000.0, 75000.0))]
    return dict(
        revision=REVISION, mode="synthetic", operational_authority=False, frequency_hz=50,
        grid=grid, vary_load_id=41, active_kw=list(DEMAND), omit_one=list(OMISSIONS),
        minimum_pu=0.95, method=dict(name=method, native=None if method == "screen" else dict(
            packages=PINS.copy(), calculation="symmetric-newton-raphson", max_iterations=30,
            error_tolerance=1e-10, absolute_tolerance=radial.ABS_TOL.copy())),
        units=dict(u="V line-line", p="W three-phase", q="var three-phase", i="A",
                   r1="ohm", x1="ohm", loading="current/rating", u_pu="voltage/rating"),
        assumptions=["invented 10 kV loop and spur", "undirected connectivity from source 21",
                     "one omission per snapshot", "constant P,Q including fixed kvar at bus 12",
                     "no alternate supply, shunts, switching or redispatch",
                     "connectivity does not establish voltage, service adequacy or stability"],
        code_sha256=digest({path: sha((ROOT / path).read_bytes()) for path in FILES}))


def component(plan, demand, omit):
    data = plan["grid"]["data"]
    loads = [dict(a, p_specified=float(demand * 1000)) if a["id"] == plan["vary_load_id"]
             else a.copy() for a in data["sym_load"]]
    lines = [a for a in data["line"] if a["id"] != omit]
    sources = [a for a in data["source"] if a["id"] != omit]
    live = {a["node"] for a in sources}
    for _ in data["node"]:
        for line in lines:
            pair = {line["from_node"], line["to_node"]}
            if live & pair:
                live.update(pair)

    missing = [a for a in loads if a["node"] not in live]
    view = dict(active_kw=demand, omitted=omit, connected=sorted(live),
                disconnected=sorted(a["id"] for a in data["node"] if a["id"] not in live),
                disconnected_load_ids=[a["id"] for a in missing],
                disconnected_w=int(sum(a["p_specified"] for a in missing)))
    if not live:
        return view, None
    return view, dict(plan["grid"], data=dict(
        node=[a for a in data["node"] if a["id"] in live], source=sources,
        sym_load=[a for a in loads if a["node"] in live],
        line=[a for a in lines if a["from_node"] in live]))


def residuals(grid, values, minimum_pu):
    """Reconstruct phasors up to rotation. Enforce terminal signs, KCL and loop closure."""
    data = grid["data"]
    expected = {str(a["id"]): kind for kind, rows in data.items() for a in rows}
    require(type(values) is dict and values.keys() == expected.keys(), "component-set")
    for key, row in values.items():
        require(type(row) is dict and row.keys() == set(native.FIELDS[expected[key]]), "fields")
        for item in row.values():
            native.number(item)

    def match(a, b, unit):
        delta = abs(a - b)
        require(delta <= radial.ABS_TOL[unit], "ac-residual-" + unit)

    def power(row, suffix=""):
        return complex(row["p" + suffix], row["q" + suffix])

    def check_power(a, b):
        match(a.real, b.real, "w")
        match(a.imag, b.imag, "var")

    # Use line-to-line voltages. Scaled current J = sqrt(3) I = conj(S / V).
    source = data["source"][0]
    root = source["node"]
    nominal = data["node"][0]["u_rated"]
    voltages = {root: complex(values[str(root)]["u"])}
    balance = {a["id"]: 0j for a in data["node"]}
    balance[root] = power(values[str(source["id"])])
    ratio = source["rx_ratio"]
    zs = (nominal**2 / source["sk"]) * complex(ratio, 1) / math.hypot(ratio, 1)
    require(voltages[root].real > 0, "source-voltage")
    match(abs(voltages[root] + zs * (balance[root] / voltages[root]).conjugate()),
          nominal * source["u_ref"], "v")

    for load in data["sym_load"]:
        s = power(values[str(load["id"])])
        check_power(s, complex(load["p_specified"], load["q_specified"]))
        balance[load["node"]] -= s

    pending = list(data["line"])
    while pending:
        line = next((a for a in pending if a["from_node"] in voltages
                     or a["to_node"] in voltages), None)
        require(line is not None, "unexpected-island")
        pending.remove(line)
        row = values[str(line["id"])]
        u, v = line["from_node"], line["to_node"]
        a, b = power(row, "_from"), power(row, "_to")
        balance[u] -= a
        balance[v] -= b
        if u not in voltages:
            u, v, a, b = v, u, b, a
        require(abs(voltages[u]) > 0, "zero-voltage")
        j = (a / voltages[u]).conjugate()
        other = voltages[u] - complex(line["r1"], line["x1"]) * j
        match(voltages.setdefault(v, other), other, "v")
        check_power(b, -voltages[v] * j.conjugate())
        amps = abs(j) / math.sqrt(3)
        match(row["i_from"], amps, "a")
        match(row["i_to"], amps, "a")
        match(row["loading"], amps / line["i_n"], "pu")

    for node in data["node"]:
        key = node["id"]
        row = values[str(key)]
        # A deliberately narrow domain for this fixture, not a security criterion.
        require(0.8 <= row["u_pu"] <= 1.1, "outside-fixture")
        match(row["u"], abs(voltages[key]), "v")
        match(row["u_pu"], row["u"] / node["u_rated"], "pu")
        check_power(balance[key], 0j)

    def flagged(kind, test):
        return [a["id"] for a in data[kind] if test(values[str(a["id"])])]

    return dict(residuals_within_tolerance=True,
                low_voltage=flagged("node", lambda r: r["u_pu"] < minimum_pu),
                above_rating=flagged("line", lambda r: r["loading"] > 1),
                loss_w=sum(values[str(a["id"])]["p_from"] + values[str(a["id"])]["p_to"]
                           for a in data["line"]))


def run(method="screen", *, solver=None):
    plan = scenario(method)
    cases = []
    for demand in plan["active_kw"]:
        for omit in plan["omit_one"]:
            row, grid = component(plan, demand, omit)
            row.update(grid_sha256=digest(grid) if grid else None, ac=None, checks=None,
                       bus_v={str(a["id"]): None for a in plan["grid"]["data"]["node"]})
            if grid is None:
                row["stage"] = "no-supply"
            elif method == "screen":
                row["stage"] = "connectivity-only"
            else:
                require(solver is not None, "missing-solver")
                original = digest(plan)
                measurements = solver(grid, plan)
                require(original == digest(plan) and digest(grid) == row["grid_sha256"],
                        "changed-input")
                checks = residuals(grid, measurements, plan["minimum_pu"])
                row.update(stage="ac-residuals-checked", ac=measurements, checks=checks)
                row["bus_v"].update({str(i): measurements[str(i)]["u"] for i in row["connected"]})
            cases.append(row)
    return dict(scenario=plan, scenario_sha256=digest(plan), cases=cases,
                mode="synthetic", operational_authority=False, engineering_signoff=False,
                execution_attested=False,
                limitations=["no field data or operational signoff", "one small balanced model",
                             "missing voltage is unknown, never zero"])


def replay(report, expected):
    """Check a separately retained receipt, then recompute every screen and AC invariant."""
    require(type(report) is dict and digest(report) == expected, "receipt")
    rows = report.get("cases")
    require(isinstance(rows, list) and len(rows) == len(DEMAND) * len(OMISSIONS)
            and all(type(r) is dict for r in rows), "cases")
    ac = iter(row.get("ac") for row in rows if row.get("stage") == "ac-residuals-checked")

    def recorded(grid, plan):
        return next(ac, None)

    restored = run(report["scenario"]["method"]["name"], solver=recorded)
    require(encode(restored) == encode(report), "different-report")
    return restored


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pgm", action="store_true", help="use pinned isolated native solver")
    group.add_argument("--replay", metavar="SHA256", help="check a JSON report on stdin")
    args = parser.parse_args(argv)
    try:
        if args.replay is not None:
            result = replay(decode(sys.stdin.buffer.read(LIMIT + 1), LIMIT), args.replay)
        else:
            result = run("pgm", solver=native.solve) if args.pgm else run()
        sys.stdout.buffer.write(encode(result) + b"\n")
        print(digest(result), file=sys.stderr)
        return 0
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, RuntimeError,
            ImportError, OSError, IndexError):
        print("Withheld. Check the input, receipt and solver environment.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
