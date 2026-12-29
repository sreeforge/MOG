"""Prepare suspended offline plans and check saved evidence. Never contact a cluster."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

from . import offline_image as image, profile, worker

SCHEMA = "mog.offline-runtime-check/v1"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def ref(meta):
    return image.REPOSITORY + "@" + meta["manifest"]


def plans(meta):
    arch = meta["platform"]["architecture"]
    return {case + ".json": worker.encode(profile.plan(case, ref(meta), arch)) + b"\n"
            for case in worker.CASES}


def read(path, limit):
    require(path.is_file() and not path.is_symlink(), "regular file required")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, "oversized evidence")
    return data


def stage(folder, meta):
    content = plans(meta)
    folder.mkdir(mode=0o700)
    for name, data in content.items():
        with (folder / name).open("xb") as output:
            output.write(data)


def check_stage(folder, meta):
    require(folder.is_dir() and not folder.is_symlink(), "bad directory")
    require({item.name for item in folder.iterdir()} == set(plans(meta)), "unexpected plan set")
    result = {}
    for case in worker.CASES:
        data = read(folder / (case + ".json"), 32768)
        record = profile.check(case, ref(meta), data, meta["platform"]["architecture"])
        result[case] = record["plan_sha256"]
    return result


def same(actual, expected):
    require(worker.encode(actual) == worker.encode(expected), "different fields")


def second(value):
    # Kubernetes Time is normally serialized at UTC second granularity.
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value),
            "expected UTC seconds")
    return datetime.fromisoformat(value[:-1]).replace(tzinfo=timezone.utc)


def check_pod(meta, case, pod, job_uid, pod_uid, stream):
    """Check a narrow subset of a captured Pod against independent run identifiers.

    Unsupported defaults and imageID forms are withheld. An offline snapshot can be
    forged. This is correspondence checking, never attestation or a security verdict.
    """
    for uid in (job_uid, pod_uid):
        require(re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", uid), "bad UID")
    require(job_uid != pod_uid, "ambiguous UID")
    job = profile.plan(case, ref(meta), meta["platform"]["architecture"])["items"][-1]
    template = job["spec"]["template"]
    info = pod["metadata"]
    same([pod["kind"], pod["apiVersion"], info["namespace"], info["uid"]],
         ["Pod", "v1", profile.NAMESPACE, pod_uid])
    owner, = info["ownerReferences"]
    same([owner[k] for k in ("apiVersion", "kind", "name", "uid", "controller")],
         ["batch/v1", "Job", job["metadata"]["name"], job_uid, True])
    same(info["labels"][profile.LABEL], profile.ACCOUNT)
    spec = pod["spec"]
    expected = template["spec"]
    for key in expected.keys() - {"containers"}:
        same(spec[key], expected[key])
    # Permit only a narrow set of scheduler and API defaults. No host access,
    # mounts, init containers, ephemeral containers or other injected settings.
    defaults = {"nodeName", "schedulerName", "terminationGracePeriodSeconds", "tolerations",
                "priority", "preemptionPolicy", "dnsPolicy", "serviceAccount", "hostname",
                "subdomain", "activeDeadlineSeconds"}
    require(set(spec) <= set(expected) | defaults, "unsupported pod fields")
    same(spec.get("serviceAccount", profile.ACCOUNT), profile.ACCOUNT)
    container, = spec["containers"]
    observed = dict(container)
    same(observed.pop("terminationMessagePath", "/dev/termination-log"), "/dev/termination-log")
    same(observed.pop("terminationMessagePolicy", "File"), "File")
    same(observed, expected["containers"][0])
    status = pod["status"]
    same(status["phase"], "Succeeded")
    require("initContainerStatuses" not in status and "ephemeralContainerStatuses" not in status,
            "unexpected statuses")
    entry, = status["containerStatuses"]
    same([entry["name"], entry["restartCount"], entry["image"]], ["screen", 0, ref(meta)])
    require(entry["imageID"] in (ref(meta), meta["manifest"], "docker-pullable://" + ref(meta)),
            "missing manifest identity")
    require(re.fullmatch(r"containerd://[a-f0-9]{64}", entry["containerID"]), "unknown runtime")
    same(list(entry["state"]), ["terminated"])
    end = entry["state"]["terminated"]
    same([end["exitCode"], end["reason"], end["containerID"], end.get("signal", 0)],
         [0, "Completed", entry["containerID"], 0])
    require(worker.verify(case, stream), "replay failed")
    start, finish = second(end["startedAt"]), second(end["finishedAt"])
    first, last = [json.loads(line) for line in stream.splitlines()[:2]]
    require(start <= datetime.fromisoformat(first["time_utc"]) and
            datetime.fromisoformat(last["time_utc"]) < finish + timedelta(seconds=1),
            "events outside container lifetime")
    return {"case": case, "pod_uid": pod_uid, "job_uid": job_uid,
            "run_id": first["run_id"],
            "pod_sha256": image.digest(worker.encode(pod)), "stream_sha256": image.digest(stream),
            "stream_origin_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["stage", "check", "compare-pod"])
    parser.add_argument("base", type=Path)
    parser.add_argument("pin")
    parser.add_argument("archive", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--case", choices=sorted(worker.CASES))
    parser.add_argument("--job-uid")
    parser.add_argument("--pod-uid")
    parser.add_argument("--pod", type=Path)
    parser.add_argument("--stream", type=Path)
    args = parser.parse_args()
    result = dict(schema=SCHEMA, mode="synthetic", cluster_contacted=False,
                  runtime_qualified=False, operational_authority=False)
    step = "image"
    try:
        meta = image.verify(args.base, args.pin, args.archive)
        step = "evidence-arguments"
        options = [args.case, args.job_uid, args.pod_uid, args.pod, args.stream]
        if args.operation == "compare-pod":
            require(all(options), "missing evidence")
        else:
            require(all(x is None for x in options), "unexpected evidence")
        step = "suspended-plans"
        if args.operation == "stage":
            stage(args.directory, meta)
        hashes = check_stage(args.directory, meta)
        if args.operation == "compare-pod":
            step = "pod-or-replay"
            raw = read(args.pod, 1024 * 1024)
            match = check_pod(meta, args.case, image.document(raw), args.job_uid,
                              args.pod_uid, read(args.stream, 16384))
            result.update(status="saved-fields-and-replay-match", comparison=match)
        else:
            result.update(status="offline-plans-match", pod_evidence="absent")
        result.update(image=ref(meta), archive=meta["tar"], plans_sha256=hashes)
    except image.INVALID + (OverflowError,):
        result.update(status="withheld", failed_step=step)
    print(json.dumps(result, sort_keys=True))
    return 2 if result["status"] == "withheld" else 0


if __name__ == "__main__":
    sys.exit(main())
