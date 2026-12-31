"""Create offline market calendars and reconcile a synthetic hour of LF Energy readings."""
import argparse
from pathlib import Path
import sqlite3
import sys

from lfe import events, evidence, study
from lfe.catalog import decode, encode, require

from . import book, clock, review


# Illustrative delivery conventions only. Always supply the scenario date.
EXAMPLES = {
    "us-east": ("US", "America/New_York", 5, "USD", "nodal"),
    "continental-europe": ("DE", "Europe/Berlin", 15, "EUR", "zonal"),
    "great-britain": ("GB-GBN", "Europe/London", 30, "GBP", "single-price"),
    "northern-ireland": ("GB-NIR", "Europe/London", 30, "GBP", "zonal"),
    "india": ("IN", "Asia/Kolkata", 15, "INR", "zonal"),
    "southern-africa": ("ZA", "Africa/Johannesburg", 60, "XTS", "zonal"),
    "oman": ("OM", "Asia/Muscat", 30, "OMR", "single-price"),
    "brazil": ("BR", "America/Sao_Paulo", 60, "BRL", "zonal"),
    "eastern-australia": ("AU", "UTC+10:00", 5, "AUD", "zonal"),
}


class Parser(argparse.ArgumentParser):
    def __init__(self, **options):
        super().__init__(allow_abbrev=False, **options)

    def error(self, message):
        raise ValueError("invalid-market-arguments")


def arguments(argv):
    root = Parser(description=__doc__)
    commands = root.add_subparsers(dest="action", required=True)
    commands.add_parser("zones", help="list local clock names").add_argument("--area")
    commands.add_parser("review", help="show human review prompts").add_argument("--area", required=True)
    commands.add_parser("examples", help="list synthetic delivery examples")
    for name in ("calendar", "template"):
        cmd = commands.add_parser(name)
        group = cmd.add_mutually_exclusive_group(required=True)
        group.add_argument("--example", choices=sorted(EXAMPLES))
        group.add_argument("--area")
        cmd.add_argument("--zone")
        cmd.add_argument("--day", required=True)
        cmd.add_argument("--minutes", type=int, choices=clock.STEPS)
        cmd.add_argument("--start-local", default="00:00")
        if name == "template":
            cmd.add_argument("--first-period", type=int, default=1)
            cmd.add_argument("--layout", choices=book.LAYOUTS)
            cmd.add_argument("--currency")
    for name in ("reconcile", "verify"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--book", required=True, type=Path)
        group = cmd.add_mutually_exclusive_group(required=True)
        group.add_argument("--study", type=Path, help="read its complete receipt stream on stdin")
        group.add_argument("--database", type=Path, help="read an existing local outbox event")
        cmd.add_argument("--event")
        if name == "verify":
            cmd.add_argument("--report", required=True, type=Path)
    return root.parse_args(argv)


def example(name):
    area, zone, step, currency, layout = EXAMPLES[name]
    return dict(area=area, zone=zone, interval_minutes=step, currency=currency, layout=layout)


def document(path, limit):
    with path.open("rb") as stream:
        return decode(stream.read(limit + 1), limit)


def run(args, stream):
    if args.action == "zones":
        return clock.directory(args.area)
    if args.action == "review":
        return review.review(args.area)
    if args.action == "examples":
        return dict(mode="synthetic", operational_authority=False,
                    examples={key: example(key) for key in sorted(EXAMPLES)})
    if args.action in ("calendar", "template"):
        if args.example is not None:
            require(args.zone is None and args.minutes is None and getattr(args, "currency", None) is None
                    and getattr(args, "layout", None) is None, "conflicting-example-options")
            values = example(args.example)
        else:
            require(args.zone is not None and args.minutes is not None, "zone-and-minutes-required")
            values = dict(area=args.area, zone=args.zone, interval_minutes=args.minutes)
            if args.action == "template":
                if args.currency is not None:
                    values["currency"] = args.currency
                if args.layout is not None:
                    values["layout"] = args.layout
        if args.action == "calendar":
            return clock.calendar(values["area"], values["zone"], args.day,
                                  values["interval_minutes"], args.start_local)
        return book.template(**values, day=args.day, start_local=args.start_local, first_period=args.first_period)
    require((args.database is None) == (args.event is None), "database-event-pair-required")
    plan = document(args.book, 32768)
    if args.database is not None:
        with events.local(args.database, existing=True) as journal:
            result = book.from_journal(plan, journal, args.event)
    else:
        result = book.reconcile(plan, study.read_study(args.study), evidence.read_records(stream))
    if args.action == "verify":
        return book.verify(result, document(args.report, 65536))
    return result


def main(argv=None):
    try:
        answer = run(arguments(argv), sys.stdin.buffer)
        print(encode(answer).decode("ascii"))
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, OverflowError) as exc:
        text = str(exc) if type(exc) is ValueError else ""
        code = text if text.isascii() and text.replace("-", "").isalnum() and len(text) <= 80 else "invalid-input"
        print(encode(dict(status="withheld", error=code)).decode("ascii"), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
