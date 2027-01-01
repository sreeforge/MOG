"""Compare two independently replayed planning cases. No ranking, network or new solver."""
import argparse
from pathlib import Path
import sys

from lfe.catalog import encode, require
from review import core, readers
from . import records, study

REVISION = "mog.energy-alternatives/v1"


def _describe(package):
    case, report = package["case"], package["artifact"]
    request = report["request"]
    feeder = report["feeder"]
    return dict(head=case["head"], result_sha256=core.digest(report),
                request_sha256=report["request_sha256"], name=request["name"],
                captured=report["as_of"], grid_mode=request["policy"]["mode"],
                objective=request["policy"]["objective"],
                status=report["status"], summary=report["selected"]["summary"],
                selected_site=report["sites"][0], assumptions=request["assumptions"],
                sources=request["sources"], maximum_extra_shed_w=report["exposure"]["maximum_additional_w"],
                feeder=None if not feeder else {k: feeder[k] for k in ("checked", "flagged", "held_connected")})


def _service(step):
    return {a["id"]: [a[k] for k in ("priority", "base_w", "cooling_w", "requested_w", "served_w")]
            for a in step["loads"]}


def compare(reference, candidate, at):
    """Only accept packages already verified by storage.read or readers.recover."""
    a, b = [records.current(p, at) for p in (reference, candidate)]
    require(all(r["revision"] == study.REVISION and r["selected"] for r in (a, b)),
            "dispatch-required")
    left, right = a["request"], b["request"]
    require(a["calendar"] == b["calendar"] and left["time"] == right["time"],
            "different-calendar")
    currency = left["policy"]["currency"]
    require(currency == right["policy"]["currency"], "different-currency")
    require(a["provenance"] == b["provenance"], "different-method")
    changed = [k for k in sorted(left.keys() | right.keys()) if left.get(k) != right.get(k)]
    rows = []
    for slot, x, y in zip(a["calendar"], a["selected"]["intervals"],
                          b["selected"]["intervals"], strict=True):
        rows.append(dict(utc_start=slot["utc_start"], utc_end=slot["utc_end"],
                         same_load_service=_service(x) == _service(y),
                         delta_w={k: y["power_w"][k] - v for k, v in x["power_w"].items()},
                         delta_cost_micro=y["cost_micro"]["net"] - x["cost_micro"]["net"]))
    s, t = a["selected"]["summary"], b["selected"]["summary"]
    delta = {k: t[k] - s[k] for k in ("peak_import_w", "peak_export_w", "thermal_wh", "emissions_g")}
    for k in ("energy_w_min", "cost_micro"):
        delta[k] = {name: t[k][name] - v for name, v in s[k].items()}
    delta["maximum_extra_shed_w"] = (b["exposure"]["maximum_additional_w"] -
                                     a["exposure"]["maximum_additional_w"])
    return dict(revision=REVISION, mode="synthetic", operational_authority=False,
                engineering_signoff=False, as_of=at, currency=currency, calendar=left["time"],
                reference=_describe(reference), candidate=_describe(candidate),
                same_load_service=all(x["same_load_service"] for x in rows),
                changed_request_sections=changed, delta=delta, intervals=rows,
                limitations=[
                    "Candidate minus reference. Costs exclude one-time connection and upgrade estimates.",
                    "Service matches only if load IDs, priority, demand, cooling and supply match each interval.",
                    "Local IDs and equal quantities do not establish that the same facilities are modeled.",
                    "Review assumptions, unmet constraints and source changes. Differences do not imply savings.",
                    "Use both complete cases, independent heads and this assessment time to reproduce the comparison."])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--reference", type=Path, required=True, help="protected reference case JSON")
    parser.add_argument("--reference-head", required=True)
    parser.add_argument("--head", required=True, help="head of the candidate case on stdin")
    parser.add_argument("--at", type=int, required=True, help="evaluation time in UTC seconds")
    parser.add_argument("--receipt", help="also require this comparison SHA-256")
    argv = sys.argv[1:] if argv is None else argv
    options = parser.parse_args(argv)
    try:
        flags = [arg.partition("=")[0] for arg in argv if arg.startswith("--")]
        require(len(flags) == len(set(flags)), "duplicate-argument")
        path = options.reference.absolute()
        require(path.resolve() == path and path.is_file(), "reference-path")
        with path.open("rb") as file:
            reference = readers.recover(file.read(readers.MAX_PACKAGE + 1), options.reference_head)
        candidate = readers.recover(sys.stdin.buffer.read(readers.MAX_PACKAGE + 1), options.head)
        result = compare(reference, candidate, options.at)
        receipt = core.digest(result)
        require(options.receipt in (receipt, None), "different-comparison")
        sys.stdout.buffer.write(encode(result) + b"\n")
        print(receipt, file=sys.stderr)
        return 0
    except (ValueError, OSError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError,
            StopIteration):
        print("Withheld. Check both planning cases, heads, calendar, currency and evidence.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
