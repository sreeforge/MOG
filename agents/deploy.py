"""Build from the verified Python base or render a suspended Job. No cluster client."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from lfe import bases, catalog, evidence, kubernetes, layers, oci, study, supply
from lfe.catalog import HEX, ROOT, decode, encode, require, sha
from . import context, decision, hosts, plan

ENTRY = [hosts.INTERPRETER, "-I", "-B", "-S", hosts.SCRIPT]
MEMORY_MIB = 256


def application():
    """Only reviewed files. Recipe source is needed to recompute observation identities."""
    paths = {"LICENSE", "batch/__init__.py", "batch/offline_image.py", "electrical/__init__.py",
             "electrical/radial.py", "lfe/catalog.json", "lfe/labs.json", "lfe/expected.json",
             "lfe/amd64/inputs.json", "lfe/checks/__init__.py", "lfe/checks/feeder.py"}
    for module in ("__init__", "__main__", "entry", "context", "decision", "screen",
                   "model", "evaluate", "mcp", "hosts", "plan", "report"):
        paths.add(f"agents/{module}.py")
    for module in ("__init__", "bases", "catalog", "compose", "events", "evidence", "intervals",
                   "kubernetes", "layers", "oci", "parameters", "reference", "release", "routing",
                   "study", "supply", "worker"):
        paths.add(f"lfe/{module}.py")
    for project in catalog.select(["all"]):
        _, lock = catalog.recipe(project)
        paths.add(f"lfe/locks/{project}.json")
        paths.update(path for path, _ in catalog.code_files(project, lock))
    for name in sorted(paths):
        path = ROOT / name
        require(path.is_file() and path.resolve() == path and path.is_relative_to(ROOT),
                "invalid-code-file")
        yield name, path.read_bytes()


def build(cache, output, arch):
    cache = supply.directory(cache)
    output = Path(output).absolute()
    supply.directory(output.parent)
    require(not output.exists() and not output.is_symlink(), "new-output-required")
    platform, blobs, ids = bases.cached_base(cache, "python", arch)
    runtime = dict(User="65532:65532", WorkingDir="/opt/mog", Entrypoint=ENTRY, Cmd=["run"],
                   Env=["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "TZ=UTC"])
    with TemporaryDirectory(dir=output.parent) as tmp:
        payload = Path(tmp) / "study.tar.gz"
        inventory = {}
        with layers.layer(payload, arch) as layer:
            for name, data in application():
                layer.put("opt/mog/" + name, data)
                inventory[name] = sha(data)
        image = oci.assemble("agent-study", platform, [*blobs, payload],
                             [*ids, layers.unpacked_hash(payload)], output, runtime,
                             source=catalog.PYTHON[arch])
    return dict(image, base=catalog.PYTHON[arch], code_sha256=sha(encode(inventory)),
                files=len(inventory), mode="synthetic", operational_authority=False)


def pinned(image):
    require(type(image) is str, "invalid-image")
    path, _, digest = image.partition("@sha256:")
    require(kubernetes.prefix(path) and HEX.fullmatch(digest) and digest != "0" * 64,
            "digest-required")
    return image


def host_recipe(image, base):
    """Add reviewed source to a Python-capable harness. Preserve its default user and startup."""
    require(pinned(image) != pinned(base), "different-images-required")
    return (f"FROM {image} AS mog\nFROM {base}\n"
            "COPY --from=mog --chown=0:0 /opt/mog/ /opt/mog/")


def render(image, arch, raw):
    pinned(image)
    require(arch in catalog.PYTHON, "invalid-worker")
    fingerprint = sha(raw)
    report = plan.execute(raw, fingerprint)
    namespace = "mog-study-" + sha(encode([image, arch, fingerprint]))[:16]
    items = list(kubernetes.base_resources(namespace, 1, 1, MEMORY_MIB))
    items.append(kubernetes.resource("v1", "ConfigMap", "study", namespace, immutable=True,
                                     data={plan.FILENAME: raw.decode("ascii")}))
    security = dict(runAsNonRoot=True, runAsUser=65532, runAsGroup=65532,
                    seccompProfile={"type": "RuntimeDefault"})
    resources = {"cpu": "1", "memory": f"{MEMORY_MIB}Mi", "ephemeral-storage": "256Mi"}
    worker = dict(name="review", image=image, imagePullPolicy="Never", command=ENTRY.copy(),
                  args=["batch", "--plan-sha256", fingerprint],
                  securityContext=dict(**security, privileged=False, allowPrivilegeEscalation=False,
                                       readOnlyRootFilesystem=True, capabilities={"drop": ["ALL"]}),
                  resources=dict(limits=resources, requests=resources.copy()),
                  volumeMounts=[dict(name="plan", mountPath=plan.FOLDER, readOnly=True)])
    pod = dict(os={"name": "linux"}, serviceAccountName=kubernetes.WORKER, automountServiceAccountToken=False,
               enableServiceLinks=False, restartPolicy="Never", terminationGracePeriodSeconds=10,
               securityContext=security, containers=[worker], volumes=[dict(name="plan",
               configMap=dict(name="study", defaultMode=0o444))],
               nodeSelector={"kubernetes.io/os": "linux", "kubernetes.io/arch": arch})
    metadata = dict(labels={"app.kubernetes.io/name": "mog-study"},
                    annotations={kubernetes.GROUP + "/expected-review": report["review_sha256"]})
    spec = dict(suspend=True, completions=1, parallelism=1, backoffLimit=0, activeDeadlineSeconds=60,
                template=dict(metadata=metadata, spec=pod))
    items.append(kubernetes.resource("batch/v1", "Job", "review", namespace, spec=spec))
    return dict(apiVersion="v1", kind="List", items=items)


def job(args):
    from lfe import events

    event = None

    if args.event_file is not None or args.event_id is not None:
        require(args.event_file is not None and args.event_id is not None
                and args.study is None and args.records is None, "event-and-key-required")
        with args.event_file.open("rb") as stream:
            value = events.unpack(args.event_id, stream.read(events.MAX_EVENT + 1))
        event = dict(key=args.event_id, value=value)
    elif args.study is not None or args.records is not None:
        require(args.study is not None and args.records is not None, "study-and-records-required")
        doc = study.read_study(args.study)
        with args.records.open("rb") as stream:
            key, data = events.pack(doc["projects"], evidence.read_records(stream), study=doc)
        event = dict(key=key, value=decode(data))
    requests = None
    if args.nomination:
        require(len(args.nomination) <= 2, "request-count")
        requests = []
        for path in args.nomination:
            with path.open("rb") as stream:
                requests.append(decode(stream.read(4097), 4096))
    return render(args.image, args.arch, plan.prepare(
        alternate=args.alternate, profile=args.profile, age_s=args.age_s, event=event,
        advisor=args.advisor, requests=requests, trial=args.trial))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    host = commands.add_parser("host-recipe", allow_abbrev=False)
    host.add_argument("--image", required=True, help="pinned agent study image")
    host.add_argument("--base", required=True, help="pinned host image with Python and SQLite")
    for key in ("fetch-base", "image", "job", "check-job"):
        cmd = commands.add_parser(key, allow_abbrev=False)
        cmd.add_argument("--arch", required=True, choices=catalog.PYTHON)
        if key in ("image", "fetch-base"):
            cmd.add_argument("--cache", type=Path, required=True)
        if key == "image":
            cmd.add_argument("--output", type=Path, required=True)
        if key in ("job", "check-job"):
            cmd.add_argument("--image", required=True)
            cmd.add_argument("--study", type=Path)
            cmd.add_argument("--records", type=Path)
            cmd.add_argument("--event-file", type=Path)
            cmd.add_argument("--event-id")
            cmd.add_argument("--alternate", action="store_true")
            selection = cmd.add_mutually_exclusive_group()
            selection.add_argument("--profile", choices=context.PROFILES, default="shared")
            selection.add_argument("--trial", type=int)
            cmd.add_argument("--age-s", type=int, default=0)
            group = cmd.add_mutually_exclusive_group()
            group.add_argument("--advisor", choices=decision.ADVISORS)
            group.add_argument("--nomination", action="append", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "host-recipe":
            print(host_recipe(args.image, args.base))
            return 0
        if args.command in ("job", "check-job"):
            result = job(args)
            if args.command == "check-job":
                # Recreate from separately supplied operator inputs. Never trust the
                # image, plan digest or workload fields inside a transported document.
                candidate = decode(sys.stdin.buffer.read(2 * 1024**2 + 1), 2 * 1024**2)
                require(encode(result) == encode(candidate), "different-workload")
                result = dict(bundle_sha256=sha(encode(result)), image=args.image, arch=args.arch,
                              namespace=result["items"][0]["metadata"]["name"], suspended=True,
                              operational_authority=False, authenticated=False)
        elif args.command == "image":
            result = build(args.cache, args.output, args.arch)
        else:
            cache = supply.directory(args.cache, create=True)
            result = supply.registry(cache, "python", True, args.arch)
        print(encode(result).decode("ascii"))
        return 0
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError, IndexError):
        print("Withheld. Check the selected source, cache, destination and image pins.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
