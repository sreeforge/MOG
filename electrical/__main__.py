"""Emit built-in Power Grid Model inputs, analytic references or a checked native run."""
import argparse
import sys

from .radial import CASES, Withheld, benchmark, encode, pgm_input


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("input").add_argument("case", choices=CASES)
    sub.add_parser("reference")
    sub.add_parser("native")
    args = parser.parse_args()
    if args.command == "input":
        reply = pgm_input(args.case)
    elif args.command == "reference":
        reply = benchmark()
    else:
        from .native import PINS, qualify
        try:
            reply = qualify()
        except Withheld as exc:
            print(encode({"status": "withheld", "mode": "synthetic", "reason": str(exc),
                          "required": PINS, "native_import_verified": False,
                          "operational_authority": False}))
            return 2
    print(encode(reply))
    return 0


if __name__ == "__main__":
    sys.exit(main())
