"""Small invented service changes, with real plan generation and no archive or cluster."""
from lfe.catalog import encode, sha
from . import comparison, deploy, server, settings

CASES = ("slower", "steady", "capacity", "storage", "restart", "plan", "fragmented")
NOW = 1_767_225_600_000
POLICY = dict(cpu_m=8000, memory_mib=4096, maintenance_allowed=False,
              mesh_required=True, max_p95_ms=250, min_successes=20, max_rate_drop_pct=10)


def target(side):
    doc = dict(revision=settings.REVISION, tenant="trial", generation="1" * 32,
               origin="https://trial.example.invalid", case_limit=32, backend="postgres",
               clients=[dict(sha256="a" * 64, subject="operator")],
               database=dict(host="grid-rw.mog-trial-storage.svc.cluster.local",
                             name="study", durability="synchronous"))
    image = "mirror.example.invalid/mog/app@sha256:" + sha(side.encode())
    opts = deploy.parser().parse_args(["kubernetes", "--bundle", "unused", "--arch", "arm64",
                                       "--image", image, "--slot", "one", "--mesh-revision", "test"])
    plan = deploy.render(opts, doc)
    return deploy.profile(opts, doc, plan, deploy.check(plan, encode(plan)))


def trial(side, case):
    profile = target(side)
    samples = []
    result = dict(profile=profile, samples=samples, workload_sha256=sha(b"40 synthetic requests"))
    if case == "plan":
        return result
    tick = [0]
    state = server.State(lambda: tick[0], lambda *a, **kw: None,
                         identity=(profile["settings_sha256"], profile["code_sha256"]))
    candidate = side == "candidate"
    start = NOW - (40_000 if candidate else 80_000)
    for i in range(3):
        if i:
            tick[0] += 14 if candidate and case == "slower" else 10
            for _ in range(20):
                state.record(200, 0.040)
        state.storage(True, details=dict(backend="postgres", standby_required=True))
        if candidate and case == "storage" and i == 1:
            state.storage(False)
        restarted = candidate and case == "restart" and i >= 1
        samples.append(dict(state.sample(), observed_ms=start + tick[0] * 1000,
                            instance=("3" if restarted else "2" if candidate else "1") * 32))
    return result


def example(case):
    policy = dict(POLICY)
    if case == "capacity":
        policy.update(cpu_m=6000, memory_mib=3072)
    record = dict(revision=comparison.REVISION, basis="illustration", as_of_ms=NOW,
                  policy=policy, baseline=trial("baseline", case), candidate=trial("candidate", case))
    if case == "fragmented":
        # Enough aggregate CPU and memory for five Pods, room for only three whole Pods.
        rows = [[2500, 1280, 640, 5] for _ in range(3)]
        record["nodes"] = dict(revision="mog.service-nodes/v1", capacity=rows,
                               plan_sha256=record["candidate"]["profile"]["plan_sha256"],
                               capture_sha256=sha(encode(["illustration", rows])))
    return record
