"""A bounded planning run and reusable, independently replayed evidence projection."""
from lfe.catalog import ROOT, decode, encode, require, sha
from markets.clock import TABLE_SHA256
from review import core
from . import continuity, dispatch, feeder, model, physics

REVISION = "mog.energy-report/v1"
METHOD = "mog.bus-portfolio/v1"
SOURCES = ("energy/__init__.py", "energy/model.py", "energy/study.py", "energy/physics.py",
           "energy/dispatch.py", "energy/continuity.py", "energy/feeder.py",
           "markets/clock.py", "review/core.py", "lfe/catalog.py", "contingency/model.py",
           "contingency/study.py", "contingency/native.py", "electrical/native.py", "electrical/radial.py")
SUPPORT = {
    "offline_planning": "implemented-and-tested", "inventory_and_health": "simulated-profile-only",
    "parallel_feeder": "simulated-profile-only", "numerical_worker": "optional-isolated",
    "interconnection": "simulated-profile-only", "market": "simulated-profile-only",
    "vendor_adapters": "not-implemented", "field_validation": "not-verified",
}
LIMITATIONS = [
    "Dispatch uses interval averages on one bus. Optional feeder results do not change that schedule.",
    "No protection, transient or stability checks. Feeder limits and reactive assumptions are synthetic.",
    "Perfect knowledge of supplied profiles for scheduling. Forecast is a separate diagnostic.",
    "Least score among tested policies only. Unmet limits do not prove physical infeasibility.",
    "Priority 1 sheds last. Ties use ID. Cooling sheds with its parent load.",
    "Fixed storage efficiencies. Reserve release only in outage if enabled. No standby losses.",
    "Gas starts cold, follows net load, has zero idle fuel, no minimum run and an open horizon end.",
    "Only enrolled metered exports count toward a VPP target. Shortfall has a modeled penalty.",
    "One horizon peak charge. No taxes, exchange, actual tariff rights or payment guarantee.",
    "Emissions cover modeled turbine fuel only. No lifecycle or imported electricity emissions.",
    "Site limits are inputs. Escalate to utility and qualified engineering review before reliance.",
]


def provenance():
    return dict(clock_sha256=TABLE_SHA256,
                code_sha256=core.digest({k: sha((ROOT / k).read_bytes()) for k in SOURCES}))


