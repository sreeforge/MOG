"""Compare saved ARM64 transfer runs with the local model, without executing a workload."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from . import study

CASES = {"default": ("constrained", None), "headroom": ("headroom", None),
         "low": ("low-supply", None), "reserve": ("low-supply", 6000),
         "invalid": ("low-supply", 6001)}
FILES = {"name", "stopped.json", "record.json", "stdout", "stderr", "cleanup.log"}
PREFIX = ["-I", "-B", "-S"]


def require(value):
    if not value:
        raise ValueError("evidence mismatch")


def read(path):
    require(not path.is_symlink() and path.is_file())
    with path.open("rb") as stream:
        data = stream.read(65537)
    require(len(data) <= 65536)
    return data


def same(left, right):
    # Reject Python's True == 1 and 0 == 0.0 coercions.
    require(study.encoded(left) == study.encoded(right))


def arguments(label):
    case, reserve = CASES[label]
    args = PREFIX + ["/opt/mog/transfer.pyz", "study", case]
    return args if reserve is None else args + ["--reserve-kwh", str(reserve)]


def expected(label):
    case, reserve = CASES[label]
    request = study.defaults(case)
    if reserve is not None:
        request["reserve_kwh"] = reserve
    if label == "invalid":
        try:
            study.calculate(request)
        except study.Invalid as exc:
            require(str(exc) == "invalid-reserve_kwh")
            return 2, b"", b"Withheld invalid-reserve_kwh\n"
        raise ValueError("negative control accepted")
    return 0, study.encoded(study.calculate(request)) + b"\n", b""


def stopped(snapshot, name, label, image, probe_sha256):
    config = snapshot["configuration"]
    same(snapshot["status"], {"networks": [], "state": "stopped"})
    require(name == snapshot["id"] == config["id"])
    require(config["image"]["reference"] == image["tag"])
    desc = config["image"]["descriptor"]
    require(desc["digest"] == image["index"] and
            desc["mediaType"] == "application/vnd.oci.image.index.v1+json")
    require(not set(config) - {"id", "creationDate", "labels", "platform", "capAdd", "capDrop",
                               "image", "mounts", "networks", "publishedPorts", "publishedSockets",
                               "initProcess", "resources", "readOnly", "rosetta", "runtimeHandler",
                               "ssh", "sysctls", "useInit", "virtualization"})
    same(config["platform"], image["platform"])
    for key in ("mounts", "networks", "publishedPorts", "publishedSockets", "capAdd"):
        same(config[key], [])
    for key in ("rosetta", "ssh", "useInit", "virtualization"):
        require(config[key] is False)
    require(config["readOnly"] is True and config["runtimeHandler"] == "container-runtime-linux")
    same(config["sysctls"], {})
    same(config["capDrop"], ["ALL"])
    limits = config["resources"]
    same([limits["cpus"], limits["memoryInBytes"]], [1, 512 * 1024**2])
    process = dict(config["initProcess"])
    same(sorted(process.pop("environment")), ["LANG=C.UTF-8", "PATH=/usr/local/bin:/usr/bin:/bin"])
    args = process.pop("arguments")
    if label == "probe":
        require(len(args) == 5 and args[:4] == PREFIX + ["-c"] and args[-1])
        require(hashlib.sha256(args[-1].encode()).hexdigest() == probe_sha256)
    else:
        same(args, arguments(label))
    same(process, {"user": {"id": {"uid": 65532, "gid": 65532}}, "terminal": False,
                   "workingDirectory": "/opt/mog", "executable": "/usr/local/bin/python3",
                   "rlimits": [], "supplementalGroups": []})


def probe_fields(raw):
    data = study.decode(raw)
    same([data[k] for k in ("uid", "gid", "ro", "machine", "interfaces")],
         [65532, 65532, True, "aarch64", ["lo"]])
    require(type(data["cpus"]) is int and data["cpus"] >= 1)
    require(data["cpu_max"] == "100000 100000" and data["memory_max"] == "536870912")
    caps = data["caps"]
    for field in ("CapEff", "CapPrm", "CapBnd", "CapAmb"):
        require(caps[field] == "0" * 16)
    gaps = []
    for field, allowed, target in [("NoNewPrivs", ("0", "1"), "1"),
                                    ("Seccomp", ("0", "1", "2"), "2")]:
        if field not in caps:
            gaps.append(field + "-unreported")
        else:
            require(caps[field] in allowed)
            if caps[field] != target:
                gaps.append(field + "-below-target")
    return {"affinity_cpus": data["cpus"], "quota_cpus": 1, "memory_mib": 512,
            "hardening_gaps": gaps}


def compare(manifest, directory, probe_sha256):
    image = study.decode(read(manifest))["image"]
    same(image["platform"], {"os": "linux", "architecture": "arm64", "variant": "v8"})
    require(re.fullmatch("sha256:[0-9a-f]{64}", image["index"]))
    require(image["tag"] == "localhost/mog-transfer:lab-" + image["index"][7:23])
    require(not directory.is_symlink() and directory.is_dir())
    require({item.name for item in directory.iterdir()} == {"probe", *CASES})
    names = set()
    for label in ("probe", *CASES):
        folder = directory / label
        require(folder.is_dir() and not folder.is_symlink())
        require({item.name for item in folder.iterdir()} == FILES)
        name = read(folder / "name").decode()
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}", name) and name not in names)
        names.add(name)
        require(read(folder / "cleanup.log") == f"verified absent {name}\n".encode())
        stopped(study.decode(read(folder / "stopped.json")), name, label, image, probe_sha256)
        record = study.decode(read(folder / "record.json"))
        out, err = read(folder / "stdout"), read(folder / "stderr")
        same([record[k] for k in ("test", "stdout_bytes", "stderr_bytes", "stdout_sha256")],
             [label, len(out), len(err), hashlib.sha256(out).hexdigest()])
        require(type(record["exit"]) is int)
        if label == "probe":
            require(record["exit"] == 0 and not err)
            details = probe_fields(out)
        else:
            require((record["exit"], out, err) == expected(label))
    return {"status": "saved-fields-match", "index": image["index"], "replays": 4,
            "negative_controls": 1, "cleanup_records": len(names), **details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--probe-sha256", required=True)
    args = parser.parse_args()
    try:
        result = compare(args.manifest, args.directory, args.probe_sha256)
        code = 3 if result["hardening_gaps"] else 0
    except (OSError, KeyError, TypeError, AttributeError, ValueError, RecursionError):
        result, code = {"status": "withheld"}, 2
    result.update(mode="synthetic", runtime_qualified=False, origin_verified=False, cluster_checked=False)
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
