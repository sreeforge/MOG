"""Compare invented single outages. Run with no arguments for a CPU-only study."""
import argparse
import sys

from lfe.catalog import encode, require
from . import journal, model, report


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid-options")


def choices():
    parser = Parser(prog="contingency", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for key, help_text in (
        ("run", "compute a study directly"),
        ("plan", "inspect the assumptions, screen arcs and AC inputs before running"),
        ("submit", "write a bounded request as a single event"),
        ("status", "verify a transcript prefix and show its last observed state"),
        ("execute", "run a submitted request from stdin"),
        ("retry", "rerun a stopped, incomplete or withheld attempt once"),
        ("replay", "recompute a completed transcript without invoking native code"),
        ("review", "append one local, non-authorizing response"),
    ):
        cmd = commands.add_parser(key, help=help_text, allow_abbrev=False)
        cmd.add_argument("--expect-study", help="independent snapshot SHA-256")
        if key in ("run", "submit", "plan"):
            cmd.add_argument("--compute-kw", type=int, default=1200,
                             help="central compute demand, 800 to 1600 in steps of 20")
            cmd.add_argument("--spread-kw", type=int, default=50, choices=(25, 50, 100))
            cmd.add_argument("--method", default="reference", choices=model.METHODS,
                             help="pgm execution requires the isolated solver image")
        else:
            cmd.add_argument("--head", required=key != "status",
                             help="expected last event SHA-256 retained separately")
        if key in ("run", "replay"):
            formats = ["table", "html", "json"]
            if key == "run":
                formats.append("events")
            cmd.add_argument("--format", default="table", choices=formats)
        if key == "review":
            cmd.add_argument("--result", required=True, help="result SHA-256 shown on the report")
            cmd.add_argument("--decision", required=True, choices=journal.RESPONSES)
            cmd.add_argument("--reason", required=True,
                             choices=[v for group in journal.RESPONSES.values() for v in group])
    return parser


def write(line):
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()


def main(args=None, *, solver=None):
    try:
        args = sys.argv[1:] if args is None else args
        flags = [v.partition("=")[0] for v in args if v.startswith("--")]
        require(len(flags) == len(set(flags)), "duplicate-option")
        options = choices().parse_args(args or ["run"])
        cmd = options.command
        if cmd in ("run", "submit", "plan"):
            job = journal.Journal(model.parameters(options.compute_kw, options.spread_kw,
                                                   options.method))
        else:
            job = journal.restore(sys.stdin.buffer.read(journal.MAX_BYTES + 1), options.head)

        require(options.expect_study in (None, job.study_id), "different-study")
        if cmd == "plan":
            write(encode(dict(study_sha256=job.study_id, snapshot=job.plan,
                              cases=list(model.cases(job.plan)))) + b"\n")
        elif cmd == "status":
            write(encode(job.status()) + b"\n")
        elif cmd == "review":
            job.review(options.decision, options.reason, options.result)
            write(b"".join(job.events))
        elif cmd == "submit":
            write(job.events[0])
        else:
            fmt = getattr(options, "format", "events")
            if cmd != "replay":
                for event in job.execute(retry=cmd == "retry", solver=solver):
                    if fmt == "events":
                        write(event)
            require(job.result is not None, "incomplete")
            if fmt == "json":
                write(encode(job.result) + b"\n")
            elif fmt in ("html", "table"):
                render = report.html if fmt == "html" else report.table
                write((render(job.result) + "\n").encode("utf-8"))
        return 0
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError, OSError):
        print("Withheld. Check options, checkpoint, transcript and solver. See --help.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
