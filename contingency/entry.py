"""Linux image only. Check the worker boundary before enabling the optional solver."""
import sys


def start(args):
    from lfe.worker import architecture, check, preflight

    cluster = args[:1] == ["--cluster-study"]
    try:
        check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode,
              "isolated-python-required")
        preflight(cluster=cluster)
        if cluster:
            check(args[1:6] == [architecture(), "run", "--format", "events", "--expect-study"],
                  "unexpected-job")
            args = args[2:]
    except (OSError, ValueError, KeyError, AttributeError):
        print("Withheld. Worker isolation or platform check failed.", file=sys.stderr)
        return 3
    sys.path.append("/opt/lfe/python")
    from contingency.__main__ import main
    from contingency.native import solve
    return main(args, solver=solve)


if __name__ == "__main__":
    sys.path.insert(0, "/opt/mog")
    raise SystemExit(start(sys.argv[1:]))
