"""Export and offline verification shared by the planner and the portable review reader."""
from lfe.catalog import encode, require
from review import core
from . import feeder, study


def verify_report(report, receipt):
    from . import optimization
    checks = {study.REVISION: study.replay, feeder.NUMERICAL: feeder.replay,
              optimization.REVISION: optimization.replay}
    require(type(report) is dict and type(report.get("revision")) is str
            and report["revision"] in checks, "energy-revision")
    return checks[report["revision"]](report, receipt)


def _binding(report):
    from . import optimization
    if report["revision"] == study.REVISION:
        return study.binding(report)
    if report["revision"] == optimization.REVISION:
        money = "micro " + report["request"]["policy"]["currency"]
        kind, method = "energy-economic", report["method"]
        facts = [("net", money, ["summary", "cost_micro", "net"]),
                 ("change", money, ["delta_cost_micro"]),
                 ("peak", "W", ["summary", "peak_import_w"]),
                 ("unserved", "W min", ["summary", "energy_w_min", "unserved"])]
    else:
        require(report["revision"] == feeder.NUMERICAL, "energy-revision")
        kind, method = "energy-ac", report["settings"]["calculation"]
        facts = [("evaluated", "snapshots", ["checked"]), ("flagged", "snapshots", ["flagged"])]
    facts.append(("attested", "boolean", ["execution_attested"]))
    result = core.subject(kind, method, report["request"], report, facts)
    result["vertices"].append(dict(id="baseline", type="result", sha256=report["original_sha256"]))
    result["edges"].append(["baseline", "input-to", "method"])
    return result


def capture(report, actor, scope):
    """Call on an in-process study. Preserve the source windows supplied with the scenario."""
    case = core.open_case(_binding(report), report["request"]["sources"],
                          report["as_of"], actor, scope)
    return dict(artifact=report, case=case)


def restore(package, head):
    require(type(package) is dict and package.keys() == {"case", "artifact"}, "case-fields")
    case = package["case"]
    base = case["base"]
    report = verify_report(package["artifact"], base["binding"]["result_sha256"])
    require(base["captured"] == report["as_of"] and
            encode(base["sources"]) == encode(report["request"]["sources"]), "source-mismatch")
    return dict(artifact=report, case=core.restore(_binding(report), case, head))


def current(package, at):
    brief = core.briefing(package["case"], at)
    require(not brief["current_holds"] and not brief["at_capture"], "evidence-held")
    return package["artifact"]


def check_ac(package, report, receipt, at):
    """Check every measured terminal against the stored scenario and analytical reference."""
    result = feeder.replay(report, receipt, base=current(package, at))
    return dict(revision="mog.meter-comparison/v1", head=package["case"]["head"], as_of=at,
                mode="synthetic", operational_authority=False, engineering_signoff=False,
                execution_attested=False, original_sha256=result["original_sha256"],
                ac_sha256=receipt, checked=result["checked"], flagged=result["flagged"],
                settings=result["settings"])


def compare(package, report, receipt, at):
    """Check a detached economic report against one already replayed case. No solver loading."""
    from . import continuity, optimization
    case = package["case"]
    original = current(package, at)
    require(type(report) is dict and report.get("revision") == optimization.REVISION
            and core.digest(report) == receipt, "economic-receipt")
    require(report.get("original_sha256") == case["base"]["binding"]["result_sha256"],
            "different-baseline")
    # Untrusted input contributes only individual integer decisions. Rebuild everything
    # else from the stored case, including the assessment instant, costs and constraints.
    checked = optimization.assessment(original, report.get("decisions"))
    require(encode(checked) == encode(report), "economic-mismatch")
    exposure = continuity.screen(checked["intervals"], original["request"]["time"]["interval_minutes"])
    return dict(revision="mog.energy-comparison/v1", head=case["head"], as_of=at,
                mode="synthetic", operational_authority=False, engineering_signoff=False,
                optimality_verified=False, execution_attested=False,
                original_sha256=checked["original_sha256"], economic_sha256=receipt,
                baseline=checked["baseline"], candidate=checked["summary"],
                delta_cost_micro=checked["delta_cost_micro"], limits=checked["limits"],
                exposure=exposure, feeder=feeder.evaluate(original["request"], checked["intervals"]),
                intervals=checked["intervals"])
