"""Run selected feeder comparisons against one baseline and replay every case offline."""
from . import charging, evidence, harbor, intervals, runtime, storage_flow, study
from .catalog import PYTHON, decode, encode, require, sha

LIMIT = 4 * 1024**2
RENDER = {"quarters": intervals.markdown, "charging": charging.markdown, "storage": storage_flow.markdown}


def selection(doc, *, quarters=False, with_cdf=False, sessions=None, feeders=None):
    names = set(study.check_study(doc)["projects"])
    require(type(quarters) is bool and type(with_cdf) is bool, "invalid-experiment")
    require(quarters or sessions is not None or feeders is not None, "choose-an-experiment")
    require(names.intersection(intervals.METERS), "interval-meter-required")
    require(names.intersection(intervals.SOLVERS), "interval-solver-required")
    if with_cdf:
        require(quarters and {"covxtreme", "trolie"} <= names, "cdf-needs-quarters-covxtreme-trolie")
    if sessions is not None:
        require(type(sessions) is int and 0 < sessions <= 60000 and sessions % 3 == 0, "balanced-session-count")
        require("citrineos" in names, "charging-register-required")
    if feeders is not None:
        require(type(feeders) is int and 0 < feeders < 10**24, "invalid-feeder-count")
        require(names.intersection(harbor.OPTIMIZERS), "storage-optimizer-required")
    return dict(quarters=quarters, with_cdf=with_cdf, sessions=sessions, feeders=feeders)


def evaluate(doc, options, acquire, *, arch=None):
    """Recompute projections from checked observations. Never follow a step list supplied by a capture."""
    cases, analyses = {}, {}
    settings = selection(doc, **options)

    def observe(label, case):
        nonlocal arch
        rows = acquire(label, case)
        names = case["projects"]
        require(type(rows) is list and len(rows) == len(names) and all(type(r) is dict for r in rows)
                and [r.get("project") for r in rows] == study.ordered(names), "experiment-receipt-order")
        if arch is None:
            arch = rows[0].get("architecture")
        require(type(arch) is str and arch in PYTHON and all(r.get("architecture") == arch for r in rows),
                "experiment-platform")
        comparison = evidence.compose(names, rows, study=case)
        cases[label] = dict(study=case, records=rows, comparison_sha256=comparison["comparison_sha256"])
        return rows

    baseline = observe("baseline", doc)
    if settings["quarters"]:
        trial = intervals.Hour(doc, baseline)
        values = trial.analyze([observe(f"quarter-{i}", trial.case(i)) for i in range(1, 5)])
        cdf = observe("distribution", intervals.distribution_case(values)) if settings["with_cdf"] else None
        analyses["quarters"] = intervals.summary(values, cdf)
    if settings["sessions"] is not None:
        trial = charging.Charging(doc, baseline, settings["sessions"])
        analyses["charging"] = trial.compare(observe("charging", trial.case))
    if settings["feeders"] is not None:
        trial = storage_flow.StorageFlow(doc, baseline, settings["feeders"])
        hours = [observe(f"hour-{i}", trial.case(i)) for i in range(1, 7)]
        analyses["storage"] = trial.analyze(hours)
    result = dict(revision="mog.lfe-experiment/v1", mode="synthetic", architecture=arch, authenticated=False,
                  operational_authority=False, settings=settings, cases=cases, analyses=analyses,
                  total_receipts=sum(len(step["records"]) for step in cases.values()))
    capture = dict(result, experiment_sha256=sha(encode(result)))
    require(len(encode(capture)) < LIMIT, "experiment-size")
    return capture


def execute(doc, options, **local):
    def acquire(label, case):
        return runtime.run(case["projects"], study=case, **local)

    return evaluate(doc, options, acquire)


def verify(doc, options, arch, stream):
    obj = decode(stream.read(LIMIT + 1), LIMIT)
    require(type(obj) is dict and type(obj.get("cases")) is dict, "experiment-capture")
    require(type(arch) is str and arch in PYTHON, "experiment-platform")

    def acquire(label, case):
        saved = obj["cases"].get(label)
        require(type(saved) is dict and encode(saved.get("study")) == encode(case), "experiment-case")
        return saved.get("records")

    approved = evaluate(doc, options, acquire, arch=arch)
    require(encode(approved) == encode(obj), "experiment-mismatch")
    return approved


def review(doc, options, args, stream):
    run = verify(doc, options, args.arch, stream)
    if args.case is not None:
        require(args.case in run["cases"] and args.format in ("study", "records"), "select-an-experiment-case")
        case = run["cases"][args.case]
        if args.format == "study":
            return case["study"]
        return "\n".join(encode(row).decode("ascii") for row in case["records"])
    if args.format == "svg":
        from . import feeder_chart
        return feeder_chart.render(run)
    require(args.format in ("json", "markdown"), "experiment-case-required")
    if args.format == "markdown":
        parts = ["# Synthetic feeder experiments",
                 "Each comparison starts from the same baseline. The changes are independent. "
                 "The checks establish numerical agreement. They grant no operational authority."]
        for name, values in run["analyses"].items():
            parts.append("#" + RENDER[name](values))
        parts.append(f'Experiment digest `{run["experiment_sha256"]}`')
        return "\n\n".join(parts)
    summaries = {key: case["comparison_sha256"] for key, case in run["cases"].items()}
    return dict(revision="mog.lfe-experiment-review/v1", architecture=args.arch, mode="synthetic",
                authenticated=False, operational_authority=False, total_receipts=run["total_receipts"],
                settings=run["settings"], comparisons=summaries, analyses=run["analyses"],
                experiment_sha256=run["experiment_sha256"])
