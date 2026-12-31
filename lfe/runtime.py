"""Execute verified archives one at a time. Return nothing until all results agree."""
from pathlib import Path
from tempfile import TemporaryDirectory

from . import apple, compose, evidence, podman, release, routing, supply
from .catalog import require, select
from .routing import Pipeline
from .study import check_study, ordered, task


def launcher(names, engine, cache, images, media=None):
    require(engine in ("apple", "podman"), "unsupported-runtime")
    require(sum(x is not None for x in (cache, images, media)) == 1, "choose-image-source")
    if engine == "apple":
        apple.available()
        execute, arch = apple.execute, "arm64"
    else:
        execute, arch = podman.execute, podman.available()
    if images is not None:
        images = supply.directory(images)
        for key in names:
            release.verify_image(key, images / (key + ".tar"), arch)
    elif cache is not None:
        cache = supply.directory(cache)
        for key in names:
            release.release(key, arch)
        supply.prepare(names, cache, arch=arch)

    def launch(key, request, **options):
        if media is not None:
            with media(key, arch) as archive:
                return execute(key, archive, request, **options)
        if images is not None:
            return execute(key, images / (key + ".tar"), request, **options)
        with TemporaryDirectory(prefix="mog-run-", dir=cache) as folder:
            release.package(key, cache, folder, arch=arch)
            return execute(key, Path(folder) / (key + ".tar"), request, **options)

    return launch, arch


def replay(database, key, *, engine, cache=None, images=None, media=None):
    from . import depot, events

    with events.local(database, existing=True) as journal:
        payload = journal.lookup(key)
    depot.case(key, payload)
    launch, arch = launcher([depot.LAB], engine, cache, images, media)
    result = launch(depot.LAB, None, event=(key, payload))
    return depot.verify(arch, key, payload, result)


def saved(study, path):
    """Check each prior receipt before starting any runtime, even for a later step."""
    rows = {}
    with path.open("rb") as source:
        for record in evidence.read_records(source):
            require(type(record) is dict and record.get("project") in study["projects"], "unexpected-observation")
            key = record["project"]
            require(key not in rows, "duplicate-observation")
            routing.verify(task(study, key), record)
            rows[key] = record
    require(0 < len(rows) < len(study["projects"]), "partial-results-required")
    return rows


def study_run(doc, engine, cache, images, only, resume, media):
    require(only is None or resume is None, "conflicting-run-options")
    names = doc["projects"]
    prior = saved(doc, resume) if resume is not None else {}
    needed = select(only) if only is not None else [k for k in names if k not in prior]
    require(set(needed) <= set(names), "unselected-component")
    launch, arch = launcher(needed, engine, cache, images, media)

    def execute(request):
        row = launch(request["project"], request)
        require(type(row) is dict and row.get("architecture") == arch, "unexpected-architecture")
        return row

    if only is not None and needed != names:
        # Project the original study into independent tasks. Never mint a new
        # study or assign the whole comparison digest to a partial set.
        records = []
        for key in ordered(needed):
            request = task(doc, key)
            row = execute(request)
            routing.verify(request, row)
            records.append(row)
        compose.compare({r["project"]: r["result"] for r in records})
        return records

    pipeline = Pipeline(doc)
    while request := pipeline.next_task():
        key = request["project"]
        pipeline.accept(prior[key] if key in prior else execute(request))
    pipeline.report()
    return list(pipeline.records.values())


def run(names, *, engine, cache=None, images=None, study=None, only=None, resume=None, media=None):
    names = select(names, labs=study is None)
    if study is not None:
        return study_run(check_study(study, names), engine, cache, images, only, resume, media)
    require(only is None and resume is None, "study-required")
    launch, arch = launcher(names, engine, cache, images, media)
    records = []
    for key in names:
        result = launch(key, None)
        require(evidence.verify(result) == key and result["architecture"] == arch, "unexpected-result")
        records.append(result)
    evidence.compose(names, records)
    return records
