"""Typed nominations enter an independent, read-only, replayable review."""
from lfe.catalog import HEX, encode, require, sha
from . import model, screen
from .context import ORIGINAL, QUARTERS, SITES

HOSTS = ("openclaw", "hermes", "nemoclaw-openclaw", "nemoclaw-hermes")
ADVISORS = ("neighbor", "unchanged", "coincident", "unavailable", "retry", "tree")
ROLES = ("planner", *SITES)
MODES = dict(mode="synthetic", authenticated=False, operational_authority=False)
OUTCOMES = ("retain-for-study", "dismiss", "request-evidence")


def inventory_key(value):
    return type(value) is str and value != "0" * 64 and HEX.fullmatch(value) is not None


def nomination(frame, role, slots, *, via="manual", provenance=None):
    """A host label and optional inventory digest are attribution hints only."""
    require(role in ROLES and via in ("manual", *HOSTS), "unknown-participant")
    require(provenance is None or (via in HOSTS and inventory_key(provenance)), "invalid-inventory")
    names = SITES if role == "planner" else (role,)
    require(type(slots) is dict and set(slots) == set(names)
            and all(type(s) is int and s in QUARTERS for s in slots.values()), "invalid-slots")
    return dict(revision="mog.shift-nomination/v1", **MODES, via=via, role=role,
                inventory_sha256=provenance, context_sha256=frame.context()["context_sha256"],
                slots=dict(slots))


def validate(frame, requests):
    require(type(requests) is list and len(requests) in (1, 2), "request-count")
    roles = ("planner",) if len(requests) == 1 else SITES
    selected = {}
    for role, request in zip(roles, requests, strict=True):
        require(type(request) is dict, "nomination-required")
        expected = nomination(frame, role, request.get("slots"), via=request.get("via"),
                              provenance=request.get("inventory_sha256"))
        require(encode(request) == encode(expected), "nomination-mismatch")
        selected.update(expected["slots"])
    return screen.choices(**selected)


def advise(frame, advisor, *, rows=None):
    require(advisor in ADVISORS, "unknown-advisor")
    if frame.holds:
        return None, {"reason": "context-withheld"}
    if advisor in model.CLASSIFIERS:
        return model.infer(frame, advisor)
    if advisor == "retry":
        pair, trace = model.infer(frame)
        if pair is None:
            return pair, trace
        if rows is None:
            rows = screen.compare(frame)
        first = rows[screen.PAIRS.index(pair)]
        if not first["vetoes"]:
            return pair, trace
        # A single revision may use the reasons for the veto. It cannot change
        # the snapshot, policy or permissions and must face the same screen.
        revised = model.reconsider(frame, pair)
        return revised, dict(trace, initial_slots=list(pair), initial_vetoes=first["vetoes"],
                             revision="minimum-peak-demand/v1")
    if advisor == "unavailable":
        return None, {"reason": "inference-unavailable"}
    if advisor == "unchanged":
        return screen.BASELINE, {"reason": "original-demand"}
    # A shared incentive induces both participants to prefer the same slot.
    return (2, 2), {"reason": "common-preference"}


def review(frame, *, requests=None, advisor=None):
    """The only selectable input from an agent is a destination per site."""
    require((requests is None) != (advisor is None), "one-proposal-source")
    if requests is not None:
        pair = validate(frame, requests)
        proposal = {"requests": requests}
    rows = screen.compare(frame)
    if requests is None:
        pair, trace = advise(frame, advisor, rows=rows)
        proposal = {"advisor": advisor, "trace": trace}
        if advisor in (*model.CLASSIFIERS, "retry"):
            proposal["model"] = model.manifest("neighbor" if advisor == "retry" else advisor)
    winner = screen.best(rows)
    selected = rows[screen.PAIRS.index(pair)] if pair and rows else None
    reasons = frame.holds.copy()
    if not reasons and winner is None:
        reasons.append("no-feasible-pair")
    if pair is None and not frame.holds:
        reasons.append(proposal["trace"]["reason"])
    # A planner may leave a nonparticipant at the baseline. A separate
    # nomination cannot speak for that site, even if it names the same slot.
    if reasons:
        status = "hold"
    elif requests is not None and len(requests) == 2 and frame.participants != SITES:
        status = "rejected"
        reasons = list(selected["vetoes"])
        for site in SITES:
            if site not in frame.participants and site + "-opt-out" not in reasons:
                reasons.append(site + "-opt-out")
    elif selected["vetoes"]:
        status, reasons = "rejected", selected["vetoes"]
    elif selected != winner:
        status, reasons = "alternative", ["lower-ranked"]
    else:
        status = "review"
    # Hold never substitutes the reference for a missing or vetoed suggestion.
    levels = sorted({value for row in rows for value in row["readings_kwh"]})
    envelopes = [dict(reading_kwh=value, **screen.interval(frame, value)) for value in levels]
    result = dict(revision="mog.shift-review/v1", **MODES, context=frame.context(),
                  proposal=proposal, outcome=status, reasons=reasons, proposed=selected,
                  reference=winner, unchanged=rows[screen.PAIRS.index(screen.BASELINE)] if rows else None,
                  alternatives=rows, envelopes=envelopes, feasible=sum(not row["vetoes"] for row in rows),
                  method="balanced-high-voltage-integer-bounds/v1")
    return dict(result, review_sha256=sha(encode(result)))


def replay(frame, record, *, expected=None):
    """Always reconstruct the whole report from a separately supplied frame."""
    require(type(record) is dict and type(record.get("proposal")) is dict, "review-required")
    proposal = record["proposal"]
    fresh = review(frame, advisor=proposal.get("advisor"), requests=proposal.get("requests"))
    require(encode(record) == encode(fresh), "review-mismatch")
    require(expected is None or expected == fresh["review_sha256"], "unexpected-review")
    return fresh


def annotate(frame, record, outcome, *, expected):
    """A synthetic operator exercise. The annotation cannot change the review."""
    require(outcome in OUTCOMES and expected is not None, "disposition-required")
    result = dict(revision="mog.shift-note/v1", **MODES,
                  review=replay(frame, record, expected=expected), disposition=outcome)
    return dict(result, note_sha256=sha(encode(result)))


def table(data):
    lines = ["Synthetic quarter-hour comparison | Advisory only",
             "  ".join(filter(None, ("Outcome", data["outcome"], ", ".join(data["reasons"])))),
             f"{data['feasible']} of {len(data['alternatives'])} pairs meet the study constraints.",
             "East West   Peak mA   Spare mA   Result"]
    for row in data["alternatives"]:
        flags = list(row["vetoes"])
        if row == data["proposed"]:
            flags.append("proposed")
        if row == data["reference"]:
            flags.append("reference")
        if row["east"] == row["west"] == ORIGINAL:
            flags.append("unchanged")
        spare = row.get("min_margin", {}).get("current_ma", "-")
        lines.append(f" Q{row['east']}   Q{row['west']}  {row.get('peak_ma', '-'):>8}  "
                     f"{spare:>9}   " + (", ".join(flags) or "within bounds"))
    lines.append("Review SHA-256 " + data["review_sha256"])
    return "\n".join(lines)
