"""Replayable annotations over verified results. No database, clock, network or identity provider."""
from datetime import datetime, timezone
import re

from lfe.catalog import HEX, decode, encode, require, sha

REVISION = "mog.review/v1"
MAX_NOTES = 24
ACTIONS = {
    "propose": ("retain-for-study", "request-evidence", "dismiss"),
    "respond": ("agree", "challenge"),
    "note": ("assumptions", "limitations", "missing-data", "independent-check"),
}
ORIGINS = ("simulation", "user-input", "estimate", "reported-observation")
STATES = ("present", "unknown", "conflict", "missing", "revoked")


def digest(value):
    return sha(encode(value))


def token(value):
    require(type(value) is str and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", value),
            "invalid-identifier")
    return value


def instant(value):
    require(type(value) is int and 0 <= value <= 4102444800, "invalid-utc-second")
    return value


def source(role, reference, origin, recorded, expires, state="present"):
    require(origin in ORIGINS and state in STATES, "source-classification")
    require(instant(recorded) < instant(expires), "source-window")
    return dict(role=token(role), reference=token(reference), origin=origin,
                recorded=recorded, expires=expires, state=state)


def holds(sources, at, withdrawn=()):
    instant(at)
    reasons = []
    for item in sources:
        role = item["role"]
        if role in withdrawn:
            reasons.append([role, "withdrawn"])
        if item["state"] != "present":
            reasons.append([role, item["state"]])
        if at < item["recorded"]:
            reasons.append([role, "future"])
        elif at >= item["expires"]:
            reasons.append([role, "stale"])
    return sorted(reasons)


def subject(kind, method, inputs, report, facts, assets=(), links=(), *, missing_roles=()):
    """Trusted adapters supply reconstructed quantities and their locations in the report."""
    require(report["operational_authority"] is False, "unexpected-authority")
    output = digest(report)
    vertices = [{"id": "model", "type": "scenario", "sha256": digest(inputs)},
                {"id": "result", "type": "result", "sha256": output},
                {"id": "method", "type": "method", "version": method}]
    edges = [["model", "input-to", "method"], ["method", "produced", "result"]]
    for key, category in assets:
        uid = "asset/" + token(str(key))
        vertices.append(dict(id=uid, type=token(category)))
        edges.append([uid, "in", "model"])
    for left, relation, right in links:
        edges.append(["asset/" + str(left), token(relation), "asset/" + str(right)])
    ids = {n["id"] for n in vertices}
    require(len(ids) == len(vertices) and all(a in ids and b in ids for a, _, b in edges),
            "invalid-graph")
    citations = []
    for label, unit, pointer in facts:
        value = report
        for segment in pointer:
            value = value[segment]
        require(value is None or type(value) in (int, str, bool), "non-scalar-fact")
        citations.append(dict(label=label, value=value, unit=unit, result_sha256=output,
                              path=list(pointer)))
    return dict(kind=token(kind), model_sha256=digest(inputs), result_sha256=output,
                vertices=vertices, edges=edges, facts=citations,
                missing_roles=sorted({token(role) for role in missing_roles}))


def _issues(binding, sources, at, withdrawn=()):
    result = holds(sources, at, withdrawn)
    missing = binding["missing_roles"]
    require(set(missing) <= {s["role"] for s in sources}, "unknown-input-role")
    return sorted(result + [[role, "missing-data"] for role in missing])


def open_case(binding, sources, at, actor, scope):
    """Freeze source assertions and facts at capture. Actor and scope come from the host."""
    require(type(sources) is list and 1 <= len(sources) <= 12, "source-count")
    checked = []
    for s in sources:
        require(type(s) is dict and s.keys() ==
                {"role", "reference", "origin", "recorded", "expires", "state"}, "source-fields")
        checked.append(source(**s))
    require(len({s["role"] for s in checked}) == len(sources), "duplicate-source-role")
    base = dict(revision=REVISION, mode="synthetic", operational_authority=False,
                engineering_signoff=False, authenticated_by_record=False,
                scope=token(scope), actor=token(actor), captured=instant(at),
                binding=decode(encode(binding)), sources=checked, holds=_issues(binding, checked, at))
    return dict(base=base, notes=[], head=digest(base))


