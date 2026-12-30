"""Convert one synthetic LF Energy file offline. Read JSON on stdin unless using a built-in case."""
import argparse
import sys

from capacity import study
from . import ADAPTERS, MAX_BYTES, catalog, convert


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="adapter", required=True)
    commands.add_parser("list", help="print the available file formats")
    for name, adapter in ADAPTERS.items():
        cmd = commands.add_parser(name, help=f"{adapter.input_format} to {adapter.output_format}")
        if adapter.choices:
            cmd.add_argument("choice", choices=adapter.choices)
    args = parser.parse_args()
    if args.adapter == "list":
        sys.stdout.buffer.write(study.encoded(catalog()) + b"\n")
        return 0

    try:
        raw = None
        if ADAPTERS[args.adapter].input_format != "built-in":
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        result = convert(args.adapter, raw, getattr(args, "choice", None))
    except (study.Invalid, OSError) as exc:
        print("Withheld", exc if isinstance(exc, study.Invalid) else "read-failed", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
