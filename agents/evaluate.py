"""Reproduce a held-out synthetic evaluation, with explicit denominators."""
from collections import Counter
from itertools import product

from lfe import study
from lfe.catalog import HEX, decode, encode, require, sha
from . import context, decision, model, screen


# Each offset lies strictly between or beyond the training values.
OFFSETS = (-55, -25, -10, 25)
CASES = tuple(product(("shared", "east-only"), (115, 120, 130), OFFSETS, OFFSETS, OFFSETS))


def trial(index):
    require(type(index) is int and 1 <= index <= len(CASES), "invalid-trial")
    profile, rating, a, b, d = CASES[index - 1]
    doc = study.template(["cds-customer-data", "power-grid-model", "trolie"])
    doc["parameters"].update(limit_a=rating, readings_kwh=[480 + a, 480 + b, 480, 480 + d])
    return context._project(study.check_study(doc), None, profile, 0)


def trials():
    for index in range(1, len(CASES) + 1):
        yield trial(index)


def grade(rows, pair, missing):
    if pair is None:
        return missing
    proposal = rows[screen.PAIRS.index(pair)]
    if proposal["vetoes"]:
        return "vetoed"
    return "matched" if proposal == screen.best(rows) else "feasible_other"


def score(stream, host, inventory):
    """Score one untrusted external planner on the fixed suite. Gaps stay in the denominator."""
    require(host in decision.HOSTS and decision.inventory_key(inventory), "specify-host-and-inventory")
    submitted = {}
    for _ in CASES:
        raw = stream.readline(4097)
        if not raw:
            break
        item = decode(raw, 4096)
        require(type(item) is dict and item.get("via") == host
                and item.get("inventory_sha256") == inventory, "inventory-mismatch")
        key = item.get("context_sha256")
        require(type(key) is str and HEX.fullmatch(key) and key not in submitted, "repeated-or-invalid-key")
        submitted[key] = item
    require(submitted and not stream.read(1), "invalid-submission-size")
    outcomes = Counter(unanswered=0, matched=0, feasible_other=0, vetoed=0)
    viable = outcomes.copy()
    results = []
    for n, frame in enumerate(trials(), 1):
        key = frame.context()["context_sha256"]
        item = submitted.pop(key, None)
        pair = decision.validate(frame, [item]) if item else None
        rows = screen.compare(frame)
        outcome = grade(rows, pair, "unanswered")
        outcomes[outcome] += 1
        feasible = screen.best(rows) is not None
        if feasible:
            viable[outcome] += 1
        results.append(dict(trial=n, context_sha256=key, slots=pair, outcome=outcome,
                            feasible_pair_exists=feasible))
    require(not submitted, "unknown-context")
    data = dict(revision="mog.shift-score/v1", **decision.MODES, host=host, inventory_sha256=inventory,
                held_out=len(results), answered=len(results) - outcomes["unanswered"],
                outcomes=outcomes, with_feasible_pair=sum(viable.values()), feasible_cases=viable,
                results=results)
    return dict(data, score_sha256=sha(encode(data)))


def paired(left, right, *, left_host, left_inventory, right_host, right_inventory):
    """Compare raw planner submissions, including gaps and agreements that fail.

    The two inputs are scored independently. Do not accept precomputed outcomes
    or discard a trial just because one participant did not answer.
    """
    first = score(left, left_host, left_inventory)
    second = score(right, right_host, right_inventory)

    def counts():
        return dict(cases=0, both_answered=0, same_pair=0, same_veto=0,
                    outcomes={k: dict.fromkeys(second["outcomes"], 0) for k in first["outcomes"]})

    overall, viable = counts(), counts()
    avoidable = []
    for a, b in zip(first["results"], second["results"], strict=True):
        require(a["context_sha256"] == b["context_sha256"], "trial-mismatch")
        answered = a["slots"] is not None and b["slots"] is not None
        agree = answered and a["slots"] == b["slots"]
        veto = agree and a["outcome"] == "vetoed"
        for summary in ((overall, viable) if a["feasible_pair_exists"] else (overall,)):
            summary["cases"] += 1
            summary["both_answered"] += int(answered)
            summary["same_pair"] += int(agree)
            summary["same_veto"] += int(veto)
            summary["outcomes"][a["outcome"]][b["outcome"]] += 1
        if veto and a["feasible_pair_exists"]:
            avoidable.append(a["trial"])

    def identity(result):
        return {key: result[key] for key in ("host", "inventory_sha256", "score_sha256")}

    data = dict(revision="mog.shift-comparison/v1", **decision.MODES,
                left=identity(first), right=identity(second), overall=overall, feasible_cases=viable,
                avoidable_veto_trials=avoidable)
    return dict(data, comparison_sha256=sha(encode(data)))


def benchmark():
    """An oracle for this discrete problem only. No inference over field outcomes."""
    by_profile = {}
    predictions = []
    for frame in trials():
        rows = screen.compare(frame)
        oracle = screen.best(rows)
        summary = by_profile.setdefault(frame.profile, {
            "cases": 0, "with_feasible_pair": 0, "revisions": 0, "outcomes": {},
            "feasible_cases": {}, "agreement": {"same_pair": 0, "same_veto": 0,
                                               "same_veto_when_feasible": 0, "same_abstention": 0}
        })
        summary["cases"] += 1
        summary["with_feasible_pair"] += int(oracle is not None)
        entry = dict(input_sha256=frame.context()["context_sha256"], reference=oracle)
        for advisor in (*model.CLASSIFIERS, "unchanged", "coincident", "retry"):
            pair, trace = decision.advise(frame, advisor, rows=rows)
            summary["revisions"] += int("initial_slots" in trace)
            outcome = grade(rows, pair, "abstained")
            counts = summary["outcomes"].setdefault(advisor, Counter(abstained=0, matched=0,
                                                                      feasible_other=0, vetoed=0))
            counts[outcome] += 1
            if oracle is not None:
                viable = summary["feasible_cases"].setdefault(advisor, Counter(
                    abstained=0, matched=0, feasible_other=0, vetoed=0))
                viable[outcome] += 1
            entry[advisor] = [pair, outcome]
        if entry["neighbor"][0] == entry["tree"][0]:
            agreement = summary["agreement"]
            if entry["tree"][0] is None:
                agreement["same_abstention"] += 1
            else:
                agreement["same_pair"] += 1
                if entry["tree"][1] == "vetoed":
                    agreement["same_veto"] += 1
                    agreement["same_veto_when_feasible"] += int(oracle is not None)
        predictions.append(entry)
    return dict(revision="mog.shift-evaluation/v1", **decision.MODES, profiles=by_profile,
                held_out=len(predictions), models=[model.manifest(name) for name in model.CLASSIFIERS],
                predictions_sha256=sha(encode(predictions)))
