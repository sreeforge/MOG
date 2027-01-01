"""Finite Linux worker. No listeners, package installer, model loader or registry client."""
from pathlib import Path
import sys

ENGINES = ("planner", "highs", "pgm")
COMMAND = {"planner": "run", "highs": "optimize", "pgm": "check-ac"}
PLAN = "/var/run/mog-plan/request.json"


def cluster_input(args, arch, engine):
    from lfe.catalog import HEX, decode, encode, require, sha
    from energy import model
    require(len(args) in (4, 5) and args[:3] == ["--cluster-study", arch, engine]
            and HEX.fullmatch(args[3]), "cluster-command")
    expected = args[3]
    if engine == "pgm":
        from contingency import continuity
        if sha(encode(continuity.scenario("pgm"))) == expected:
            require(len(args) == 4, "fixed-loop-clock")
            return ["loop", "--pgm"], None
    with open(PLAN, "rb") as stream:
        raw = stream.read(model.MAX_INPUT + 1)
    require(sha(raw) == expected, "different-request")
    request = decode(raw, model.MAX_INPUT)
    require(encode(request) == raw, "noncanonical-request")
    model.validate(request)
    command = [COMMAND[engine], "--expect", expected, "--output", "json"]
    if len(args) == 5:
        from review.core import instant
        require(len(args[4]) <= 10 and str(instant(int(args[4]))) == args[4], "cluster-clock")
        command += ["--as-of", args[4]]
    return command, request


def start(args):
    from lfe.worker import architecture, check, preflight
    from lfe.catalog import decode
    cluster = args[:1] == ["--cluster-study"]
    try:
        check(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode,
              "isolated-python-required")
        preflight(cluster=cluster)
        info = decode(Path("/opt/mog/engine.json").read_bytes(), 256)
        engine = info["engine"]
        check(engine in ENGINES and info == dict(engine=engine, arch=architecture()), "wrong-engine")
        installed = None
        if cluster:
            args, installed = cluster_input(args, architecture(), engine)
        if engine != "planner":
            sys.path.append("/opt/lfe/python")
        if args[:1] == ["loop"]:
            from contingency import continuity
            check("--pgm" not in args or engine == "pgm", "engine-required")
            return continuity.main(args[1:])
        if args[:1] == ["outage"]:
            from contingency import __main__, native
            return __main__.main(args[1:], solver=native.solve if engine == "pgm" else None)
        from contingency import native
        from energy import __main__, optimization
        return __main__.main(args, installed=installed,
                             ac_solver=native.solve if engine == "pgm" else None,
                             native=optimization.solve if engine == "highs" else None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        print("Withheld. Check worker isolation, engine and mounted inputs.", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.path.insert(0, "/opt/mog")
    raise SystemExit(start(sys.argv[1:]))
