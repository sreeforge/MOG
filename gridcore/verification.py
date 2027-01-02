"""Offline evidence for a completed, separately released verification Job. No cluster client."""
from copy import deepcopy

from hardware.values import digest, fields
from lfe.catalog import require
from lfe.observed import defaults, finished, same
from . import observed, selfcheck
from .storage_records import instant

REVISION = "mog.verification-run/v1"
WINDOW = 900


def _boundary(records, namespace, account, policy):
    """Check the supplied isolation resources, including the absence of extra policies."""
    ns, sa, net = (records.pop(observed.key(wanted)) for wanted in (namespace, account, policy))
    labels = deepcopy(ns["metadata"]["labels"])
    defaults(labels, {"kubernetes.io/metadata.name": namespace["metadata"]["name"]}, "namespace-name")
    same(labels, namespace["metadata"]["labels"], "verification-namespace")
    require(ns["status"]["phase"] == "Active", "inactive-namespace")
    require(sa["automountServiceAccountToken"] is False and not sa.get("secrets")
            and not sa.get("imagePullSecrets"), "identity-credentials")
    spec = deepcopy(net["spec"])
    for direction in ("ingress", "egress"):
        spec.setdefault(direction, [])  # the API may omit empty lists
    same(spec, policy["spec"], "network-boundary")


def _completion(job, pod, at):
    """Accept one observed generation transition, one clean attempt and a recent result."""
    status = job["status"]
    require(not status.get("uncountedTerminatedPods", {}).get("failed") and
            not status.get("uncountedTerminatedPods", {}).get("succeeded"), "unsettled-job")
    conditions = status["conditions"]
    require(len({r["type"] for r in conditions}) == len(conditions)
            and all(c["type"] in ("Complete", "Suspended", "SuccessCriteriaMet")
                    and c["status"] == ("False" if c["type"] == "Suspended" else "True")
                    for c in conditions), "ambiguous-job")
    state, = pod["status"]["containerStatuses"]
    require(not state.get("lastState"), "previous-attempt")
    end = state["state"]["terminated"]
    same(end.get("signal", 0), 0, "termination-signal")
    start, finish = instant(status["startTime"]), instant(status["completionTime"])
    require(start <= instant(pod["status"]["startTime"]) <= instant(end["startedAt"])
            <= instant(end["finishedAt"]) <= finish <= instant(at), "execution-window")
    require((finish-start).total_seconds() <= job["spec"]["activeDeadlineSeconds"] and
            (instant(at)-finish).total_seconds() <= WINDOW, "late-evidence")


def verify(expected, data, *, at):
    """A recorded output can be compared with a local replay, never authenticated by it."""
    fields(data, "revision snapshot output", "verification-fields")
    require(data["revision"] == REVISION, "verification-revision")
    records = observed.index(data["snapshot"])
    namespace, account, policy, plan = expected["items"]
    _boundary(records, namespace, account, policy)
    job = records.pop(observed.key(plan))
    pod, = records.values()
    meta = job["metadata"]
    name = meta["name"]
    require(observed.key(pod)[:3] == ("v1", "Pod", meta["namespace"]), "verification-pod")
    observed.owner(pod, job)
    require(not pod["metadata"].get("annotations") and not job["spec"]["template"]["metadata"].get("annotations"),
            "unreviewed-pod-annotations")
    finished(name, plan["spec"], job, pod)
    _completion(job, pod, at)
    app, = plan["spec"]["template"]["spec"]["containers"]
    expected_code = app["args"][-1]
    check = selfcheck.verify(expected_code)
    same(data["output"], dict(job_uid=meta["uid"], pod_uid=pod["metadata"]["uid"],
                              container=app["name"], record=check), "verification-output")
    result = dict(revision="mog.verification-review/v1", observed_at=at, matches=True,
                  manifest_sha256=digest(expected), records_sha256=digest(data),
                  program_receipt=check["receipt"], code_sha256=expected_code,
                  authenticated=False, image_checked=False, cluster_checked=False,
                  network_enforcement_verified=False, operational_authority=False, changes_applied=False)
    return result
