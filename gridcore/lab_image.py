"""Build separate, finite qualification images offline. No listener or guest on the host."""
import argparse
import sys

from lfe import bases, catalog, layers, oci
from lfe.catalog import encode, require
from . import image, settings
from .lab_entry import LABS

EXTRA = {
    "transport": {"gridcore/transport_lab.py", "gridcore/browser_lab.py"},
    "postgres": {"gridcore/qualification.py", "gridcore/planning.sql", "gridcore/verify_sequences.sql",
                 "postgres/qualification.py", "postgres/schema.sql", "gridcore/replication_lab.py",
                 "gridcore/transport_lab.py", "gridcore/browser_lab.py"},
    "kafka": {"gridcore/relay.py", "gridcore/kafka_lab.py", "postgres/qualification.py",
              "lfe/checks/__init__.py", "lfe/checks/broker.py", "lfe/compose.py",
              "lfe/events.py", "lfe/evidence.py"},
}


def inputs(arch, profile):
    require(arch in catalog.PYTHON and profile in LABS, "unknown-profile")
    selected = bases.definitions(arch)
    if profile != "postgres":
        selected = {"python": selected["python"]}
    if profile == "kafka":
        available = layers.artifacts(catalog.recipe("data-services", arch)[1], arch)
        jdk, = [name for name in available if name.startswith("OpenJDK21U-jdk_")]
        artifacts = {k: available[k] for k in (jdk, "kafka_2.13-4.4.0.tgz", "confluent-kafka-2.16.2")}
    else:
        artifacts = image.wheels(arch, "postgres" if profile == "postgres" else "sqlite")
    return dict(bases=selected, artifacts=artifacts, tests=list(LABS[profile]))


def build(cache, output, arch, profile):
    materials = inputs(arch, profile)
    pins = materials["artifacts"]
    files = tuple(sorted(set(image.FILES) | EXTRA[profile] | {"gridcore/lab_entry.py"}))
    project = "gridcore-test-" + profile
    database = profile == "postgres"
    runtime = oci.config(project, database)
    runtime.update(Entrypoint=[*image.ENTRY[:-1], "/opt/mog/gridcore/lab_entry.py", profile],
                   Cmd=["version"])
    meta = image._pack(cache, output, arch, project, runtime, files, pins, database=database)
    return dict(meta, revision="mog.private-lab-image/v1", profile=profile,
                tests=materials["tests"], python=catalog.PYTHON[arch],
                artifacts={k: v["sha256"] for k, v in pins.items()})


def verify(cache, archive, arch, profile):
    return image._compare(build, cache, archive, arch, profile)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("inputs", "build", "verify"))
    parser.add_argument("--arch", required=True, choices=tuple(catalog.PYTHON))
    parser.add_argument("--profile", required=True, choices=tuple(LABS))
    parser.add_argument("--cache")
    parser.add_argument("--archive")
    argv = sys.argv[1:] if argv is None else argv
    opts = parser.parse_args(argv)
    try:
        settings.unique_flags(argv)
        if opts.action == "inputs":
            require(opts.cache is None and opts.archive is None, "unexpected-path")
            result = inputs(opts.arch, opts.profile)
        else:
            require(opts.cache and opts.archive, "missing-path")
            action = build if opts.action == "build" else verify
            result = action(opts.cache, opts.archive, opts.arch, opts.profile)
        print(encode(result).decode())
        return 0
    except (KeyError, ValueError, OSError, TypeError):
        print("Withheld. Check the lab profile, pinned inputs and archive.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
