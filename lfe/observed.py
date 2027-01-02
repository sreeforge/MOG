"""Compare a saved list of finished Jobs and Pods with an approved plan and its receipts.

The caller is responsible for the provenance of both documents. Never copy
annotations, node names, IP addresses or raw status details into the result.
"""
from copy import deepcopy
import re

from . import evidence, kubernetes, routing
from .study import ordered
from .catalog import ARCH, decode, encode, require, select, sha

MAX_CAPTURE = 4 * 1024**2
UID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,127}")


def read(path):
    with path.open("rb") as src:
        return decode(src.read(MAX_CAPTURE + 1), MAX_CAPTURE)


def same(actual, expected, code):
    require(encode(actual) == encode(expected), code)


def defaults(record, allowed, code):
    for key, value in allowed.items():
        if key in record:
            same(record.pop(key), value, code)


def normalize_memory(quantity):
    """The renderer only requests whole MiB. The API may normalize 1024Mi to 1Gi."""
    match = re.fullmatch(r"([1-9][0-9]{0,5})(Mi|Gi)", quantity) if type(quantity) is str else None
    require(match, "unexpected-memory-unit")
    return str(int(match[1]) * (1024 if match[2] == "Gi" else 1)) + "Mi"


def worker(actual, expected, *, scheduled):
    """Account for a small set of API defaults, then compare the complete execution contract."""
    require(type(actual) is dict, "missing-pod-spec")
    pod = deepcopy(actual)
    defaults(pod, dict(serviceAccount=expected["serviceAccountName"], dnsPolicy="ClusterFirst",
                       schedulerName="default-scheduler", priority=0, preemptionPolicy="PreemptLowerPriority",
                       hostNetwork=False, hostPID=False, hostIPC=False, shareProcessNamespace=False,
                       hostUsers=True), "unexpected-pod-default")
    if scheduled:
        node = pod.pop("nodeName", None)
        require(type(node) is str and bool(node), "unscheduled-worker")
        # The default node controller tolerations do not grant execution privileges.
        for item in pod.pop("tolerations", []):
            require(item.get("key") in ("node.kubernetes.io/not-ready", "node.kubernetes.io/unreachable"),
                    "unexpected-toleration")
            same(item, dict(key=item["key"], operator="Exists", effect="NoExecute", tolerationSeconds=300),
                 "unexpected-toleration")
    require(type(pod.get("containers")) is list and len(pod["containers"]) == 1, "container-count")
    container, = pod["containers"]
    defaults(container, dict(terminationMessagePath="/dev/termination-log", terminationMessagePolicy="File"),
             "unexpected-container-default")
    for resource in ("limits", "requests"):
        amounts = container["resources"][resource]
        amounts["memory"] = normalize_memory(amounts["memory"])
        amounts["ephemeral-storage"] = normalize_memory(amounts["ephemeral-storage"])
    for volume in pod.get("volumes", ()):
        if volume.get("name") == "scratch":
            space = volume["emptyDir"]
            space["sizeLimit"] = normalize_memory(space["sizeLimit"])
    same(pod, expected, "worker-spec-mismatch")


def complete_list(doc):
    """A page is insufficient, even if the expected names all appear on it."""
    require(type(doc) is dict and doc.get("kind") == "List" and doc.get("apiVersion") == "v1"
            and type(doc.get("items")) is list, "snapshot-list")
    meta = doc.get("metadata", {})
    require(type(meta) is dict and not meta.get("continue"), "incomplete-list")
    same(meta.get("remainingItemCount", 0), 0, "incomplete-list")


