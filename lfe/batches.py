"""Release disjoint groups of independent Kubernetes Jobs for a signed study."""
from . import compatibility, compose, evidence, kubernetes, observed, routing, study
from .catalog import ARCH, encode, require, select, sha


def schedule(names, parallelism, doc=None):
    """Keep the canonical order. End a group before any consumer of an earlier member."""
    names = select(names)
    require(type(parallelism) is int and 1 <= parallelism <= len(names), "invalid-concurrency")
    routes = {}
    if doc is not None:
        study.check_study(doc, names)
        routes = compatibility.connections(doc)["routes"]
    groups = []
    for key in study.ordered(names):
        producers = set(routes.get(key, {}).values())
        if not groups or len(groups[-1]) == parallelism or producers.intersection(groups[-1]):
            groups.append([])
        groups[-1].append(key)
    return dict(revision="mog.lfe-batches/v1", mode="synthetic", operational_authority=False,
                parallelism=parallelism, study_sha256=sha(encode(doc)) if doc else None, batches=groups)


def completed(rows, previous, current, arch, doc):
    """A retry can include finished members of the current group, in any completion order."""
    by_name = {}
    for row in rows:
        require(type(row) is dict and row.get("architecture") == arch, "prior-receipts")
        key = row.get("project")
        require(type(key) is str and key not in by_name and key in previous + current, "unexpected-observation")
        by_name[key] = row
    require(all(k in by_name for k in previous), "incomplete-prior-batch")
    remaining = [k for k in current if k not in by_name]
    require(remaining, "finished-batch")
    done = [k for k in previous + current if k in by_name]
    if by_name and doc is None:
        evidence.compose(done, by_name.values())
    elif by_name:
        pipeline = routing.Pipeline(doc)
        for k in previous:
            pipeline.accept(by_name[k])
        # No dependency may run within the current group. Use only results
        # of earlier groups as inputs, even when handling a partial retry.
        for k in current:
            if k in by_name:
                routing.verify(study.task(doc, k, ports=pipeline.ports), by_name[k])
        compose.compare({k: row["result"] for k, row in by_name.items()})
    return done, remaining


def patches(names, registry, snapshot, receipts, batch, parallelism, *, doc=None, arch=ARCH):
    groups = schedule(names, parallelism, doc)["batches"]
    require(parallelism > 1, "parallel-review-only")
    require(type(batch) is int and 1 <= batch <= len(groups), "unknown-batch")
    previous = [k for group in groups[:batch - 1] for k in group]
    done, selected = completed(receipts, previous, groups[batch - 1], arch, doc)
    plan = kubernetes.render(names, registry, parallelism, study=doc, arch=arch)
    changes = observed.patch_set(plan, snapshot, done, selected)
    return dict(revision="mog.lfe-batch-release/v1", mode="synthetic", operational_authority=False,
                plan_sha256=sha(encode(plan)), batch=batch, parallelism=parallelism,
                namespace=plan["items"][0]["metadata"]["name"], patches=changes)
