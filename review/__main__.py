"""Verify a synthetic artifact from stdin, then inspect or annotate a portable case."""
import argparse
import sys

from lfe.catalog import encode, require
from . import core, lineage, readers


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("open", "read", "events", "lineage", "brief", "append"):
        p = sub.add_parser(cmd, allow_abbrev=False)
        if cmd == "open":
            p.add_argument("kind", choices=readers.INPUTS)
            p.add_argument("--expected", required=True)
            p.add_argument("--expires", type=int, help="required unless energy sources are embedded")
        else:
            p.add_argument("--head", required=True)
        if cmd not in ("events", "lineage"):
            p.add_argument("--at", type=int, required=cmd != "open", help="UTC Unix seconds, omit for open energy")
        if cmd in ("open", "append"):
            p.add_argument("--actor", required=True, help="fictional local label")
        if cmd == "append":
            p.add_argument("action", choices=(*core.ACTIONS, "withdraw"))
            p.add_argument("reason")
    options = parser.parse_args(argv)
    try:
        cmd = options.command
        raw = sys.stdin.buffer.read(readers.MAX_PACKAGE + 1)
        if cmd == "open":
            value = readers.capture(options.kind, raw, options.expected, options.at,
                                    options.expires, options.actor)
        else:
            value = readers.recover(raw, options.head)
            case = value["case"]
            if cmd == "append":
                value["case"] = core.annotate(case, options.head, options.actor, options.at,
                                               options.action, options.reason)
            if cmd in ("events", "lineage"):
                value = list((core if cmd == "events" else lineage).events(case))
            if cmd in ("brief", "read"):
                value = core.briefing(case, options.at)
                if cmd == "read":
                    value.update(graph=core.graph(case), sources=case["base"]["sources"],
                                 history=case["notes"])
        body = encode(value) + b"\n"
        require(len(body) <= readers.MAX_PACKAGE, "large-case")
        sys.stdout.buffer.write(body)
        if cmd in ("append", "open"):
            print(value["case"]["head"], file=sys.stderr)
        return 0
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError,
            OSError, StopIteration):
        print("Withheld. Check study, source revision, head, clock and review choices.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
