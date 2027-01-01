"""Compare exactly one private API image replacement against an operator's limits."""
from fractions import Fraction

from lfe.catalog import PYTHON, encode, require, sha
from . import deploy, metrics, placement, sizing, trials
from .trials import digest, exact, number

REVISION = "mog.service-change/v1"
REPORT = "mog.service-comparison/v1"
SIDES = ("baseline", "candidate")
DIMS = ("cpu_m", "memory_mib")


def validate_policy(policy):
    exact(policy, (*DIMS, "maintenance_allowed", "mesh_required", "min_successes",
                   "max_p95_ms", "max_rate_drop_pct"))
    for key in DIMS:
        number(policy[key], 1, 1_000_000)
    trials.thresholds(policy["min_successes"], policy["max_p95_ms"])
    number(policy["max_rate_drop_pct"], 0, 50)
    require(type(policy["maintenance_allowed"]) is bool
            and type(policy["mesh_required"]) is bool, "invalid-policy")


def validate_profile(profile):
    exact(profile, ("revision", "target", "backend", "arch", "mesh", "settings_sha256",
                    "plan_sha256", "shape_sha256", "sizing_sha256", "code_sha256", "manifest",
                    "image_checked", "authenticated", "operational_authority"))
    require(profile["revision"] == deploy.PROFILE and type(profile["arch"]) is str
            and profile["arch"] in PYTHON and type(profile["image_checked"]) is bool
            and profile["authenticated"] is False and profile["operational_authority"] is False,
            "invalid-profile")
    for key in ("plan_sha256", "settings_sha256", "shape_sha256", "code_sha256"):
        digest(profile[key])
    require(type(profile["manifest"]) is str and profile["manifest"].startswith("sha256:"),
            "invalid-manifest")
    digest(profile["manifest"][7:])
    size = sizing.estimate(profile["target"], profile["backend"], profile["mesh"])
    require(sha(encode(size)) == profile["sizing_sha256"], "sizing-revision")
    return size


def compare_runs(before, after, policy, holds):
    """Use integer cross multiplication. Never decide from rounded display rates."""
    a, b = before["totals"], after["totals"]
    if not a or not b or not a["successes"] or not b["successes"]:
        return None
    if a["requests"] != b["requests"]:
        holds.add("different-request-count")
        return None
    prior = a["successes"] * after["span_ms"]
    current = b["successes"] * before["span_ms"]
    if current * 100 < prior * (100 - policy["max_rate_drop_pct"]):
        holds.add("throughput-regression")
    return round(Fraction((current - prior) * 10_000, prior))


def next_checks(holds, missing):
    """Fixed operator prompts. Do not pass through prose or instructions from a record."""
    issues = {key.split(".")[-1] for key in holds | missing}
    if not issues:
        return ["Verify release provenance, admission, backup and rollback with an independent operator."]
    checks = []
    for codes, hint in (
        ("outside-image-scope no-image-change distinct-source-inventories",
         "Check the two source inventories and review configuration or dependency changes separately."),
        ("cpu-budget memory-budget",
         "Compare the declared limits with the available CPU and memory budget."),
        ("node-evidence node-spread node-capacity",
         "Check whole-Pod capacity, host spread and current occupancy on the candidate nodes."),
        ("maintenance-required mesh-required",
         "Review the maintenance window and network isolation requirements."),
        ("volume-low workspace-full schema volume-identity volume-inaccessible storage storage-failed "
         "durability-mismatch storage-unconfirmed",
         "Verify storage identity, space, writer health and recovery evidence before repeating the trial."),
        ("capacity-refused delivery-errors client-errors server-errors",
         "Reconcile failed requests with the test client and check admission pressure."),
        ("latency-budget throughput-regression",
         "Repeat with the same request mix and check client timing, queueing and storage delays."),
        ("illustrative-data archive-check",
         "Rebuild both application archives and check the exact plans against approved inputs."),
    ):
        if issues.intersection(codes.split()):
            checks.append(hint)
            issues.difference_update(codes.split())
    if issues:
        checks.append("Collect complete, time-aligned samples from two distinct processes on the same workload.")
    return checks


