"""One-shot offline runner for the MOG synthetic experiments."""

import argparse
import json
from dataclasses import replace

from examples import cells, community, study


def bounded(value):
    number = int(value)
    if not 0 <= number <= cells.LIMIT:
        raise argparse.ArgumentTypeError(f"expected 0 through {cells.LIMIT}")
    return number


def schedule(args, sharing):
    policies = tuple(community.Household(mode if sharing else "local", cutoff)
                     for mode, cutoff in zip(args.modes, args.disconnect))
    sent = [0, 0, 0]
    ring = tuple(cells.Cell(args.jobs if i == 0 else 0, args.watts[i],
                            args.energy[i], args.reserve[i], sharing)
                 for i in range(3))
    trace = []
    for second in range(args.ticks + 1):
        # A disconnected home still executes its own queue within its reserve.
        ring = tuple(replace(cell, sharing=policy.state(second) == "shared")
                     for cell, policy in zip(ring, policies))
        queues = [cell.jobs for cell in ring]
        if args.trace:
            trace.append(queues)
        if not any(queues):
            status = "complete"
            break
        if second == args.ticks:
            status = "tick limit"
            break
        following = cells.tick(ring)
        if following == ring:
            status = "stalled"
            break
        sent = [total + moved for total, moved in zip(sent, community.edge_counts(ring))]
        ring = following

    used = [start - cell.joules for start, cell in zip(args.energy, ring)]
    result = dict(sharing=sharing, status=status, seconds=second,
                  completed=[n // cells.COST for n in used],
                  queued=queues, modeled_joules=sum(used))
    result["community"] = community.snapshot(ring, policies, second, sent, used)
    if args.trace:
        result["queue_history"] = trace
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=bounded, default=12, help="initial jobs on A")
    for name, default, help_text in [
        ("watts", 10, "power caps in W"),
        ("energy", 200, "initial energy in J"),
        ("reserve", 50, "protected energy in J"),
    ]:
        parser.add_argument("--" + name, type=bounded, nargs=3, metavar=("A", "B", "C"),
                            default=[default] * 3, help=help_text)
    parser.add_argument("--modes", nargs=3, choices=community.MODES,
                        default=["shared"] * 3, help="synthetic participation for A, B, C")
    parser.add_argument("--disconnect", nargs=3, type=bounded, default=[0] * 3,
                        help="go offline after N ticks for A, B, C (0 disables)")
    parser.add_argument("--ticks", type=int, default=120, help="maximum simulated seconds (1-1000)")
    parser.add_argument("--trace", action="store_true", help="include queue history from tick zero")
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    args = parser.parse_args(argv)
    if max(args.disconnect) > 1000:
        parser.error("disconnect tick must be at most 1000")
    if not 1 <= args.ticks <= 1000:
        parser.error("--ticks must be between 1 and 1000")

    runs = [schedule(args, shared) for shared in (False, True)]
    receipts = study.simulate()
    if args.json:
        print(json.dumps(dict(simulation=True, schedules=runs, study=receipts), indent=2))
    else:
        print("MOG | Offline simulation | Cells A, B, C")
        for run in runs:
            mode = "Community scenario" if run["sharing"] else "Local baseline"
            print(f"\n{mode} | {run['status']} | {run['seconds']} simulated seconds")
            print(f"  Completed {run['completed']}   Queued {run['queued']}   "
                  f"Modeled energy {run['modeled_joules']} J")
            if run["sharing"]:
                for home in run["community"]["nodes"]:
                    print(f"  Home {home['home']} · {home['mode']} · sent {home['sent']} · "
                          f"received {home['received']} · {home['remaining_j']} J remaining")
            for second, queues in enumerate(run.get("queue_history", [])):
                print(f"  t={second:4d}  queued {queues}")
        print(f"\nIndependent synthetic study | {receipts['unique']} cases verified")
        print(f"  Recovered {receipts['recovered']}   Duplicates {receipts['duplicates']}")
        print(f"  SHA-256 {receipts['sha256']}")
    return 0 if all(run["status"] == "complete" for run in runs) else 2


if __name__ == "__main__":
    raise SystemExit(main())
