"""Transport screen and balanced, constant-power AC checks for the same snapshots."""
import math

from capacity.study import bound
from electrical.radial import reference_for
from lfe.catalog import require
from . import model, native


def screen(case):
    limit, cut = bound(case["arcs"])
    return dict(upper_kw=limit, gap_kw=case["demand_kw"] - limit, minimum_cut=cut)


def _check_topology(data):
    # The reduction is valid only for this single-source, two-node series network.
    require(set(data) == {"source", "sym_load", "node", "line"}
            and len(data["source"]) == len(data["sym_load"]) == 1, "unexpected-topology")
    source, load = data["source"][0], data["sym_load"][0]
    require(data["node"] == [{"id": 11, "u_rated": 10000}, {"id": 12, "u_rated": 10000}]
            and (source["id"], source["node"], source["status"], source["u_ref_angle"])
            == (21, 11, 1, 0) and source["sk"] > 0 and source["u_ref"] > 0
            and (load["id"], load["node"], load["status"], load["type"]) == (41, 12, 1, 0),
            "unexpected-topology")
    lines = data["line"]
    ids = {line["id"] for line in lines}
    require(1 <= len(ids) == len(lines) and ids <= {31, 32}, "unexpected-lines")
    for line in lines:
        require((line["from_node"], line["to_node"], line["from_status"], line["to_status"])
                == (11, 12, 1, 1) and line["c1"] == line["tan1"] == 0
                and all(math.isfinite(line[k]) and line[k] > 0 for k in ("r1", "x1", "i_n")),
                "unsupported-line")


def reference(grid):
    """Reduce parallel series impedances, then restore each line's terminal quantities."""
    data = grid["data"]
    _check_topology(data)
    lines = data["line"]
    impedance = {line["id"]: complex(line["r1"], line["x1"]) for line in lines}
    equivalent = 1 / sum(1 / z for z in impedance.values())
    reduced = dict(lines[0], r1=equivalent.real, x1=equivalent.imag)
    result = reference_for(dict(grid, data=dict(data, line=[reduced])))
    sending = complex(result["injection_w"], result["injection_var"])
    demand = complex(result["load_w"], result["load_var"])
    values = {
        "11": dict(u=result["sending_v"], u_pu=result["sending_v"] / data["node"][0]["u_rated"]),
        "12": dict(u=result["receiving_v"], u_pu=result["receiving_pu"]),
        "21": dict(p=sending.real, q=sending.imag),
        "41": dict(p=demand.real, q=demand.imag),
    }
    for line in lines:
        # I_branch / I_total = Zeq / Zbranch. Complex power uses conjugate current.
        share = equivalent / impedance[line["id"]]
        current = result["current_a"] * abs(share)
        start, end = sending * share.conjugate(), -demand * share.conjugate()
        values[str(line["id"])] = dict(
            i_from=current, i_to=current, loading=current / line["i_n"],
            p_from=start.real, q_from=start.imag, p_to=end.real, q_to=end.imag)
    return values


def violations(values, limits):
    flags = []
    if values["12"]["u_pu"] < limits["minimum_receiving_pu"]:
        flags.append("low-voltage")
    for key, row in sorted(values.items()):
        if "loading" in row and row["loading"] > 1:
            flags.append("over-current-" + key)
    return flags


def evaluate(plan, case, transport, measured):
    """The same verifier handles live calculations and saved observations."""
    grid = case["grid"]
    row = {key: case[key] for key in ("profile", "offset_kw", "omitted", "compute_kw",
                                       "cooling_kw", "auxiliary_kw", "demand_kw")}
    row.update(case_sha256=model.digest(case), grid_sha256=model.digest(grid),
               screen=transport, ac=None, flags=[])
    if transport["gap_kw"]:
        row["flags"].append("screen-gap")
    if not grid["data"]["source"]:
        require(transport["upper_kw"] == 0 and measured is None, "inconsistent-island")
        row["flags"].append("no-source")
        return row

    expected = reference(grid)
    flags = violations(expected, plan["limits"])
    crosscheck = plan["method"]["native"]
    if crosscheck is not None:
        native.compare(expected, measured, crosscheck["absolute_tolerance"])
        require(violations(measured, plan["limits"]) == flags, "limit-disagreement")
    else:
        require(measured is None, "unexpected-native-result")
    row["flags"].extend(flags)
    lines = []
    for line in grid["data"]["line"]:
        values = expected[str(line["id"])]
        lines.append(dict(id=line["id"], current_ma=round(values["i_from"] * 1000),
                          margin_ma=round((line["i_n"] - values["i_from"]) * 1000),
                          loading_ppm=round(values["loading"] * 1_000_000),
                          loss_w=round(values["p_from"] + values["p_to"])))
    row["ac"] = dict(receiving_ppm=round(expected["12"]["u_pu"] * 1_000_000),
                     loss_w=round(expected["21"]["p"] - expected["41"]["p"]),
                     peak_ppm=max(line["loading_ppm"] for line in lines),
                     lines=lines, numerical_match=crosscheck is not None)
    return row


def peak(row):
    return row["ac"]["peak_ppm"]


def gap(row):
    return row["screen"]["gap_kw"]


def compare(rows):
    """Keep changes at the same load separate from changes at the same outage."""
    index = {(r["profile"], r["omitted"], r["offset_kw"]): r for r in rows}
    groups = []
    for profile, _ in model.PROFILES:
        for outage in model.OUTAGES:
            samples = [r for r in rows if r["profile"] == profile and r["omitted"] == outage]
            low, middle, high = samples
            intact = index[profile, None, 0]
            central = index["central", outage, 0]
            groups.append(dict(
                profile=profile, omitted=outage,
                gap_increase_kw=gap(middle) - gap(intact),
                peak_change_ppm=peak(middle) - peak(intact) if middle["ac"] else None,
                gap_vs_central_kw=gap(middle) - gap(central),
                peak_vs_central_ppm=peak(middle) - peak(central) if middle["ac"] else None,
                gap_samples_kw=[gap(r) for r in samples],
                peak_samples_ppm=[peak(r) for r in samples] if middle["ac"] else None,
                flags_change=any(r["flags"] != middle["flags"] for r in (low, high)),
                flags=middle["flags"]))
    return groups


def result(plan, rows):
    require(len(rows) == model.SAMPLES, "incomplete-study")
    return dict(study_sha256=model.digest(plan), snapshot=plan, rows=rows,
                comparisons=compare(rows), status="computed", requires_human_review=True,
                execution_attested=False, engineering_signoff=False, operational_authority=False)
