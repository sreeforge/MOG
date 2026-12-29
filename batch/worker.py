"""Single-process synthetic study. Only the two built-in cases can run."""
import hashlib
import json
import re
import sys
import uuid
from datetime import datetime, timezone

SCHEMA = "mog.screen-log/v1"
POLICY = "fixed-hour/v1"
LINKS = {
    "inlet": ("supply", "junction"),
    "east": ("junction", "east"),
    "spur": ("junction", "south"),
    "west": ("south", "west"),
}
CASES = {
    "day": {"demand_kw": {"east": 18, "south": 12, "west": 10}, "local_kw": 14},
    "dusk": {"demand_kw": {"east": 22, "south": 16, "west": 12}, "local_kw": 6},
}


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def inputs(case):
    return dict(mode="synthetic", case=case, links=LINKS, external_kw=36,
                duration_minutes=60, local_bus="south", local_island_supply_assumed=True,
                **CASES[case])


def balance(model, omitted):
    """Walk the remaining components and account for available power within each."""
    neighbors = {}
    for key, (left, right) in model["links"].items():
        neighbors.setdefault(left, set())
        neighbors.setdefault(right, set())
        if key != omitted:
            neighbors[left].add(right)
            neighbors[right].add(left)

    remaining = set(neighbors)
    gap = without_path = 0
    while remaining:
        group = set()
        stack = [min(remaining)]
        while stack:
            node = stack.pop()
            if node not in group:
                group.add(node)
                stack.extend(neighbors[node] - group)
        remaining -= group
        demand = sum(model["demand_kw"].get(node, 0) for node in group)
        available = model["local_kw"] if model["local_bus"] in group else 0
        if "supply" in group:
            available += model["external_kw"]
        else:
            without_path += demand
        gap += max(0, demand - available)

    total = sum(model["demand_kw"].values())
    return dict(omitted=omitted, demand_kw=total, served_kw=total - gap,
                shortfall_kw=gap, demand_without_external_path_kw=without_path)


def screen(model):
    base = balance(model, None)
    rows = []
    for edge in sorted(model["links"]):
        row = balance(model, edge)
        row["added_shortfall_kw"] = row["shortfall_kw"] - base["shortfall_kw"]
        rows.append(row)
    rows.sort(key=lambda row: (-row["added_shortfall_kw"], row["omitted"]))
    return dict(schema="mog.synthetic-screen/v1", mode="synthetic", case=model["case"],
                duration_minutes=model["duration_minutes"], baseline=base, trials=rows,
                telemetry=False, solver_run=False, operational_authority=False)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def event(run_id, seq, timestamp, previous, outcome, subject, input_hash, output_hash):
    return dict(kind="audit", schema=SCHEMA, policy=POLICY, run_id=run_id, sequence=seq,
                time_utc=timestamp, previous_sha256=previous, outcome=outcome, case=subject,
                input_sha256=input_hash, result_sha256=output_hash, mode="synthetic")


def emit(row):
    sys.stdout.buffer.write(encode(row) + b"\n")
    sys.stdout.buffer.flush()


def execute(args, write=emit):
    """Emit an allowlisted decision and a terminal receipt before releasing any result."""
    run_id = uuid.uuid4().hex
    if len(args) != 1 or args[0] not in CASES:
        write(event(run_id, 1, utc(), None, "denied", None, None, None))
        return 2
    case = args[0]
    model = inputs(case)
    pin = digest(model)
    first = event(run_id, 1, utc(), None, "accepted", case, pin, None)
    write(first)
    try:
        result = screen(model)
        result_hash = digest(result)
    except Exception:
        write(event(run_id, 2, utc(), digest(first), "failed", case, pin, None))
        return 3
    write(event(run_id, 2, utc(), digest(first), "computed", case, pin, result_hash))
    write(dict(kind="result", run_id=run_id, result=result))
    return 0


def verify(case, raw):
    """Check the exact original NDJSON stream against a fresh, pinned-case replay."""
    if case not in CASES or len(raw) > 16384 or raw.count(b"\n") != 3 or not raw.endswith(b"\n"):
        return False
    try:
        head, end, report = (json.loads(line.decode("utf-8")) for line in raw[:-1].split(b"\n"))
        run = head["run_id"]
        if not re.fullmatch("[0-9a-f]{32}", run):
            return False
        times = [datetime.fromisoformat(row["time_utc"]) for row in (head, end)]
        if any(t.tzinfo != timezone.utc for t in times) or times[0] > times[1]:
            return False
        model = inputs(case)
        result = screen(model)
        start = event(run, 1, times[0].isoformat(timespec="microseconds"), None,
                      "accepted", case, digest(model), None)
        finish = event(run, 2, times[1].isoformat(timespec="microseconds"), digest(start),
                       "computed", case, digest(model), digest(result))
        expected = [start, finish, dict(kind="result", run_id=run, result=result)]
        return raw == b"".join(encode(row) + b"\n" for row in expected)
    except (TypeError, ValueError, KeyError, RecursionError, OverflowError):
        return False


def main(args):
    if args[:1] == ["verify"]:
        passed = len(args) == 2 and verify(args[1], sys.stdin.buffer.read(16385))
        emit(dict(kind="verification", outcome="matched" if passed else "withheld"))
        return 0 if passed else 2
    return execute(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
