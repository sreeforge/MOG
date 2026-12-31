"""Reconcile independent selections without changing or reissuing worker receipts."""
from copy import deepcopy

from . import compose, evidence, report, routing, study
from .catalog import catalog, encode, require, select, sha


def subset(doc, names):
    """Create an independent study using only the assumptions needed by this selection."""
    parent = study.check_study(doc)
    names = select(names)
    require(set(names) <= set(parent["projects"]), "outside-parent-study")
    part = study.template(names)
    part["parameters"] = {key: deepcopy(parent["parameters"][key]) for key in study.fields(names)}
    return study.check_study(part)


def check_inputs(doc, observations):
    """Check every copy before counting a shared signal once."""
    published, projects = {}, {}
    for key in study.ordered(doc["projects"]):
        expected = study.task(doc, key, ports=published)
        copies = observations[key]
        # A stable representative is sufficient for the calculation. Retain the
        # digest and platform of every original receipt separately in the report.
        row = min(copies, key=lambda item: item[1]["record_sha256"])[1]
        for original, other in copies:
            supplied = study.task(original, key)
            require(encode(supplied["parameters"]) == encode(expected["parameters"]), "different-task-inputs")
            require(encode(other["result"]) == encode(row["result"]), "shared-result-disagreement")
        for port, value in routing.publish(key, row["result"]):
            if port in published:
                require(encode(published[port]["value"]) == encode(value), "conflicting-publishers")
            published[port] = {"value": value, "source": key}
        projects[key] = row
    return projects


def reconcile(parts, *, shared=None):
    """A candidate study and a comparison over the original observations."""
    inputs, copies, sources = {}, {}, {}
    allowed = set() if shared is None else set(select(shared))
    require(not allowed or "all" not in shared, "name-each-shared-project")
    limit = len(catalog())
    for doc, records in parts:
        require(len(sources) < limit, "too-many-studies")
        names = study.check_study(doc)["projects"]
        require((copies.keys() & names) <= allowed, "overlapping-projects")
        for field, value in doc["parameters"].items():
            prior = inputs.setdefault(field, deepcopy(value))
            require(encode(prior) == encode(value), "conflicting-study-inputs")
        rows = list(records)
        checked = evidence.compose(names, rows, study=doc)
        digest = checked["study_sha256"]
        require(digest not in sources, "duplicate-study")
        sources[digest] = {"comparison_sha256": checked["comparison_sha256"], "records": checked["records"]}
        if allowed:
            sources[digest]["architectures"] = {r["project"]: r["architecture"] for r in rows}
        for row in rows:
            copies.setdefault(row["project"], []).append((doc, row))
    require(len(sources) >= 2, "multiple-studies-required")
    require({k for k, group in copies.items() if len(group) > 1} == allowed, "missing-shared-project")
    combined = study.template(sorted(copies))
    combined["parameters"] = inputs
    study.check_study(combined)
    projects = check_inputs(combined, copies)
    summary = compose.compare({key: row["result"] for key, row in projects.items()})
    result = dict(revision="mog.lfe-combination/v1", mode="synthetic", operational_authority=False,
                  authenticated=False, verification="separate-studies-match", sources=sources,
                  architectures={k: row["architecture"] for k, row in projects.items()},
                  proposed_study=combined, proposed_study_sha256=sha(encode(combined)), **summary)
    if allowed:
        platforms = {k: sorted({row["architecture"] for _, row in group}) for k, group in copies.items()}
        result.update(revision="mog.lfe-combination/v2", shared=sorted(allowed), architectures=platforms)
    return dict(result, combination_sha256=sha(encode(result))), [projects[k] for k in sorted(projects)]


def read(pairs):
    """Keep each input file paired with its own complete selection."""
    require(2 <= len(pairs) <= len(catalog()), "invalid-study-count")
    for study_path, results_path in pairs:
        doc = study.read_study(study_path)
        with results_path.open("rb") as stream:
            yield doc, list(evidence.read_records(stream))


def render(pairs, output, *, expect=None, proofs=None, shared=None):
    parts = list(read(pairs))
    result, rows = reconcile(parts, shared=shared)
    if expect is not None:
        require(encode(study.read_study(expect)) == encode(result["proposed_study"]),
                "different-combined-study")
    if proofs is not None:
        from . import attestation
        require(expect is not None, "expected-study-required")
        checked = attestation.sources(parts, proofs)
        for digest, value in checked.items():
            source = result["sources"][digest]
            require(source["comparison_sha256"] == value["comparison_sha256"], "different-receipts")
            source["signed_collection_sha256"] = value["statement_sha256"]
        result["verification"] = "signed-exports-and-parent-match"
        result["raw_cluster_captures_checked"] = False
        del result["combination_sha256"]
        result["combination_sha256"] = sha(encode(result))
    if output == "json":
        return result
    doc = result["proposed_study"]
    if output == "study":
        return doc
    require(output == "markdown", "unknown-output")
    lines = ["# Combined synthetic LF Energy results", "",
             "The source studies ran separately. Their original observations agree with the shared inputs. "
             "The proposed study still needs its own run. This check cannot authenticate an execution "
             "or authorize field use.", ""]
    if proofs is not None:
        lines.extend(["The release signatures and collector statement for every source verified. "
                      "The raw cluster snapshots remained with the collectors. The aggregate is unsigned.", ""])
    platforms = None
    if shared:
        platforms = result["architectures"]
        lines.extend(["Each shared measurement counts once. All copies agree at the reported precision.", ""])
        for key in result["shared"]:
            count = sum(key in value["records"] for value in result["sources"].values())
            lines.append(f"- {key} appeared in {count} distinct studies")
        lines.append("")
    lines.extend(report.measurements(doc["projects"], rows, result, platforms=platforms))
    lines.extend(["## Source studies", ""])
    for digest, source in sorted(result["sources"].items()):
        lines.append("- " + ", ".join(sorted(source["records"])))
        lines.append(f"  - Study SHA-256 `{digest}`")
        lines.append(f"  - Comparison SHA-256 `{source['comparison_sha256']}`")
        if proofs is not None:
            lines.append(f"  - Signed collection SHA-256 `{source['signed_collection_sha256']}`")
    lines.extend(["", "## Proposed selection", "",
                  f"- Proposed study SHA-256 `{result['proposed_study_sha256']}`",
                  f"- Combination SHA-256 `{result['combination_sha256']}`"])
    return "\n".join(lines)