def connection(site):
    def margins(key):
        limit = site[key + "_w"]
        requested = site["request_" + key + "_w"]
        return dict(requested_w=requested, supplied_limit_w=limit, margin_w=limit - requested,
                    derated_margin_w=limit * site["derate_permille"] // 1000 - requested)
    a, b = site["connection_cost"], site["upgrade_cost"]
    return dict(id=site["id"], name=site["name"], load=margins("import"),
                injection=margins("export"), queue_months=site["queue_months"], stage=site["stage"],
                connection_cost=a, upgrade_cost=b, combined_cost=None if None in (a, b) else a + b,
                engineering_review_required=True)


def inventory(assets):
    result = []
    for a in assets:
        avail = a["availability"]
        maintenance = a.get("maintenance", [False] * len(avail))
        online = [v if not m else 0 for v, m in zip(avail, maintenance)]
        result.append(dict(id=a["id"], kind=a["kind"], name=a["name"], bus="bus",
                           available_intervals=sum(v > 0 for v in online),
                           derated_intervals=sum(0 < v < 1000 for v in online),
                           maintenance_intervals=sum(maintenance),
                           profile_status="available" if min(online) == 1000 else
                           "unavailable" if not max(online) else "limited"))
    return result


def _comparisons(request, base):
    sites = request["sites"]
    kinds = {a["kind"] for a in request["assets"]}
    changes = ["connection", "prices"]
    if request["policy"]["mode"] != "islanded":
        changes.append("island")
    if any(k in kinds for k in model.STORES):
        changes.append("without-storage")
    if "solar" in kinds:
        changes.append("solar")
    if model.GAS in kinds:
        changes += ["fuel", "turbine-out"]
    cases = [(site, "base") for site in sites] + [(sites[0], s) for s in changes]
    for i, (site, stress) in enumerate(cases):
        data = base if not i else dispatch.best(request, site, stress)
        row = data["summary"]
        original = base["summary"]
        yield dict(site=site["id"], change=stress, summary=row, dispatch=data["dispatch"],
                   candidates_tested=len(data["candidates"]),
                   delta_cost_micro=row["cost_micro"]["net"] - original["cost_micro"]["net"],
                   delta_unserved_w_min=row["energy_w_min"]["unserved"] -
                   original["energy_w_min"]["unserved"])


def plan(request, at=None):
    times, missing = model.validate(request)
    request = decode(encode(request), model.MAX_INPUT)
    sources = request["sources"]
    if at is None:
        at = max(s["recorded"] for s in sources)
    holds = core.holds(sources, at)
    assets = request["assets"]
    report = dict(revision=REVISION, mode="synthetic", method=METHOD, operational_authority=False,
                  engineering_signoff=False, vendor_compatibility_verified=False,
                  execution_attested=False, provenance=provenance(), support=SUPPORT.copy(),
                  request=request, request_sha256=core.digest(request), as_of=at,
                  missing=missing, holds=holds, inventory=inventory(assets),
                  calendar=times, sites=[connection(s) for s in request["sites"]],
                  forecasts=[physics.forecast(a) for a in assets if "profile_w" in a],
                  limitations=LIMITATIONS.copy(), status="needs-evidence" if holds else "missing-data",
                  units=dict(power="W", energy="W min", storage="Wh", thermal="Wh fuel",
                             emissions="g", prices="currency/MWh", money="micro currency units",
                             availability="permille", time="UTC, start inclusive, end exclusive"),
                  selected=None, comparisons=[], exposure=None, feeder=None)
    if not (missing or holds):
        chosen = dispatch.best(request, request["sites"][0])
        exposure = continuity.screen(chosen["intervals"], request["time"]["interval_minutes"])
        report.update(selected=chosen, status=chosen["summary"]["status"], exposure=exposure,
                      feeder=feeder.evaluate(request, chosen["intervals"]),
                      comparisons=list(_comparisons(request, chosen)))
    require(len(encode(report)) < model.MAX_REPORT, "report-too-large")
    return report


def replay(report, expected):
    require(type(report) is dict and report.get("revision") == REVISION
            and core.digest(report) == expected, "report-receipt")
    fresh = plan(report["request"], report["as_of"])
    require(encode(fresh) == encode(report), "different-study")
    return fresh


def binding(report):
    """Call only on an in-process calculation or a verified replay."""
    request = report["request"]
    assets = [("bus", "site-bus"), ("grid", "connection")]
    links = [("bus", "metered-at", "grid")]
    for a in request["assets"]:
        assets.append((a["id"], a["kind"]))
        links.append((a["id"], "at", "bus"))
        if a.get("cooling_permille"):
            key = a["id"] + ".cooling"
            assets.append((key, "dependent-load"))
            links.append((key, "depends-on", a["id"]))
    facts = [("status", "status", ["status"]), ("objective", "policy", ["request", "policy", "objective"])]
    if report["selected"]:
        root = ["selected", "summary"]
        facts += [("unserved", "W min", root + ["energy_w_min", "unserved"]),
                  ("peak", "W", root + ["peak_import_w"]),
                  ("net", "micro " + request["policy"]["currency"], root + ["cost_micro", "net"]),
                  ("fuel", "Wh thermal", root + ["thermal_wh"]),
                  ("emissions", "g", root + ["emissions_g"]),
                  ("maximum-extra-shed", "W", ["exposure", "maximum_additional_w"])]
    if report["feeder"]:
        assets.extend([("pair.supply", "source"), ("pair.meter", "meter")])
        links.append(("pair.meter", "share-of", "grid"))
        for uid in ("pair.31", "pair.32"):
            assets.append((uid, "circuit"))
            links.extend([(uid, "from", "pair.supply"), (uid, "to", "pair.meter")])
        facts.extend([("feeder-evaluated", "snapshots", ["feeder", "checked"]),
                      ("feeder-flagged", "snapshots", ["feeder", "flagged"]),
                      ("feeder-held", "intervals", ["feeder", "held_connected"])])
    incomplete = {"profiles" if key == "profile_w" else
                  "fuel" if key in model.GAS_PARAMETERS else "prices"
                  for _, key, _ in report["missing"]}
    return core.subject("energy", METHOD, request, report, facts, assets, links,
                        missing_roles=incomplete)