def items(doc, namespace, names, completed=None):
    completed = names if completed is None else completed
    complete_list(doc)
    require(len(doc["items"]) == len(names) + len(completed), "snapshot-list")
    jobs, pods, seen = {}, {}, set()
    for obj in doc["items"]:
        meta = obj["metadata"]
        uid = meta["uid"]
        require(meta["namespace"] == namespace and type(uid) is str and UID.fullmatch(uid)
                and uid not in seen and "deletionTimestamp" not in meta, "snapshot-identity")
        require(not meta.get("annotations") and not meta.get("finalizers"), "unexpected-workload-metadata")
        seen.add(uid)
        if obj["kind"] == "Job" and obj["apiVersion"] == "batch/v1":
            key = meta["name"]
            require(key not in jobs, "duplicate-job")
            jobs[key] = obj
        else:
            require(obj["kind"] == "Pod" and obj["apiVersion"] == "v1", "snapshot-resource")
            owner, = meta["ownerReferences"]
            key = owner["name"]
            require(key not in pods and owner.get("kind") == "Job" and owner.get("apiVersion") == "batch/v1"
                    and owner.get("controller") is True and meta["name"].startswith(key + "-"), "pod-owner")
            pods[key] = obj
    require(jobs.keys() == {"mog-" + k for k in names} and pods.keys() == {"mog-" + k for k in completed},
            "snapshot-selection")
    return jobs, pods


def job_spec(identity, expected, job, *, suspended):
    """Normalize the controller selector and API defaults, then require the approved Job."""
    uid = job["metadata"]["uid"]
    same(job["metadata"]["labels"], expected["template"]["metadata"]["labels"], "job-labels")
    same(job["metadata"]["generation"], 1 if suspended else 2, "job-generation")
    require(not job["metadata"].get("ownerReferences"), "unexpected-job-owner")
    spec = deepcopy(job["spec"])
    defaults(spec, dict(completionMode="NonIndexed", manualSelector=False, podReplacementPolicy="TerminatingOrFailed",
                        selector={"matchLabels": {"batch.kubernetes.io/controller-uid": uid}}), "job-defaults")
    same(spec.pop("suspend", None), suspended, "job-suspension")
    template = spec.pop("template")
    worker(template.pop("spec"), expected["template"]["spec"], scheduled=False)
    labels = template["metadata"]["labels"]
    for prefix in ("", "batch.kubernetes.io/"):
        defaults(labels, {prefix + "job-name": identity, prefix + "controller-uid": uid}, "job-labels")
    same(template, {"metadata": expected["template"]["metadata"]}, "template-metadata")
    same(spec, {k: v for k, v in expected.items() if k not in ("suspend", "template")}, "job-limits")


def finished(identity, expected, job, pod):
    uid = job["metadata"]["uid"]
    owner, = pod["metadata"]["ownerReferences"]
    require(owner["uid"] == uid and pod["metadata"]["labels"]["batch.kubernetes.io/controller-uid"] == uid
            and pod["metadata"]["labels"]["batch.kubernetes.io/job-name"] == identity, "wrong-job-uid")
    labels = deepcopy(pod["metadata"]["labels"])
    for prefix in ("", "batch.kubernetes.io/"):
        defaults(labels, {prefix + "job-name": identity, prefix + "controller-uid": uid}, "pod-labels")
    same(labels, expected["template"]["metadata"]["labels"], "pod-labels")
    job_spec(identity, expected, job, suspended=False)
    status = job["status"]
    same([status.get(k, 0) for k in ("succeeded", "active", "failed", "terminating")], [1, 0, 0, 0], "job-counts")
    conditions = {v["type"] for v in status["conditions"] if v["status"] == "True"}
    require("Complete" in conditions and not {"Failed", "FailureTarget", "Suspended"} & conditions, "job-status")
    wanted = expected["template"]["spec"]
    worker(pod["spec"], wanted, scheduled=True)
    status = pod["status"]
    require(status["phase"] == "Succeeded" and not status.get("initContainerStatuses")
            and not status.get("ephemeralContainerStatuses"), "pod-status")
    state, = status["containerStatuses"]
    target, = wanted["containers"]
    require(state["name"] == target["name"] and state["imageID"] == target["image"], "running-image")
    same(state["restartCount"], 0, "worker-restarted")
    exit_state = state["state"]
    require(list(exit_state) == ["terminated"] and exit_state["terminated"].get("reason") == "Completed",
            "unexpected-termination")
    same(exit_state["terminated"]["exitCode"], 0, "failed-container")
    user = state["user"]["linux"]
    same([user["uid"], user["gid"]], [65532, 65532], "runtime-user")
    groups = user.get("supplementalGroups", [])
    require(type(groups) is list and all(type(i) is int and i == 65532 for i in groups), "runtime-groups")


