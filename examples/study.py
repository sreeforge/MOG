"""Offline receipt reconciliation exercise. No network or equipment access."""

import hashlib
import json

CASES = 100 * 10


def trial(case):
    """Integer fixture only. This is not a power flow solver."""
    profile, outage = divmod(case, 10)
    return (profile + 1) * (outage + 1)


def collect(receipts):
    results = {}
    duplicates = 0
    for case, value in receipts:
        if type(case) is not int or not 0 <= case < CASES or type(value) is not int:
            raise ValueError("invalid receipt")
        if case in results:
            if results[case] != value:
                raise ValueError("conflicting result")
            duplicates += 1
        else:
            results[case] = value
    return results, duplicates


def verify(results):
    reference = {i: trial(i) for i in range(CASES)}
    if results != reference:
        raise ValueError("incomplete or incorrect study")
    payload = json.dumps([results[i] for i in range(CASES)], separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def simulate(stop_after=40):
    if type(stop_after) is not int or stop_after < 0:
        raise ValueError("invalid stop point")
    receipts = []
    for worker in range(3):
        assignments = range(worker, CASES, 3)
        if worker:
            assignments = assignments[:stop_after]
        receipts.extend((case, trial(case)) for case in assignments)
    partial, _ = collect(receipts)
    missing = sorted(set(range(CASES)) - partial.keys())
    # Worker zero still has the entire synthetic input.
    receipts.extend((case, trial(case)) for case in missing)
    receipts.append(receipts[0])
    results, duplicates = collect(receipts)
    return dict(unique=len(results), recovered=len(missing),
                duplicates=duplicates, sha256=verify(results))


if __name__ == "__main__":
    print(json.dumps(simulate(), indent=2))
