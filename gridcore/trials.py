"""Replay a bounded sequence of aggregate private-service probes from one process."""
import re

from lfe.catalog import HEX, encode, require, sha
from . import http, local, metrics, server

MIN_SPAN_MS = 10_000
MAX_SPAN_MS = 600_000
MAX_GAP_MS = 30_000
MAX_AGE_MS = 1_800_000
MAX_SAMPLES = 64
STORAGE = ("sqlite", "postgres-single", "postgres-synchronous")
COUNTERS = tuple(name for name, _ in metrics.COUNTERS) + ("duration_ms",)
HOLDS = ("starting", "storage", "draining", "stale-check", "volume-identity",
         "workspace-full", "volume-low", "volume-inaccessible", "schema")


def number(value, low=0, high=2**53 - 1):
    require(type(value) is int and low <= value <= high, "invalid-measurement")
    return value


def digest(value):
    require(type(value) is str and HEX.fullmatch(value) and value != "0" * 64, "invalid-digest")
    return value


def exact(obj, fields):
    require(type(obj) is dict and obj.keys() == set(fields), "unexpected-fields")


def counts(row):
    totals = {key: number(row["status"][key]) for key in COUNTERS}
    bins = row["success_bins"]
    require(type(bins) is list and len(bins) == len(metrics.BOUNDS_MS) + 1, "latency-bins")
    return totals, [number(n) for n in bins]


def consistent(totals, bins):
    return (min(*totals.values(), *bins) >= 0
            and totals["requests"] == sum(bins) + totals["client_errors"] + totals["server_errors"]
            and totals["overloaded"] <= totals["server_errors"]
            and totals["delivery_errors"] <= totals["requests"])


def plausible_duration(totals, bins):
    # record() truncates each duration to milliseconds. Errors contribute
    # additional time but are deliberately absent from the success histogram.
    duration = totals["duration_ms"]
    lower = sum(count * floor for count, floor in zip(bins, (0, *metrics.BOUNDS_MS), strict=True))
    if duration < lower:
        return False
    if bins[-1] or totals["client_errors"] or totals["server_errors"]:
        return True
    return duration <= sum(count * limit for count, limit in zip(bins[:-1], metrics.BOUNDS_MS, strict=True))


def validate(row):
    exact(row, ("revision", "instance", "observed_ms", "uptime_ms", "settings_sha256",
                "code_sha256", "success_bins", "status"))
    require(row["revision"] == metrics.SAMPLE and type(row["instance"]) is str
            and re.fullmatch("[0-9a-f]{32}", row["instance"]), "invalid-sample")
    for key in ("settings_sha256", "code_sha256"):
        digest(row[key])
    number(row["observed_ms"], 1)
    number(row["uptime_ms"])
    status = row["status"]
    exact(status, (*COUNTERS, "revision", "active", "live", "ready", "draining",
                   "hold", "check_age_s", "storage"))
    require(status["revision"] == "mog.service-status/v1" and status["live"] is True
            and type(status["draining"]) is bool and type(status["ready"]) is bool
            and status["hold"] in (None, *HOLDS)
            and status["ready"] == (status["hold"] is None)
            and status["draining"] == (status["hold"] == "draining"), "invalid-status")
    number(status["active"], 0, http.MAX_ACTIVE)
    if status["check_age_s"] is not None:
        number(status["check_age_s"])
    storage = status["storage"]
    require(type(storage) is dict, "storage-summary")
    if storage.get("backend") == "postgres":
        exact(storage, ("backend", "standby_required"))
        require(type(storage["standby_required"]) is bool, "postgres-summary")
    elif storage:
        fields = {"workspace_bytes", "free_bytes"}
        if "backend" in storage:
            require(storage["backend"] == "sqlite", "unrecognized-backend")
            fields.add("backend")
        exact(storage, fields)
        number(storage["workspace_bytes"])
        number(storage["free_bytes"])
    require(consistent(*counts(row)), "inconsistent-counts")


def p95(bins):
    """Nearest rank. Never interpolate within a bin or invent a finite overflow bound."""
    rank = (95 * sum(bins) + 99) // 100
    if rank:
        for upper, count in zip(metrics.BOUNDS_MS, bins):
            rank -= count
            if rank <= 0:
                return upper
    return None


def health(row, profile, holds):
    status = row["status"]
    age = status["check_age_s"]
    storage = status["storage"]
    if not status["ready"]:
        holds.add(status["hold"])
    if age is None or age >= server.MAX_AGE:
        holds.add("stale-check")
    if storage.get("backend") != profile["backend"]:
        holds.add("storage-unconfirmed")
    elif profile["backend"] == "sqlite":
        if storage["free_bytes"] < local.LOW_WATER:
            holds.add("volume-low")
        if storage["workspace_bytes"] >= local.HIGH_WATER:
            holds.add("workspace-full")
    elif storage["standby_required"] != profile["standby_required"]:
        holds.add("durability-mismatch")