def verify(names, registry, snapshot, receipts, *, parallelism=1, arch=ARCH, study=None, pull="Never"):
    """Check exact completion and image IDs. The output is a consistency report, never an attestation."""
    names = select(names)
    plan = kubernetes.render(names, registry, parallelism, study=study, arch=arch, pull=pull)
    namespace = plan["items"][0]["metadata"]["name"]
    rows = list(receipts)
    require(all(type(r) is dict and r.get("architecture") == arch for r in rows), "receipt-platform")
    report = evidence.compose(names, rows, study=study)
    try:
        jobs, pods = items(snapshot, namespace, names)
        for target in plan["items"]:
            if target["kind"] == "Job":
                name = target["metadata"]["name"]
                finished(name, target["spec"], jobs[name], pods[name])
    except (AttributeError, KeyError, TypeError, IndexError) as exc:
        raise ValueError("invalid-snapshot") from exc
    return dict(revision="mog.lfe-run-review/v1", mode="synthetic", operational_authority=False,
                verification="snapshot-and-receipts-match", authenticated=False, namespace=namespace,
                jobs=len(names), architecture=arch, plan_sha256=sha(encode(plan)),
                snapshot_sha256=sha(encode(snapshot)), comparison_sha256=report["comparison_sha256"])


def waiting(identity, expected, job):
    """Only a newly created, suspended Job without a previous attempt may be released."""
    job_spec(identity, expected, job, suspended=True)
    status = job.get("status", {})
    same([status.get(k, 0) for k in ("succeeded", "active", "failed", "terminating")], [0] * 4,
         "job-has-executions")
    require(not status.get("startTime") and not status.get("completionTime") and
            all(c.get("type") == "Suspended" and c.get("status") == "True"
                for c in status.get("conditions", [])), "job-not-waiting")


def resume_patch(names, registry, snapshot, receipts, project, *, study=None, arch=ARCH):
    """Prepare a JSON Patch for the next step. Never call a cluster or infer approvals."""
    names = select(names)
    plan = kubernetes.render(names, registry, 1, study=study, arch=arch)
    sequence = ordered(names)
    require(project in sequence, "unselected-component")
    completed = sequence[:sequence.index(project)]
    rows = list(receipts)
    require(len(rows) == len(completed) and
            all(type(row) is dict and row.get("architecture") == arch for row in rows), "prior-receipts")
    if study is None:
        if rows:
            evidence.compose(completed, rows)
    else:
        pipeline = routing.Pipeline(study)
        for row in rows:
            pipeline.accept(row)
        require(pipeline.next_task()["project"] == project, "execution-order")
    return patch_set(plan, snapshot, completed, [project])[project]


def change(job):
    meta = job["metadata"]
    version = meta["resourceVersion"]
    require(type(version) is str and UID.fullmatch(version), "invalid-resource-version")
    tests = [dict(op="test", path="/metadata/" + key, value=meta[key])
             for key in ("namespace", "name", "uid", "resourceVersion", "generation")]
    return tests + [dict(op="test", path="/spec/suspend", value=True),
                    dict(op="replace", path="/spec/suspend", value=False)]


def patch_set(plan, snapshot, completed, selected):
    """Check all resources once against the same snapshot before emitting any changes."""
    namespace = plan["items"][0]["metadata"]["name"]
    specs = {item["metadata"]["name"]: item["spec"] for item in plan["items"] if item["kind"] == "Job"}
    names = [label[4:] for label in specs]
    require(selected and set(selected) <= set(names) - set(completed), "invalid-job-selection")
    try:
        jobs, pods = items(snapshot, namespace, names, completed)
        for key in names:
            label = "mog-" + key
            if key in completed:
                finished(label, specs[label], jobs[label], pods[label])
            else:
                waiting(label, specs[label], jobs[label])
        return {key: change(jobs["mog-" + key]) for key in selected}
    except (AttributeError, KeyError, TypeError, IndexError) as exc:
        raise ValueError("invalid-snapshot") from exc
