"""Offline CLI by default. The explicit web command is a loopback-only synthetic lab."""
import argparse
import os
from pathlib import Path
import sys

from . import study


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("study")
    run.add_argument("case", choices=study.SCENARIOS)
    run.add_argument("--district-kw", type=int)
    run.add_argument("--reserve-kwh", type=int)
    lab = sub.add_parser("web")
    lab.add_argument("--database", required=True, type=Path)
    lab.add_argument("--planning", action="store_true", help="include energy planning (full checkout)")
    args = parser.parse_args()
    if args.action == "study":
        req = study.defaults(args.case)
        for field in ("district_kw", "reserve_kwh"):
            if getattr(args, field) is not None:
                req[field] = getattr(args, field)
        try:
            sys.stdout.buffer.write(study.encoded(study.calculate(req)) + b"\n")
        except study.Invalid as exc:
            print("Withheld", exc, file=sys.stderr)
            return 2
        return 0

    import sqlite3
    from wsgiref.simple_server import make_server, WSGIRequestHandler
    from .api import Application, LOCAL
    if args.planning:
        try:
            from energy.api import Application
        except ModuleNotFoundError:
            parser.error("planning requires a complete MOG source checkout")

    class LocalHandler(WSGIRequestHandler):
        def log_message(self, *args):
            # Do not log URLs, cookies or submitted data.
            pass

    def local(env, respond):
        env["REMOTE_USER"] = "lab"
        return app(env, respond)

    os.umask(0o077)
    if args.database.is_symlink():
        parser.error("choose a dedicated local database path")
    try:
        app = Application(args.database, LOCAL, {"lab": ("demo", "analyst")})
    except (ValueError, sqlite3.Error, OSError):
        parser.error("check the dedicated private directory, database permissions and schema")
    with make_server("127.0.0.1", 8741, local, handler_class=LocalHandler) as server:
        print("Single-user synthetic lab only", LOCAL, flush=True)
        server.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
