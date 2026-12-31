"""One finite component per image. Use only a disposable offline guest."""
import ctypes
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys

ROOT = Path("/opt/mog")
ASSETS = Path("/opt/lfe")
SCRATCH = Path("/tmp")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def architecture():
    return {"aarch64": "arm64", "x86_64": "amd64"}.get(os.uname().machine)


def preflight(*, cluster=False):
    check(sys.platform == "linux" and architecture() is not None
          and os.geteuid() == os.getegid() == 65532, "unprivileged-linux-required")
    check(os.statvfs("/").f_flag & os.ST_RDONLY, "read-only-system-required")
    # Set PR_SET_NO_NEW_PRIVS before loading upstream code, also on runtimes
    # that do not provide the Kubernetes allowPrivilegeEscalation switch.
    check(ctypes.CDLL(None).prctl(38, 1, 0, 0, 0) == 0, "no-new-privileges")
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    check(status["NoNewPrivs"].strip() == "1" and
          all(int(status[k], 16) == 0 for k in ("CapEff", "CapPrm", "CapAmb", "CapBnd")),
          "capability-boundary")
    if cluster:
        check(status["Seccomp"].strip() == "2" and set(os.getgroups()) <= {65532},
              "cluster-sandbox")
        check(not Path("/var/run/secrets/kubernetes.io/serviceaccount").exists(),
              "unexpected-service-account")
    else:
        check(os.listdir("/sys/class/net") == ["lo"], "loopback-only-required")


def receipt(definition, result, task=None):
    check(isinstance(result, dict) and result and len(encode(result)) <= 16384, "invalid-result")
    record = dict(definition, revision="mog.lfe-result/v1", mode="synthetic", result=result,
                  operational_authority=False)
    if task is not None:
        record.update(revision="mog.lfe-observation/v1", study_sha256=task["study_sha256"],
                      task_sha256=hashlib.sha256(encode(task)).hexdigest())
    return dict(record, record_sha256=hashlib.sha256(encode(record)).hexdigest())


def request(definition, args, stream, plan):
    from lfe.parameters import MAX_TASK, read_task

    key = definition["project"]
    check(len(args) >= 2 and args[1] == key, "explicit-component-required")
    tail = args[2:]
    lab = definition["scope"] == "service-lab"
    if tail and tail[0] == "--cluster-plan":
        check(not lab, "disconnected-only")
        with (plan / "component.json").open("rb") as source:
            check(source.read(4097) == encode(definition), "cluster-plan-mismatch")
        if args[0] == "check" and len(tail) == 1:
            return None
        check(args[0] == "study" and len(tail) == 2, "invalid-cluster-arguments")
        with (plan / "task.json").open("rb") as source:
            raw = source.read(MAX_TASK + 1)
        check(hashlib.sha256(raw).hexdigest() == tail[1], "cluster-task-mismatch")
    elif args[0] == "check" and not tail:
        return None
    elif args[0] == "study" and not lab:
        if not tail:
            raw = stream.read(MAX_TASK + 1)
        else:
            check(len(tail) == 2 and tail[0] == "--input", "invalid-study-arguments")
            raw = tail[1].encode("utf-8")
    else:
        raise ValueError("invalid-worker-command")
    return read_task(key, raw)


def run():
    preflight(cluster=sys.argv[3:4] == ["--cluster-plan"])
    definition = json.loads((ROOT / "component.json").read_bytes())
    check(definition["architecture"] == architecture(), "image-platform-mismatch")
    key = definition["project"]
    sys.path.append(str(ROOT))
    task = request(definition, sys.argv[1:], sys.stdin.buffer, Path("/var/run/mog-plan"))
    sys.path.append(str(ASSETS / "python"))
    operation = importlib.import_module("lfe.checks." + key.replace("-", "_"))
    if task is None:
        return receipt(definition, operation.run())
    # Pass a copy so an adapter cannot accidentally mutate its own input digest.
    return receipt(definition, operation.study(**json.loads(encode(task["parameters"]))), task)


def main():
    # Kubernetes combines both output streams. Emit exactly one bounded JSON
    # record even when native libraries write to the underlying descriptors.
    output = os.dup(1)
    try:
        with open(os.devnull, "wb") as quiet:
            os.dup2(quiet.fileno(), 1)
            os.dup2(quiet.fileno(), 2)
        try:
            payload = encode(run())
            status = 0
        except Exception as exc:
            payload = encode({"status": "withheld", "error": type(exc).__name__})
            status = 2
        with os.fdopen(output, "wb", closefd=False) as stream:
            stream.write(payload + b"\n")
        return status
    finally:
        os.close(output)


if __name__ == "__main__":
    sys.exit(main())
