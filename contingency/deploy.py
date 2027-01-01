"""Offline OCI builder and suspended Kubernetes Job generator. No cluster client."""
import argparse
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from electrical.native import PINS
from lfe import bases, catalog, kubernetes as kube, layers, oci, supply
from lfe.catalog import decode, encode, require, sha
from . import model

ENTRY = ["/usr/local/bin/python3", "-I", "-B", "-S", "/opt/mog/contingency/entry.py"]
MEMORY_MIB = 256


def build(cache, output, arch, method):
    """Use only the pinned base, reviewed application and optional two wheel pins."""
    require(arch in catalog.PYTHON and method in model.METHODS, "unsupported-image")
    cache = supply.directory(cache)
    output = Path(output).absolute()
    supply.directory(output.parent)
    require(not output.exists() and not output.is_symlink(), "new-output-required")
    platform, blobs, ids = bases.cached_base(cache, "python", arch)
    inputs = {}
    if method == "pgm":
        _, lock = catalog.recipe("power-grid-model", arch)
        inputs = layers.artifacts(lock, arch)
        require(inputs.keys() == {f"{k}-{v}" for k, v in PINS.items()}, "unexpected-wheel")
    runtime = dict(User="65532:65532", WorkingDir="/opt/mog", Entrypoint=ENTRY.copy(),
                   Cmd=["run", "--method", method],
                   Env=["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "TZ=UTC",
                        "OPENBLAS_NUM_THREADS=1", "MKL_NUM_THREADS=1", "OMP_NUM_THREADS=1"])
    with TemporaryDirectory(dir=output.parent) as tmp:
        payload = Path(tmp) / "application.tar.gz"
        inventory = {}
        with layers.layer(payload, arch) as layer:
            for name, raw in model.application():
                layer.put("opt/mog/" + name, raw)
                inventory[name] = sha(raw)
            for name, item in sorted(inputs.items()):
                layer.wheel(layers.verified(cache, item))
        archive = Path(tmp) / "image.tar"
        image = oci.assemble("contingency", platform, [*blobs, payload],
                             [*ids, layers.unpacked_hash(payload)], archive, runtime,
                             source=catalog.PYTHON[arch])
        archive.chmod(0o600)
        os.link(archive, output)
    return dict(image, base=catalog.PYTHON[arch], method=method,
                code_sha256=model.digest(inventory), files=inventory,
                wheels={k: v["sha256"] for k, v in inputs.items()},
                mode="synthetic", operational_authority=False)


def pinned_digest(image):
    require(type(image) is str, "invalid-target")
    path, _, digest = image.partition("@sha256:")
    kube.prefix(path)
    require(catalog.HEX.fullmatch(digest) and digest != "0" * 64, "digest-required")
    return "sha256:" + digest


def check_image(cache, archive, arch, method, image=None):
    """Rebuild beside an untrusted archive, then compare bytes without unpacking it."""
    archive = Path(archive).absolute()
    supply.directory(archive.parent)
    require(archive.is_file() and not archive.is_symlink(), "invalid-archive")
    with TemporaryDirectory(dir=archive.parent) as scratch:
        expected = build(cache, Path(scratch) / "expected.tar", arch, method)
        require(archive.stat().st_size == expected["bytes"]
                and "sha256:" + layers.file_hash(archive) == expected["tar"], "different-archive")
    if image is not None:
        require(pinned_digest(image) == expected["manifest"], "different-manifest")
    return dict(expected, image=image, byte_match=True, authenticated=False)


def render(image, arch, request):
    pinned_digest(image)
    require(arch in catalog.PYTHON, "invalid-target")
    plan = model.snapshot(request)
    study_id = model.digest(plan)
    namespace = "mog-outage-" + model.digest([image, arch, study_id])[:16]
    items = list(kube.base_resources(namespace, 1, 1, MEMORY_MIB))
    security = dict(runAsNonRoot=True, runAsUser=65532, runAsGroup=65532,
                    seccompProfile={"type": "RuntimeDefault"})
    budget = {"cpu": "1", "memory": f"{MEMORY_MIB}Mi", "ephemeral-storage": "256Mi"}
    args = ["--cluster-study", arch, "run", "--format", "events", "--expect-study", study_id,
            "--compute-kw", str(request["compute_kw"]), "--spread-kw", str(request["spread_kw"]),
            "--method", request["method"]]
    worker = dict(name="compare", image=image, imagePullPolicy="Never", command=ENTRY.copy(),
                  args=args, securityContext=dict(**security, privileged=False,
                  allowPrivilegeEscalation=False, readOnlyRootFilesystem=True,
                  capabilities={"drop": ["ALL"]}), resources=dict(limits=budget, requests=budget.copy()))
    pod = dict(os={"name": "linux"}, serviceAccountName=kube.WORKER,
               automountServiceAccountToken=False, enableServiceLinks=False, restartPolicy="Never",
               terminationGracePeriodSeconds=10, containers=[worker],
               securityContext=dict(security, supplementalGroupsPolicy="Strict"),
               nodeSelector={"kubernetes.io/os": "linux", "kubernetes.io/arch": arch})
    meta = dict(labels={"app.kubernetes.io/name": "mog-contingency"},
                annotations={kube.GROUP + "/study-sha256": study_id})
    spec = dict(suspend=True, completions=1, parallelism=1, backoffLimit=0, activeDeadlineSeconds=60,
                template=dict(metadata=meta, spec=pod))
    items.append(kube.resource("batch/v1", "Job", "compare", namespace, spec=spec))
    return dict(apiVersion="v1", kind="List", items=items)


def check_job(raw, image, arch, request):
    expected = render(image, arch, request)
    require(encode(expected) == encode(decode(raw, 64 * 1024)), "different-workload")
    annotations = expected["items"][-1]["spec"]["template"]["metadata"]["annotations"]
    return dict(bundle_sha256=model.digest(expected), image=image, arch=arch,
                namespace=expected["items"][0]["metadata"]["name"], suspended=True,
                study_sha256=annotations[kube.GROUP + "/study-sha256"], operational_authority=False,
                authenticated=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for key in ("image", "check-image", "job", "check-job"):
        cmd = commands.add_parser(key, allow_abbrev=False)
        cmd.add_argument("--arch", required=True, choices=catalog.PYTHON)
        cmd.add_argument("--method", choices=model.METHODS, default="reference")
        if key in ("image", "check-image"):
            cmd.add_argument("--cache", required=True, type=Path)
            if key == "image":
                cmd.add_argument("--output", required=True, type=Path)
            else:
                cmd.add_argument("--archive", required=True, type=Path)
                cmd.add_argument("--image", help="also require this platform manifest digest")
        else:
            cmd.add_argument("--image", required=True)
            cmd.add_argument("--compute-kw", type=int, default=1200)
            cmd.add_argument("--spread-kw", type=int, default=50)
    options = parser.parse_args()
    try:
        if options.command == "image":
            result = build(options.cache, options.output, options.arch, options.method)
        elif options.command == "check-image":
            result = check_image(options.cache, options.archive, options.arch, options.method,
                                 options.image)
        else:
            request = model.parameters(options.compute_kw, options.spread_kw, options.method)
            if options.command == "check-job":
                result = check_job(sys.stdin.buffer.read(64 * 1024 + 1), options.image,
                                   options.arch, request)
            else:
                result = render(options.image, options.arch, request)
        print(encode(result).decode("ascii"))
        return 0
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, IndexError):
        print("Withheld. Check paths, pins, options and workload.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
