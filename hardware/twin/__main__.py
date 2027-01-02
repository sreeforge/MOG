"""Offline facility replay. Operator identity in local files is always unverified."""
import argparse
import sys

from lfe.catalog import decode, encode, require
from .. import workflow
from . import MAX_BYTES, connectors, examples, model, spatial, tiles, trace


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("example").add_argument("site", choices=tuple(examples.SITES))
    for name in ("replay", "map", "points", "hardware", "mapping", "incorporate", "readers", "act", "trace", "tiles"):
        commands.add_parser(name)
    args = parser.parse_args(argv)
    try:
        if args.command == "example":
            value = examples.example(args.site)
        elif args.command == "readers":
            value = connectors.directory()
        else:
            data = decode(sys.stdin.buffer.read(MAX_BYTES+1), MAX_BYTES)
            if args.command == "mapping":
                value = connectors.bind(data, workflow.OFFLINE_ACTOR)
            elif args.command == "incorporate":
                value = connectors.incorporate(data, workflow.OFFLINE_ACTOR)
            elif args.command == "act":
                from ..values import fields
                fields(data, "record before key action", "exercise-fields")
                f = model.restore(data["record"])
                f.append(data["before"], data["key"], data["action"])
                value = f.view()
            else:
                f = model.restore(data)
                if args.command == "tiles":
                    require(not sys.stdout.isatty(), "output-file-required")
                    sys.stdout.buffer.write(tiles.package(f))
                    return 0
                if args.command == "trace":
                    sys.stdout.buffer.write(trace.export(f)["text"].encode("ascii"))
                    return 0
                if args.command in ("map", "points"):
                    value = spatial.features(f.site, f.doc["survey"], links=args.command == "map")
                    require(value is not None, "origin-required")
                elif args.command == "hardware":
                    value = f.hardware.record()
                else:
                    value = f.view()
        sys.stdout.buffer.write(encode(value) + b"\n")
        return 0
    except (ValueError, OSError):
        print("Withheld. Check schema, mappings and record head.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
