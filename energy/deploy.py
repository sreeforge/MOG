"""Assemble a bounded worker from local verified inputs and render suspended Jobs only."""
import argparse
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from contingency import continuity, model as outage
from contingency.deploy import pinned_digest
from electrical.native import PINS as GRID_PINS
from lfe import bases, catalog, kubernetes as kube, layers, oci, supply
from lfe.catalog import ROOT, decode, encode, require, sha
from review.core import digest, instant
from . import entry, examples, feeder, model, optimization, study

ENTRY = ["/usr/local/bin/python3", "-I", "-B", "-S", "/opt/mog/energy/entry.py"]
FILES = tuple(sorted(set(outage.FILES) | set(continuity.FILES) | set(study.SOURCES) | {
    "markets/__init__.py", "markets/clock.json", "review/__init__.py",
    "energy/entry.py", "energy/examples.py", "energy/report.py", "energy/__main__.py",
    "energy/optimization.py",
}))


def application(arch, engine):
    require(arch in catalog.PYTHON and engine in entry.ENGINES, "unsupported-worker")
    for name in FILES:
        f = ROOT / name
        require(f.is_file() and f.resolve() == f and f.is_relative_to(ROOT), "untrusted-program")
        yield name, f.read_bytes()
    yield "engine.json", encode(dict(arch=arch, engine=engine))


def wheels(arch, engine):
    require(arch in catalog.PYTHON and engine in entry.ENGINES, "unsupported-worker")
    if engine == "planner":
        return {}
    project, pins = (("flexmeasures", optimization.PINS) if engine == "highs"
                     else ("power-grid-model", GRID_PINS))
    rows = layers.artifacts(catalog.recipe(project, arch)[1], arch)
    names = {k + "-" + v for k, v in pins.items()}
    require(names <= rows.keys(), "unavailable-pins")
    return {name: rows[name] for name in sorted(names)}


def build(cache, output, arch, engine):
    cache = supply.directory(cache)
    output = Path(output).absolute()
    supply.directory(output.parent)
    require(not output.exists() and not output.is_symlink(), "new-output-required")
    pins = wheels(arch, engine)
    platform, blobs, ids = bases.cached_base(cache, "python", arch)
    args = (["loop", "--pgm"] if engine == "pgm" else
            [entry.COMMAND[engine], "--example", "home", "--output", "json"])
    runtime = dict(User="65532:65532", WorkingDir="/opt/mog", Entrypoint=ENTRY.copy(), Cmd=args,
                   Env=["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "TZ=UTC",
                        "OPENBLAS_NUM_THREADS=1", "MKL_NUM_THREADS=1", "OMP_NUM_THREADS=1"])
    inventory = {}
    with TemporaryDirectory(dir=output.parent) as tmp:
        payload = Path(tmp) / "worker.gz"
        with layers.layer(payload, arch) as layer:
            for name, raw in application(arch, engine):
                layer.put("opt/mog/" + name, raw)
                inventory[name] = sha(raw)
            for item in pins.values():
                layer.wheel(layers.verified(cache, item))
        archive = Path(tmp) / "worker.tar"
        image = oci.assemble("energy", platform, [*blobs, payload],
                             [*ids, layers.unpacked_hash(payload)], archive, runtime,
                             source=catalog.PYTHON[arch])
        archive.chmod(0o600)
        os.link(archive, output)
    return dict(image, base=catalog.PYTHON[arch], engine=engine, code_sha256=digest(inventory),
                files=inventory, wheels={k: v["sha256"] for k, v in pins.items()},
                mode="synthetic", operational_authority=False)


def check_image(cache, archive, arch, engine, image=None):
    archive = Path(archive).absolute()
    supply.directory(archive.parent)
    require(archive.is_file() and not archive.is_symlink(), "invalid-archive")
    with TemporaryDirectory(dir=archive.parent) as scratch:
        expected = build(cache, Path(scratch) / "compare.tar", arch, engine)
        require(archive.stat().st_size == expected["bytes"]
                and "sha256:" + layers.file_hash(archive) == expected["tar"], "different-archive")
    if image is not None:
        require(pinned_digest(image) == expected["manifest"], "different-manifest")
    return dict(expected, byte_match=True, authenticated=False, image=image)


