"""Offline comparison of private MOG API trials. This command cannot operate a service."""
import argparse
from pathlib import Path
import sys
import time

from lfe.catalog import decode, encode, require
from . import comparison, local, settings, trials

LIMIT = 256 * 1024


def private_file(path, limit=LIMIT):
    file = path.absolute()
    local.private(file.parent)
    require(local.owned(file).st_size <= limit, "file-size")
    with file.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, "file-size")
    return data


def assemble(opts):
    policy = decode(sys.stdin.buffer.read(4097), 4096)
    record = dict(revision=comparison.REVISION, basis="supplied", policy=policy)
    for side in comparison.SIDES:
        lines = private_file(getattr(opts, side)).splitlines()
        require(1 <= len(lines) <= trials.MAX_SAMPLES + 1, "trial-length")
        record[side] = dict(profile=decode(lines[0], 4096),
                            workload_sha256=getattr(opts, side + "_workload"),
                            samples=[decode(line, 2048) for line in lines[1:]])
    if opts.nodes is not None:
        from lfe.observed import MAX_CAPTURE
        from . import placement

        profile = record["candidate"]["profile"]
        size = comparison.validate_profile(profile)
        nodes = decode(private_file(opts.nodes, MAX_CAPTURE), MAX_CAPTURE)
        record["nodes"] = placement.project(nodes, profile, size)
    record["as_of_ms"] = time.time_ns() // 1_000_000
    require(len(encode(record)) < LIMIT, "record-size")
    comparison.evaluate(record)
    return record


def summary(report):
    size = report["candidate_size"]
    lines = [f"Private service comparison  |  {report['basis']}  |  {report['outcome']}",
             "Synthetic only. No authenticated evidence, release or operational authority.",
             f"Replay time  {report['as_of_ms']} ms since Unix epoch",
             f"Target  {size['target']} / {size['backend']} / mesh {size['mesh']}",
             f"Database budget  {size['database_scope']}   Maintenance required  {size['maintenance_required']}"]
    for key in ("steady", "rollout", "budget"):
        phase = size[key]
        limits = phase["limits"]
        lines.append(f"{key:10} {phase['api_instances']} API   "
                     f"{limits['cpu_m']} mCPU   {limits['memory_mib']} MiB limits")
    placement = report["placement"]
    if placement:
        lines.append(f"Whole Pods  {placement['covered_pods']} of {placement['planned_pods']} "
                     f"before occupancy   {placement['whole_pods']}")
        lines.append(f"Capable hosts  {placement['capable_hosts']} of {placement['nodes']}   "
                     f"Required  {placement['required_hosts']}")
    slack = report["budget_remaining"]
    lines.append(f"Remaining  {slack['cpu_m']} mCPU   {slack['memory_mib']} MiB")
    for side, window in report["windows"].items():
        totals = window["totals"]
        if totals is None:
            lines.append(f"{side:10} no usable interval")
        else:
            bound = totals["p95_upper_ms"]
            latency = f"at most {bound} ms" if bound is not None else "no finite bound"
            lines.append(f"{side:10} {totals['successes']}/{totals['requests']} successes in "
                         f"{window['span_ms']} ms   p95 {latency}")
    rate = report["rate_change_bp"]
    if rate is not None:
        lines.append(f"Successful response rate change  {rate / 100:+.2f}%")
    for key in ("holds", "missing"):
        if report[key]:
            lines.append(f"{key.capitalize()}  " + ", ".join(report[key]))
    lines.extend("- " + note for note in report["next_checks"])
    lines.append("Report SHA-256  " + report["report_sha256"])
    return "\n".join(lines)


def parser():
    from .examples import CASES

    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = root.add_subparsers(dest="action", required=True)

    def command(name):
        return actions.add_parser(name, allow_abbrev=False)

    command("policy")
    demo = command("example")
    demo.add_argument("--case", choices=CASES, default=CASES[0])
    window = command("window")
    window.add_argument("--settings-sha256", required=True)
    window.add_argument("--code-sha256", required=True)
    window.add_argument("--storage", choices=trials.STORAGE, required=True)
    window.add_argument("--min-successes", type=int, required=True)
    window.add_argument("--max-p95-ms", type=int, required=True)
    window.add_argument("--as-of-ms", type=int, help="explicit historical replay time")
    capture = command("assemble")
    capture.add_argument("--nodes", type=Path, help="private saved Kubernetes candidate NodeList")
    for side in comparison.SIDES:
        capture.add_argument("--" + side, type=Path, required=True,
                             help="one profile followed by one aggregate sample per line")
        capture.add_argument("--" + side + "-workload", required=True,
                             help="digest of the operator's workload recipe")
    review = command("review")
    view = review.add_mutually_exclusive_group()
    view.add_argument("--text", action="store_true")
    view.add_argument("--html", action="store_true", help="offline human review, no scripts")
    review.add_argument("--expect", help="independent report digest")
    tool = command("mcp")
    tool.add_argument("--record", type=Path, required=True)
    tool.add_argument("--expect", required=True, help="independent report digest")
    return root


def main(argv=None):
    from . import examples

    argv = sys.argv[1:] if argv is None else argv
    opts = parser().parse_args(argv)
    try:
        settings.unique_flags(argv)
        if opts.action == "example":
            result = examples.example(opts.case)
        elif opts.action == "policy":
            result = examples.POLICY
        elif opts.action == "window":
            raw = sys.stdin.buffer.read(LIMIT + 1)
            require(len(raw) <= LIMIT and len(raw.splitlines()) <= trials.MAX_SAMPLES, "window-size")
            now = time.time_ns() // 1_000_000 if opts.as_of_ms is None else opts.as_of_ms
            result = trials.inspect([decode(line, 2048) for line in raw.splitlines()],
                                    settings_sha256=opts.settings_sha256, code_sha256=opts.code_sha256,
                                    storage=opts.storage, as_of_ms=now, min_successes=opts.min_successes,
                                    max_p95_ms=opts.max_p95_ms)
        elif opts.action == "assemble":
            result = assemble(opts)
        else:
            tools = opts.action == "mcp"
            raw = private_file(opts.record) if tools else sys.stdin.buffer.read(LIMIT + 1)
            result = comparison.evaluate(decode(raw, LIMIT))
            require(opts.expect is None or opts.expect == result["report_sha256"], "different-report")
            if tools:
                from agents import mcp
                from .service_tools import Session

                return mcp.serve(Session(result), sys.stdin.buffer, sys.stdout.buffer)
            if opts.html:
                from .brief import render

                sys.stdout.buffer.write(render(result).encode("utf-8"))
                return 0
            if opts.text:
                print(summary(result))
                return 0
        sys.stdout.buffer.write(encode(result) + b"\n")
        return 0
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        print("Withheld. Check profiles, sample format, limits, file permissions and digest.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