def analyze(samples, profile, as_of_ms, policy):
    """Hold suspect windows. Never subtract across a restart, clock jump or lost coverage."""
    require(type(samples) is list and len(samples) <= MAX_SAMPLES, "sample-count")
    for row in samples:
        validate(row)
    result = dict(samples=len(samples), totals=None, span_ms=None)
    if len(samples) < 2:
        return dict(result, holds=["missing-window"])
    first, last = samples[0], samples[-1]
    invalid, holds = set(), set()
    if last["observed_ms"] > as_of_ms:
        invalid.add("future-sample")
    if as_of_ms - last["observed_ms"] > MAX_AGE_MS:
        invalid.add("expired-window")
    if first["status"]["active"] or last["status"]["active"]:
        holds.add("busy-boundary")
    source = dict(backend=profile["backend"],
                  standby_required=profile.get("standby_required", profile.get("target") == "kubernetes"))
    previous = None
    for row in samples:
        health(row, source, holds)
        if row["instance"] != first["instance"]:
            invalid.add("process-changed")
        if any(row[key] != profile[key] for key in ("code_sha256", "settings_sha256")):
            invalid.add("identity-mismatch")
        if previous is not None:
            elapsed = row["uptime_ms"] - previous["uptime_ms"]
            wall = row["observed_ms"] - previous["observed_ms"]
            drift = row["observed_ms"] - first["observed_ms"] - (row["uptime_ms"] - first["uptime_ms"])
            if min(wall, elapsed) <= 0 or max(abs(drift), abs(wall - elapsed)) > 1000:
                invalid.add("clock-discontinuity")
            if max(wall, elapsed) > MAX_GAP_MS:
                invalid.add("sample-gap")
            counters, bins = delta(previous, row)
            if not consistent(counters, bins) or not plausible_duration(counters, bins):
                invalid.add("counter-discontinuity")
        previous = row
    span = last["uptime_ms"] - first["uptime_ms"]
    if not MIN_SPAN_MS <= span <= MAX_SPAN_MS:
        invalid.add("window-length")
    if invalid:
        return dict(result, holds=sorted(invalid | holds))
    totals, bins = delta(first, last)
    for counter, code in (("overloaded", "capacity-refused"), ("storage_failures", "storage-failed"),
                          ("client_errors", "client-errors"), ("server_errors", "server-errors"),
                          ("delivery_errors", "delivery-errors")):
        if totals[counter]:
            holds.add(code)
    n = sum(bins)
    if n < policy["min_successes"]:
        holds.add("insufficient-successes")
    upper = p95(bins)
    if n and (upper is None or upper > policy["max_p95_ms"]):
        holds.add("latency-budget")
    totals.update(successes=n, success_bins=bins, p95_upper_ms=upper,
                  successes_per_second_milli=n * 1_000_000 // span)
    return dict(result, holds=sorted(holds), span_ms=span, totals=totals)


def delta(before, after):
    left, a = counts(before)
    right, b = counts(after)
    return ({key: right[key] - left[key] for key in COUNTERS},
            [y - x for x, y in zip(a, b, strict=True)])


def thresholds(min_successes, max_p95_ms):
    number(min_successes, 20, 1_000_000)
    require(number(max_p95_ms) in metrics.BOUNDS_MS, "unknown-latency-bound")
    return dict(min_successes=min_successes, max_p95_ms=max_p95_ms)


def inspect(samples, *, settings_sha256, code_sha256, storage, as_of_ms,
            min_successes, max_p95_ms):
    """One physical or containerized service. No release or deployment inference."""
    require(storage in STORAGE, "storage-profile")
    profile = dict(settings_sha256=digest(settings_sha256), code_sha256=digest(code_sha256),
                   backend=storage.partition("-")[0], standby_required=storage == "postgres-synchronous")
    policy = thresholds(min_successes, max_p95_ms)
    window = analyze(samples, profile, number(as_of_ms, 1), policy)
    result = dict(revision="mog.service-window/v1", mode="synthetic", as_of_ms=as_of_ms,
                  input_sha256=sha(encode([profile, samples])), policy=policy, storage=storage,
                  success_bounds_ms=list(metrics.BOUNDS_MS), window=window,
                  outcome="hold" if window["holds"] else "within-sample-limits",
                  authenticated=False, release_authorized=False, operational_authority=False)
    return dict(result, report_sha256=sha(encode(result)))
