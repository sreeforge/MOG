"""Run, compare or replay a bounded synthetic energy study. No external services."""
import argparse
import sys

from lfe.catalog import decode, encode, require
from review.core import digest
from . import examples, feeder, model, optimization, report, study


def main(argv=None, *, native=None, ac_solver=None, installed=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for cmd in ("example", "run", "optimize", "check-ac", "replay"):
        options = commands.add_parser(cmd, allow_abbrev=False)
        if cmd == "replay":
            options.add_argument("--receipt", required=True, help="separately retained report SHA-256")
        else:
            group = options.add_mutually_exclusive_group()
            group.add_argument("--example", choices=examples.EXAMPLES)
            if cmd != "example":
                group.add_argument("--input", action="store_true", help="read a v1 request from stdin")
                options.add_argument("--expect", help="require a matching canonical request SHA-256")
                options.add_argument("--as-of", type=int, help="source evaluation time, Unix seconds")
        if cmd != "example":
            options.add_argument("--output", choices=("table", "json", "csv"), default="table")
    argv = sys.argv[1:] if argv is None else argv
    flags = [a.partition("=")[0] for a in argv if a.startswith("--")]
    args = parser.parse_args(argv or ["run"])
    try:
        require(len(flags) == len(set(flags)), "duplicate-option")
        if args.command == "example":
            data = examples.example(args.example or "home")
        elif args.command == "replay":
            data = decode(sys.stdin.buffer.read(model.MAX_REPORT + 1), model.MAX_REPORT)
            check = {optimization.REVISION: optimization.replay, feeder.NUMERICAL: feeder.replay,
                     study.REVISION: study.replay}[data["revision"]]
            data = check(data, args.receipt)
        else:
            if installed is not None:
                require(not args.example and not args.input, "cluster-input")
                request = installed
            elif args.input:
                request = decode(sys.stdin.buffer.read(model.MAX_INPUT + 1), model.MAX_INPUT)
            else:
                request = examples.example(args.example or "home")
            require(args.expect in (None, digest(request)), "different-request")
            data = study.plan(request, args.as_of)
            if args.command == "optimize":
                require(native is not None, "isolated-highs-worker-required")
                data = native(data)
            elif args.command == "check-ac":
                require(ac_solver is not None, "isolated-pgm-worker-required")
                data = feeder.verify(data, solver=ac_solver)
        fmt = getattr(args, "output", "json")
        if fmt == "json":
            body = encode(data) + b"\n"
        elif fmt == "csv":
            body = report.intervals(data).encode()
        else:
            body = (report.table(data) + "\n").encode()
        sys.stdout.buffer.write(body)
        print(digest(data), file=sys.stderr)
        return 0
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError,
            RuntimeError, ImportError, OSError):
        print("Withheld. Check inputs, receipt, source revision and numerical worker.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