def evaluate(record):
    require(type(record) is dict, "invalid-record")
    fields = {"revision", "basis", "as_of_ms", "policy", *SIDES}
    if "nodes" in record:
        fields.add("nodes")
    exact(record, fields)
    require(record["revision"] == REVISION and record["basis"] in ("illustration", "supplied"),
            "invalid-revision")
    now = number(record["as_of_ms"], 1, 253402300799999)
    policy = record["policy"]
    validate_policy(policy)
    holds, missing = set(), set()
    if record["basis"] == "illustration":
        missing.add("illustrative-data")
    windows, profiles, sizes = {}, {}, {}
    for side in SIDES:
        run = record[side]
        exact(run, ("profile", "workload_sha256", "samples"))
        digest(run["workload_sha256"])
        profile = run["profile"]
        sizes[side] = validate_profile(profile)
        profiles[side] = profile
        if not profile["image_checked"]:
            missing.add(side + ".archive-check")
        window = trials.analyze(run["samples"], profile, now, policy)
        windows[side] = window
        for code in window["holds"]:
            (missing if code == "missing-window" else holds).add(side + "." + code)

    old, new = profiles["baseline"], profiles["candidate"]
    if any(old[key] != new[key] for key in ("target", "arch", "backend", "mesh",
                                            "settings_sha256", "shape_sha256", "sizing_sha256")):
        holds.add("outside-image-scope")
    if old["manifest"] == new["manifest"] or old["plan_sha256"] == new["plan_sha256"]:
        holds.add("no-image-change")
    if old["code_sha256"] == new["code_sha256"]:
        # Samples bind the serving source bytes. They cannot distinguish two
        # runtimes that differ only in the base layer, a wheel or a label.
        missing.add("distinct-source-inventories")
    if record["baseline"]["workload_sha256"] != record["candidate"]["workload_sha256"]:
        holds.add("different-workload")
    if ({r["instance"] for r in record["baseline"]["samples"]}
            & {r["instance"] for r in record["candidate"]["samples"]}):
        holds.add("shared-process")

    comparable = not holds and all(windows[side]["totals"] for side in SIDES)
    rate = compare_runs(windows["baseline"], windows["candidate"], policy, holds) if comparable else None
    size = sizes["candidate"]
    fit = None
    if "nodes" in record:
        fit = placement.assess(record["nodes"], new, size)
        if fit["whole_pods"] != "fits":
            holds.add("node-capacity")
        if fit["capable_hosts"] < fit["required_hosts"]:
            holds.add("node-spread")
    elif size["target"] == "kubernetes":
        missing.add("node-evidence")
    slack = {k: policy[k] - size["budget"]["limits"][k] for k in DIMS}
    if slack["cpu_m"] < 0:
        holds.add("cpu-budget")
    if slack["memory_mib"] < 0:
        holds.add("memory-budget")
    if size["maintenance_required"] and not policy["maintenance_allowed"]:
        holds.add("maintenance-required")
    if policy["mesh_required"] and not size["mesh"]:
        holds.add("mesh-required")
    outcome = "hold" if holds else "needs-evidence" if missing else "human-review"
    report = dict(revision=REPORT, basis=record["basis"], mode="synthetic", as_of_ms=now,
                  input_sha256=sha(encode(record)), policy=policy.copy(), candidate_size=size,
                  budget_remaining=slack, placement=fit, windows=windows, rate_change_bp=rate,
                  success_bounds_ms=list(metrics.BOUNDS_MS), outcome=outcome,
                  holds=sorted(holds), missing=sorted(missing), next_checks=next_checks(holds, missing),
                  authenticated=False, operational_authority=False, release_authorized=False)
    return dict(report, report_sha256=sha(encode(report)))
