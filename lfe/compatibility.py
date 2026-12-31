"""Describe interfaces before running a study and compare verified results across platforms."""
from . import compose, evidence, reference, routing, study
from .catalog import PYTHON, encode, require, select, sha
from .parameters import PORTS


def connections(doc):
    """Describe possible routes using the same projections and publisher order as execution."""
    sequence = study.ordered(study.check_study(doc)["projects"])
    published = {}
    routes = {}
    projections = {}
    steps = {}
    for key in sequence:
        request = study.task(doc, key)
        # Only port names are exported here. No simulation or prediction is a worker receipt.
        sample = reference.answer(request)
        outputs = [name for name, _ in routing.publish(key, sample)]
        links = {port: published[port] for port in PORTS[key] if port in published}
        if links:
            routes[key] = links
        steps[key] = dict(parameters=study.fields([key]), consumes=list(PORTS[key]), produces=outputs)
        for name in outputs:
            published[name] = key
        for view, _ in compose.projections(key, sample):
            projections.setdefault(view, []).append(key)
    shared = {k: sorted(v) for k, v in projections.items() if len(v) > 1}
    return dict(revision="mog.lfe-connections/v1", mode="synthetic", operational_authority=False,
                executed=False, study_sha256=sha(encode(doc)), order=sequence, steps=steps,
                routes=routes, comparisons=shared)


def parity(names, datasets, *, doc=None, proofs=None):
    """Check both independent recipe identities and exact equality at the published precision."""
    names = select(names, labs=doc is None)
    require(set(datasets) == set(PYTHON), "both-platforms-required")
    outputs, comparisons, originals = {}, {}, {}
    for arch, records in datasets.items():
        rows = originals[arch] = list(records)
        require(all(type(row) is dict and row.get("architecture") == arch for row in rows), "receipt-platform")
        report = evidence.compose(names, rows, study=doc)
        comparisons[arch] = report["comparison_sha256"]
        outputs[arch] = {row["project"]: row["result"] for row in rows}
    canonical = encode(outputs["arm64"])
    require(canonical == encode(outputs["amd64"]), "platform-disagreement")
    result = dict(revision="mog.lfe-platform-comparison/v1", projects=names, mode="synthetic",
                  operational_authority=False, authenticated=False, verification="reported-values-match",
                  comparisons=comparisons, results_sha256=sha(canonical))
    if doc is not None:
        result["study_sha256"] = sha(encode(doc))
    if proofs is not None:
        from . import attestation
        exports = attestation.platforms(names, doc, originals, proofs)
        require(all(v["comparison_sha256"] == comparisons[k] for k, v in exports.items()), "different-receipts")
        result.update(revision="mog.lfe-platform-comparison/v2", verification="signed-exports-and-values-match",
                      raw_cluster_captures_checked=False, exports=exports)
    return result