def render(image, arch, engine, request=None, at=None):
    """No deployment. Only synthetic planning inputs can be placed in a ConfigMap."""
    pinned_digest(image)
    require(arch in catalog.PYTHON and engine in entry.ENGINES, "unsupported-worker")
    if engine == "pgm" and request is None:
        require(at is None, "fixed-loop-clock")
        expected = digest(continuity.scenario("pgm"))
    else:
        model.validate(request)
        if engine == "highs":
            optimization.setup(study.plan(request, at))
        if engine == "pgm":
            feeder.verify_ready(study.plan(request, at))
        expected = digest(request)
    clock_args = [] if at is None else [str(instant(at))]
    namespace = "mog-energy-" + digest([image, arch, engine, expected, *clock_args])[:16]
    items = list(kube.base_resources(namespace, 1, 1, 256))
    security = dict(runAsNonRoot=True, runAsUser=65532, runAsGroup=65532,
                    seccompProfile={"type": "RuntimeDefault"})
    budget = {"cpu": "1", "memory": "256Mi", "ephemeral-storage": "256Mi"}
    worker = dict(name="study", image=image, imagePullPolicy="Never", command=ENTRY.copy(),
                  args=["--cluster-study", arch, engine, expected, *clock_args],
                  securityContext=dict(security, privileged=False, allowPrivilegeEscalation=False,
                                       readOnlyRootFilesystem=True, capabilities={"drop": ["ALL"]}),
                  resources=dict(limits=budget, requests=budget.copy()))
    pod = dict(os={"name": "linux"}, serviceAccountName=kube.WORKER,
               automountServiceAccountToken=False, enableServiceLinks=False, restartPolicy="Never",
               terminationGracePeriodSeconds=10, containers=[worker],
               securityContext=dict(security, supplementalGroupsPolicy="Strict"),
               nodeSelector={"kubernetes.io/os": "linux", "kubernetes.io/arch": arch})
    if request is not None:
        items.append(kube.resource("v1", "ConfigMap", "scenario", namespace, immutable=True,
                                   data={"request.json": encode(request).decode("ascii")}))
        worker["volumeMounts"] = [dict(name="scenario", mountPath=kube.PLAN, readOnly=True)]
        pod["volumes"] = [dict(name="scenario", configMap=dict(name="scenario", defaultMode=0o444,
                               items=[dict(key="request.json", path="request.json")]))]
    meta = dict(labels={"app.kubernetes.io/name": "mog-energy"},
                annotations={kube.GROUP + "/request-sha256": expected})
    spec = dict(suspend=True, completions=1, parallelism=1, backoffLimit=0, activeDeadlineSeconds=60,
                template=dict(metadata=meta, spec=pod))
    items.append(kube.resource("batch/v1", "Job", "study", namespace, spec=spec))
    return dict(apiVersion="v1", kind="List", items=items)


def check_job(raw, image, arch, engine, request=None, at=None):
    expected = render(image, arch, engine, request, at)
    require(encode(decode(raw, 128 * 1024)) == encode(expected), "different-workload")
    job = expected["items"][-1]
    return dict(bundle_sha256=digest(expected), image=image, arch=arch, engine=engine,
                request_sha256=job["spec"]["template"]["spec"]["containers"][0]["args"][3], as_of=at,
                namespace=job["metadata"]["namespace"], suspended=True, operational_authority=False,
                authenticated=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for key in ("image", "check-image", "job", "check-job"):
        cmd = commands.add_parser(key, allow_abbrev=False)
        cmd.add_argument("--arch", required=True, choices=catalog.PYTHON)
        cmd.add_argument("--engine", choices=entry.ENGINES, default="planner")
        if key in ("image", "check-image"):
            cmd.add_argument("--cache", required=True, type=Path)
            if key == "image":
                cmd.add_argument("--output", required=True, type=Path)
            else:
                cmd.add_argument("--archive", required=True, type=Path)
                cmd.add_argument("--image", help="also require this platform manifest digest")
        else:
            cmd.add_argument("--image", required=True)
            cmd.add_argument("--as-of", type=int, help="source evaluation time, Unix seconds")
            source = cmd.add_mutually_exclusive_group()
            source.add_argument("--example", choices=examples.EXAMPLES)
            source.add_argument("--input", type=Path, help="trusted path to a synthetic v1 request")
    argv = sys.argv[1:] if argv is None else argv
    options = parser.parse_args(argv)
    try:
        flags = [x.partition("=")[0] for x in argv if x.startswith("--")]
        require(len(set(flags)) == len(flags), "duplicate-argument")
        if options.command == "image":
            result = build(options.cache, options.output, options.arch, options.engine)
        elif options.command == "check-image":
            result = check_image(options.cache, options.archive, options.arch, options.engine,
                                 options.image)
        else:
            if options.input:
                path = options.input.absolute()
                require(path.resolve() == path and path.is_file(), "invalid-request-path")
                with path.open("rb") as stream:
                    request = decode(stream.read(model.MAX_INPUT + 1), model.MAX_INPUT)
            elif options.example:
                request = examples.example(options.example)
            else:
                request = None
            args = (options.image, options.arch, options.engine, request, options.as_of)
            if options.command == "check-job":
                result = check_job(sys.stdin.buffer.read(128 * 1024 + 1), *args)
            else:
                result = render(*args)
        sys.stdout.buffer.write(encode(result) + b"\n")
        return 0
    except (ValueError, KeyError, TypeError, AttributeError, OSError, ArithmeticError, IndexError):
        print("Withheld. Check cache, paths, architecture, image, input and workload.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
