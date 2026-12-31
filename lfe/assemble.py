"""Prepare synthetic study inputs before execution. Never transfer observations or approvals."""
from copy import deepcopy

from . import compatibility, study
from .catalog import catalog, encode, require, select, sha
from .parameters import FIELDS


def edge_template(names, edge):
    """Choose values near one end of the input ranges while preserving joint constraints."""
    require(edge in ("low", "high"), "unknown-edge")
    doc = study.template(names)
    values = doc["parameters"]
    for key in values:
        field = FIELDS[key]
        bound = field.low if edge == "low" else field.high
        values[key] = bound if field.length is None else [bound] * field.length

    # Keep each field identical across subsets, including subsets without the
    # project that needs the extra condition (such as variation for OpenSynth).
    if "readings_kwh" in values:
        if edge == "low":
            values["readings_kwh"][-1] += 1
        else:
            values["readings_kwh"][1] -= 1
    if "prices_eur_per_mwh" in values:
        prices = values["prices_eur_per_mwh"]
        values["prices_eur_per_mwh"] = [p + (i if edge == "low" else -i) for i, p in enumerate(prices)]
    if "peaks_a" in values:
        peaks = values["peaks_a"]
        start = peaks[0] if edge == "low" else peaks[0] - len(peaks) + 1
        values["peaks_a"] = list(range(start, start + len(peaks)))
    if "first_isp" in values:
        values["first_isp"] = 1  # The longest 96-interval request needs the full day.
    return study.check_study(doc)


def assemble(sources, *, add=None, drop=None, fill="standard", review=False):
    """Keep every supplied value needed by the new selection. No input takes precedence."""
    require(fill in ("standard", "alternate"), "unknown-fill")
    require(1 <= len(sources) <= len(catalog()), "study-count")
    inputs, owners, references = {}, {}, {}
    for source in sources:
        study.check_study(source)
        digest = sha(encode(source))
        if digest in inputs:
            continue
        inputs[digest] = source["projects"]
        for project in source["projects"]:
            owners.setdefault(project, []).append(digest)
        for field, value in source["parameters"].items():
            references.setdefault(field, {})[digest] = value

    previous = set(owners)
    plus = set(select(add)) if add is not None else set()
    minus = set(select(drop)) if drop is not None else set()
    require(not minus.intersection(plus), "conflicting-project-selection")
    require(minus <= previous, "remove-unknown-project")
    names = sorted(previous.union(plus) - minus)
    require(names, "empty-selection")
    doc = study.template(names, alternate=fill == "alternate")
    introduced = []
    for field in doc["parameters"]:
        if field not in references:
            introduced.append(field)
            continue
        given = references[field].values()
        require(len({encode(value) for value in given}) == 1, "conflict-" + field.replace("_", "-"))
        doc["parameters"][field] = deepcopy(next(iter(given)))
    study.check_study(doc)
    if not review:
        return doc

    chosen = set(names)
    fields = set(doc["parameters"])
    summary = dict(revision="mog.lfe-assembly/v1", mode="synthetic", operational_authority=False,
                   source_projects=inputs, projects=names, added=sorted(chosen - previous), removed=sorted(minus),
                   shared=sorted(k for k in names if len(owners.get(k, [])) > 1),
                   retained={k: sorted(references[k]) for k in fields.intersection(references)},
                   dropped_fields=sorted(references.keys() - fields), example_fields=introduced,
                   example_set=fill if introduced else None, study_sha256=sha(encode(doc)),
                   connections=compatibility.connections(doc))
    return dict(summary, assembly_sha256=sha(encode(summary)))
