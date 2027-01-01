"""Bind checked worker reports to one exported study revision for a separate human review."""
import argparse
from pathlib import Path
import sys

from lfe.catalog import decode, encode, require
from review import core, lineage, readers
from . import model, records, study

REVISION = "mog.energy-evidence/v1"
KINDS = ("ac", "economic")
MAX_FILE = 96 * 1024
# The wire format nests compact JSON as text. Preserve numeric tokens across browser handoff.
MAX_BODY = 4 * MAX_FILE + 1024


def attachments(payload):
    """Accept one or both complete files, each with its own independently retained digest."""
    require(type(payload) is dict and 1 <= len(payload) <= len(KINDS), "packet-reports")
    result = {}
    for kind, item in payload.items():
        require(kind in KINDS, "packet-kind")
        model.fields(item, "receipt content", "attachment")
        require(type(item["content"]) is str, "attachment-content")
        report = decode(item["content"].encode(), MAX_FILE)
        result[kind] = dict(receipt=item["receipt"], report=report)
    return result


def _findings(original, checks, at):
    baseline = records.current(original, at)
    review = core.briefing(original["case"], at)
    require(baseline["revision"] == study.REVISION and baseline["selected"], "dispatch-required")
    require(type(checks) is dict and 1 <= len(checks) <= len(KINDS), "packet-reports")
    notes = original["case"]["notes"]
    result = dict(original_status=baseline["status"], original_notes=review["notes"],
                  original_challenges=sum(n["reason"] == "challenge" for n in notes),
                  original_extra_shed_w=baseline["exposure"]["maximum_additional_w"],
                  original_response_pending=review["response_pending"],
                  original_unserved_w_min=baseline["selected"]["summary"]["energy_w_min"]["unserved"])
    for kind, item in checks.items():
        require(kind in KINDS, "packet-kind")
        model.fields(item, "receipt report", "check")
        report, receipt = item["report"], item["receipt"]
        require(len(encode(report)) <= MAX_FILE, "report-size")
        if kind == "ac":
            ac = records.check_ac(original, report, receipt, at)
            result.update(original_ac_checked=ac["checked"], original_ac_flagged=ac["flagged"])
        else:
            value = records.compare(original, report, receipt, at)
            network = value["feeder"]
            result.update(delta_cost_micro=value["delta_cost_micro"],
                          candidate_status=value["candidate"]["status"],
                          candidate_extra_shed_w=value["exposure"]["maximum_additional_w"],
                          candidate_screen_checked=network["checked"] if network else None,
                          candidate_screen_flagged=network["flagged"] if network else None,
                          candidate_screen_held=network["held_connected"] if network else None)
    return result


def _binding(artifact):
    facts = [("original-head", "SHA-256", ["original_head"])]
    units = dict(original_status="status", original_notes="notes", original_challenges="responses",
                 original_extra_shed_w="W", original_response_pending="boolean",
                 original_unserved_w_min="W min", original_ac_checked="snapshots",
                 original_ac_flagged="snapshots", delta_cost_micro="micro " + artifact["currency"],
                 candidate_status="status", candidate_extra_shed_w="W",
                 candidate_screen_checked="snapshots", candidate_screen_flagged="snapshots",
                 candidate_screen_held="intervals")
    for key, unit in units.items():
        if key in artifact["findings"]:
            facts.append((key.replace("_", "-"), unit, ["findings", key]))
    inputs = dict(original=artifact["original_head"])
    for kind in KINDS:
        if kind in artifact["checks"]:
            inputs[kind] = artifact["checks"][kind]["receipt"]
            facts.append((kind + "-report", "SHA-256", ["checks", kind, "receipt"]))
    result = core.subject("energy-evidence", REVISION, inputs, artifact, facts)
    for name, checksum in inputs.items():
        result["vertices"].append(dict(id=name, type="revision" if name == "original" else "result",
                                       sha256=checksum))
        result["edges"].append([name, "input-to", "method"])
        if name == "original":
            origin = artifact["original"]["case"]["base"]
            result["vertices"][-1]["namespace"] = lineage.case_namespace(origin)
        else:
            result["edges"].append([name, "checked-against", "original"])
    return result


def assemble(original, checks, actor, at):
    """Call only with a verified planner case from storage.read or records.restore."""
    findings = _findings(original, checks, at)
    head = original["case"]["head"]
    currency = original["artifact"]["request"]["policy"]["currency"]
    artifact = dict(revision=REVISION, mode="synthetic", operational_authority=False,
                    engineering_signoff=False, execution_attested=False, optimality_verified=False,
                    original=original, original_head=head, checks=checks, findings=findings,
                    checked_at=at, currency=currency, limitations=[
                        "The original review is frozen. Verify its current head and permissions separately.",
                        "Any AC observations cover the original dispatch only. Candidate screening is analytical.",
                        "Economic checks, if included, hold service and turbine output fixed.",
                        "No execution attestation, optimality proof, engineering approval or operational use."])
    case = core.open_case(_binding(artifact), original["artifact"]["request"]["sources"],
                          at, actor, core.digest(["energy-evidence", head]))
    package = dict(artifact=artifact, case=case)
    require(len(encode(package)) < readers.MAX_PACKAGE, "large-case")
    return package


def _original(package, head):
    # Exactly one level of composition. Never call a general reader recursively.
    require(type(package) is dict and type(package.get("artifact")) is dict
            and package["artifact"].get("revision") == study.REVISION, "planner-case-required")
    return records.restore(package, head)


def restore(package, head):
    """Recheck the original, every report, the summary, the evidence links and later notes."""
    artifact, case = package["artifact"], package["case"]
    original = _original(artifact["original"], artifact["original_head"])
    fresh = assemble(original, artifact["checks"], case["base"]["actor"], artifact["checked_at"])
    require(encode(fresh["case"]["base"]) == encode(case["base"]), "packet-origin")
    fresh["case"] = core.restore(fresh["case"]["base"]["binding"], case, head)
    require(encode(fresh) == encode(package), "packet-mismatch")
    return fresh


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--head", required=True, help="retained original case head, case on stdin")
    parser.add_argument("--actor", required=True, help="local label only")
    parser.add_argument("--at", type=int, required=True, help="review capture time in UTC seconds")
    for kind in KINDS:
        parser.add_argument("--" + kind, type=Path, help="detached worker JSON")
        parser.add_argument("--" + kind + "-receipt", help="separate canonical report SHA-256")
    argv = sys.argv[1:] if argv is None else argv
    args = parser.parse_args(argv)
    try:
        flags = [a.split("=", 1)[0] for a in argv if a.startswith("--")]
        require(len(set(flags)) == len(flags), "duplicate-argument")
        raw = sys.stdin.buffer.read(readers.MAX_PACKAGE + 1)
        original = _original(decode(raw, readers.MAX_PACKAGE), args.head)
        checks = {}
        for kind in KINDS:
            path, receipt = getattr(args, kind), getattr(args, kind + "_receipt")
            if path is None and receipt is None:
                continue
            require(path is not None and receipt is not None and path.is_file()
                    and path.resolve() == path.absolute(), "paired-file-required")
            with path.open("rb") as stream:
                report = decode(stream.read(MAX_FILE + 1), MAX_FILE)
            checks[kind] = dict(receipt=receipt, report=report)
        result = assemble(original, checks, args.actor, args.at)
        sys.stdout.buffer.write(encode(result) + b"\n")
        print(result["case"]["head"], file=sys.stderr)
        return 0
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError,
            OSError, RuntimeError, StopIteration):
        print("Withheld. Check the original case, clock, worker files and receipts.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
