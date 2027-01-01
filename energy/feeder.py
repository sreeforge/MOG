"""Optional check of scheduled meter transfers on a specific invented parallel network."""
from contingency import model as network, native, study as ac
from electrical import radial
from lfe.catalog import encode, require
from review.core import digest
from . import model

TEMPLATE = "mog.parallel-10kv-50hz/v1"
REVISION = "mog.meter-feeder/v1"
NUMERICAL = "mog.meter-observations/v1"
MAX_NATIVE = 12
OMIT = (None, 31, 32)


def validate(config, n):
    if config is None:
        return
    model.fields(config, "template pairs meter_var", "feeder")
    require(config["template"] == TEMPLATE, "unsupported-feeder")
    model.integer(config["pairs"], 1, 64, "feeder-pairs")
    for value in model.series(config["meter_var"], n, "meter-var-series"):
        model.integer(value, -model.MAX_W, model.MAX_W, "meter-var", nullable=True)


def template(config):
    """Reuse both circuits, source and units without inheriting a demand or tariff."""
    base = network.snapshot(network.parameters(method="pgm"))
    grid = base["grid_template"]
    del grid["data"]["sym_load"][0]["q_specified"]
    del base["method"]["screen"]
    return dict(template=TEMPLATE, pairs=config["pairs"], grid=grid, frequency_hz=base["frequency_hz"],
                method=base["method"], omit_one=list(OMIT),
                min_pu=base["limits"]["minimum_receiving_pu"], max_pu=1.05,
                max_abs_w_per_pair=4_000_000, max_abs_var_per_pair=1_000_000,
                assumptions=[
                    "Invented 10 kV, 50 Hz, balanced two-bus network. Independent copies share P and Q equally.",
                    "Import and reactive absorption at the meter are positive. Export is negative load.",
                    "Each snapshot omits at most one circuit of one representative pair. No redistribution.",
                    "Open grid intervals have no AC result. No island network or grid-forming model.",
                    "Line losses are upstream of the meter and excluded from scheduling and bills.",
                    "Limits and model domain are illustrative. Escalate to engineering and utility review."])


def snapshots(config, plan, schedule):
    """Skip unknown Q, islanded intervals and all duties outside the declared model domain."""
    count = plan["pairs"]
    template_data = plan["grid"]["data"]
    for i, step in enumerate(schedule):
        w = step["power_w"]["import"] - step["power_w"]["export"]
        var = config["meter_var"][i]
        status = ("islanded" if step["island"] else "missing-reactive" if var is None else
                  "outside-fixture" if abs(w) > count * plan["max_abs_w_per_pair"]
                  or abs(var) > count * plan["max_abs_var_per_pair"] else "evaluated")
        row = dict(index=i, meter_w=w, meter_var=var, status=status)
        options = []
        if status == "evaluated":
            load = dict(template_data["sym_load"][0], p_specified=w / count, q_specified=var / count)
            for omitted in OMIT:
                lines = [s for s in template_data["line"] if s["id"] != omitted]
                grid = dict(plan["grid"], data=dict(template_data, sym_load=[load], line=lines))
                options.append((omitted, grid))
        yield row, options


def flags(plan, values):
    issues = ac.violations(values, dict(minimum_receiving_pu=plan["min_pu"]))
    if values["12"]["u_pu"] > plan["max_pu"]:
        issues.append("high-voltage")
    return issues


def evaluate(request, schedule):
    config = request.get("feeder")
    if config is None:
        return None
    plan = template(config)
    rows = []
    checked = flagged = 0
    missing = []
    for row, options in snapshots(config, plan, schedule):
        if row["status"] in ("missing-reactive", "outside-fixture"):
            missing.append(row["index"])
        checks = []
        for omitted, grid in options:
            values = ac.reference(grid)
            issues = flags(plan, values)
            load = values["41"]["p"]
            lines = []
            for line in grid["data"]["line"]:
                item = values[str(line["id"])]
                lines.append(dict(id=line["id"], current_ma=round(1000 * item["i_from"]),
                                  loading_ppm=round(1e6 * item["loading"]),
                                  margin_ma=round(1000 * (line["i_n"] - item["i_from"]))))
            checked += 1
            flagged += bool(issues)
            checks.append(dict(omitted=omitted, input_sha256=digest(grid), flags=issues, lines=lines,
                               receiving_ppm=round(1e6 * values["12"]["u_pu"]),
                               line_loss_milliwatts=round(1000 * (values["21"]["p"] - load))))
        rows.append(dict(row, cases=checks))
    return dict(revision=REVISION, network=plan, checked=checked, flagged=flagged,
                unevaluated_connected_indices=missing, held_connected=len(missing), rows=rows,
                mode="synthetic", engineering_signoff=False, operational_authority=False,
                numerical_cross_check=False, method="balanced-closed-form",
                units=dict(current_ma="mA", margin_ma="mA", receiving_ppm="ppm rated voltage",
                           line_loss_milliwatts="milliwatts per pair", loading_ppm="ppm of rating"))


def verify_ready(base):
    feeder = base["feeder"]
    require(feeder and feeder["checked"] and not feeder["unevaluated_connected_indices"]
            and len(base["calendar"]) <= MAX_NATIVE, "ac-check-window")
    return feeder


def verify(base, *, solver=None, measurements=None):
    """Use a numerical worker or untrusted values. Rebuild every input and reference independently."""
    feeder = verify_ready(base)
    if solver is None:
        model.series(measurements, feeder["checked"], "measurement-count")
    else:
        require(measurements is None, "one-measurement-source")
    request = base["request"]
    plan = template(request["feeder"])
    support = plan["method"]["native"]
    require(encode(plan) == encode(feeder["network"]), "feeder-changed")
    rows = []
    for row, options in snapshots(request["feeder"], plan, base["selected"]["intervals"]):
        for omitted, grid in options:
            expected = ac.reference(grid)
            identity = digest(grid)
            values = measurements[len(rows)]["values"] if solver is None else solver(grid, plan)
            require(identity == digest(grid), "grid-changed")
            native.compare(expected, values, radial.ABS_TOL)
            issues = flags(plan, expected)
            require(flags(plan, values) == issues, "limit-disagreement")
            rows.append(dict(index=row["index"], omitted=omitted, input_sha256=identity,
                             values=values, flags=issues))
    require(len(rows) == feeder["checked"], "measurement-count")
    require(encode(plan) == encode(feeder["network"]), "feeder-changed")
    return dict(revision=NUMERICAL, mode="synthetic", operational_authority=False,
                engineering_signoff=False, execution_attested=False, original_sha256=digest(base),
                as_of=base["as_of"], request=request, settings=support, measurements=rows,
                units=dict(u="V", u_pu="pu", p="W", q="var", i="A", loading="current/rating"),
                checked=len(rows), flagged=sum(bool(row["flags"]) for row in rows))


def replay(report, expected, *, base=None):
    from . import study
    require(type(report) is dict and report.get("revision") == NUMERICAL
            and digest(report) == expected, "ac-receipt")
    if base is None:
        base = study.plan(report["request"], report["as_of"])
    require(digest(base) == report.get("original_sha256"), "different-baseline")
    try:
        checked = verify(base, measurements=report.get("measurements"))
    except (TypeError, KeyError, IndexError, ArithmeticError):
        raise ValueError("invalid-observation") from None
    require(encode(report) == encode(checked), "ac-mismatch")
    return checked