def _state(case, at):
    base, notes = case["base"], case["notes"]
    require(instant(at) >= (notes[-1]["at"] if notes else base["captured"]), "clock-regressed")
    pending = None
    withdrawn = set()
    for row in notes:
        if row["action"] == "propose":
            pending = row
        elif row["action"] == "respond":
            pending = None
        elif row["action"] == "withdraw":
            withdrawn.add(row["reason"])
            pending = None
    return pending, withdrawn, _issues(base["binding"], base["sources"], at, withdrawn)


def annotate(case, expected, actor, at, action, reason):
    """Append to an already verified case. Require explicit compare-and-swap at persistence."""
    require(case["head"] == expected, "stale-head")
    require(len(case["notes"]) < MAX_NOTES, "review-limit")
    require(type(action) is str and type(reason) is str, "review-fields")
    pending, withdrawn, issues = _state(case, at)
    held = issues or case["base"]["holds"]
    if action == "withdraw":
        require(reason in {s["role"] for s in case["base"]["sources"]} - withdrawn,
                "unknown-or-withdrawn-source")
    else:
        require(reason in ACTIONS.get(action, ()), "review-choice")
    if action == "propose":
        require(pending is None, "response-pending")
        require(not held or reason != "retain-for-study", "evidence-held")
    if action == "respond":
        require(pending is not None and token(actor) != pending["actor"], "different-reviewer-required")
        require(not held or pending["reason"] != "retain-for-study" or reason != "agree",
                "evidence-held")
    note = dict(index=len(case["notes"]) + 1, previous=expected, actor=token(actor),
                at=at, action=action, reason=reason, holds=issues,
                responds_to=pending["index"] if action == "respond" else None)
    return dict(base=case["base"], notes=[*case["notes"], note], head=digest(note))


def restore(binding, case, expected):
    """Re-derive the history from an independently verified subject and trusted head."""
    require(type(expected) is str and HEX.fullmatch(expected) and type(case) is dict
            and case.get("head") == expected, "receipt-required")
    base, notes = case["base"], case["notes"]
    require(type(notes) is list and len(notes) <= MAX_NOTES, "review-limit")
    rebuilt = open_case(binding, base["sources"], base["captured"], base["actor"], base["scope"])
    for row in notes:
        rebuilt = annotate(rebuilt, row["previous"], row["actor"], row["at"],
                           row["action"], row["reason"])
    require(encode(rebuilt) == encode(case), "different-history")
    return rebuilt


def briefing(case, at):
    """Bounded read projection. Deliberately omit actors, source labels and editable instructions."""
    pending, _, issues = _state(case, at)
    base = case["base"]
    binding = base["binding"]
    return dict(revision=REVISION, mode="synthetic", kind=binding["kind"], head=case["head"],
                as_of=at, at_capture=base["holds"], current_holds=issues,
                status="needs-evidence" if issues or base["holds"] else "for-human-review",
                facts=binding["facts"], notes=len(case["notes"]), response_pending=bool(pending),
                operational_authority=False, engineering_signoff=False)


def graph(case):
    base = case["base"]
    vertices = list(base["binding"]["vertices"])
    edges = list(base["binding"]["edges"])
    for item in base["sources"]:
        uid = "source/" + item["role"]
        vertices.append(dict(id=uid, type="assertion", sha256=digest(item)))
        edges.append([uid, "declared-for", "model"])
    for row in case["notes"]:
        uid = "note/" + str(row["index"])
        vertices.append(dict(id=uid, type=row["action"], sha256=digest(row)))
        edges.append([uid, "annotates", "result"])
        if row["responds_to"]:
            edges.append([uid, "responds-to", "note/" + str(row["responds_to"])])
        if row["action"] == "withdraw":
            edges.append([uid, "withdraws", "source/" + row["reason"]])
    return dict(vertices=vertices, edges=edges)


def events(case):
    """CloudEvents 1.0 structured JSON outbox records. Do not transmit or grant access."""
    base = case["base"]
    for index, record in enumerate([base, *case["notes"]]):
        at = record["at"] if index else base["captured"]
        action = record["action"] if index else "captured"
        yield dict(specversion="1.0", id=digest(record), source="urn:mog:review:v1",
                   type="org.mog.review." + action + ".v1",
                   subject=base["binding"]["result_sha256"],
                   time=datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   datacontenttype="application/json",
                   data=dict(mode="synthetic", operational_authority=False,
                             index=index, previous=record.get("previous")))
