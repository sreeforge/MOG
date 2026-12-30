"""Rebuild a reviewed offline bundle. Imports no client for a registry or cluster."""
import argparse
import io
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo

from batch import offline_image as image, profile
from . import study

FILES = ("__init__.py", "__main__.py", "api.py", "store.py", "study.py",
         "index.html", "style.css", "app.js")
REPO = "localhost/mog-transfer"
GROUP = "studies.mog.example"
NAMESPACE = "mog-transfer"


def portable(restricted=False):
    # Explicit runtime files only. No recursive copying of the build context.
    code = {"__main__.py": b"from capacity.__main__ import main\nraise SystemExit(main())\n"}
    entries = FILES
    if restricted:
        entries = ("__init__.py", "__main__.py", "study.py", "restricted.py")
        code["__main__.py"] = b"from capacity.restricted import main\nraise SystemExit(main())\n"
    for name in ["LICENSE", *("capacity/" + entry for entry in entries)]:
        path = image.ROOT / name
        image.check(path.resolve() == path and path.is_file(), "unexpected source")
        code[name] = path.read_bytes()
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as out:
        for name, data in sorted(code.items()):
            out.writestr(ZipInfo(name), data)
    return buffer.getvalue()


def definition():
    props = {"scenario": {"type": "string", "enum": list(study.SCENARIOS)},
             "templateSHA256": {"type": "string", "pattern": "^[a-f0-9]{64}$"}}
    spec = {"type": "object", "properties": props, "required": list(props)}
    schema = {"type": "object", "required": ["spec"], "properties": {"spec": spec}}
    return {"apiVersion": "apiextensions.k8s.io/v1", "kind": "CustomResourceDefinition",
            "metadata": {"name": "transferprofiles." + GROUP},
            "spec": {"group": GROUP, "scope": "Namespaced",
                     "names": {"kind": "TransferProfile", "singular": "transferprofile",
                               "plural": "transferprofiles"},
                     "versions": [{"name": "v1alpha1", "served": True, "storage": True,
                                   "schema": {"openAPIV3Schema": schema}}]}}


def resource(case):
    return {"apiVersion": GROUP + "/v1alpha1", "kind": "TransferProfile",
            "metadata": {"name": case, "namespace": NAMESPACE},
            "spec": {"scenario": case, "templateSHA256": study.digest(study.template(case))}}


def compile_plan(obj, meta):
    # Strict input draft, before API defaulting. Image and arguments are application-owned.
    case = obj["spec"]["scenario"]
    image.check(study.encoded(obj) == study.encoded(resource(case)), "profile mismatch")
    return profile.workload(REPO + "@" + meta["manifest"], meta["platform"]["architecture"],
                            NAMESPACE, "transfer-study", "transfer", ["study", case])


def bundle(base, pin, restricted=False):
    app = portable()
    worker = portable(True) if restricted else app
    files = {"opt/mog": None, "opt/mog/transfer.pyz": worker}
    raw, meta = image.assemble(base, pin, image.layer_bytes(files), REPO, "transfer.pyz",
                               ["study", "constrained"])
    if restricted:
        image.check(meta["platform"]["architecture"] == "arm64", "restricted profile is ARM64 only")
        meta["process_profile"] = "finite-arm64/v1"
    parts = {"transfer.pyz": app, "transfer.tar": raw,
             "profile-crd.json": study.encoded(definition())}
    for case in study.SCENARIOS:
        obj = resource(case)
        parts[case + "-profile.json"] = study.encoded(obj)
        parts[case + "-plan.json"] = study.encoded(compile_plan(obj, meta))
    report = {"files": {k: image.digest(v) for k, v in parts.items()}, "image": meta,
              "cluster_checked": False, "runtime_verified": False}
    parts["manifest.json"] = study.encoded(report)
    return parts, report


def delivery(base, pin, folder, create, restricted=False):
    parts, report = bundle(base, pin, restricted)
    if create:
        folder.mkdir(mode=0o700)
        for name, raw in parts.items():
            with (folder / name).open("xb") as f:
                f.write(raw)
    image.check(folder.is_dir() and not folder.is_symlink(), "bad directory")
    image.check(set(parts) == {p.name for p in folder.iterdir()}, "different contents")
    for name, raw in parts.items():
        path = folder / name
        image.check(path.is_file() and not path.is_symlink() and path.stat().st_size == len(raw)
                    and path.read_bytes() == raw, "bundle mismatch")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["build", "verify"])
    parser.add_argument("base", type=Path)
    parser.add_argument("pin")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--restricted-worker", action="store_true",
                        help="Build the optional finite Linux ARM64 worker in the image only")
    args = parser.parse_args()
    try:
        report = delivery(args.base, args.pin, args.directory, args.command == "build", args.restricted_worker)
    except image.INVALID:
        print('{"status":"bundle-withheld"}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
