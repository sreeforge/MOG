"""One versioned, invented site. External callers select only bounded scalar inputs."""
from capacity import study as transfer
from electrical import radial
from electrical.native import PINS
from lfe.catalog import ROOT, encode, require, sha

REVISION = "mog.contingency/v1"
METHODS = ("reference", "pgm")
PROFILES = (("lower", 80), ("central", 100), ("higher", 120))
OUTAGES = (None, 31, 32, 21)
SAMPLES = len(OUTAGES) * len(PROFILES) * 3
FILES = (
    "LICENSE", "capacity/__init__.py", "capacity/study.py",
    "electrical/__init__.py", "electrical/radial.py", "electrical/native.py",
    "lfe/__init__.py", "lfe/catalog.py", "lfe/worker.py",
    "contingency/__init__.py", "contingency/model.py", "contingency/study.py",
    "contingency/native.py", "contingency/journal.py", "contingency/report.py",
    "contingency/__main__.py", "contingency/entry.py",
)


def application():
    for name in FILES:
        path = ROOT / name
        require(path.is_file() and path.resolve() == path and path.is_relative_to(ROOT),
                "invalid-code-file")
        yield name, path.read_bytes()


def digest(obj):
    return sha(encode(obj))


def parameters(compute_kw=1200, spread_kw=50, method="reference"):
    require(type(compute_kw) is int and 800 <= compute_kw <= 1600 and compute_kw % 20 == 0,
            "invalid-compute")
    require(type(spread_kw) is int and spread_kw in (25, 50, 100), "invalid-spread")
    require(type(method) is str and method in METHODS, "invalid-method")
    return dict(compute_kw=compute_kw, spread_kw=spread_kw, method=method)


def snapshot(request):
    require(type(request) is dict and request.keys() == parameters().keys(), "invalid-request")
    request = parameters(**request)
    grid = radial.pgm_input("loaded")
    original = digest(grid)
    data = grid["data"]
    data["line"].append(dict(data["line"][0], id=32, r1=0.60, x1=0.45, i_n=110.0))
    # Keep one source of truth for P. Resolve it for each profile before any solve.
    del data["sym_load"][0]["p_specified"]
    method = dict(screen=transfer.REVISION, reference=radial.REVISION,
                  reduction="parallel-series-impedances/v1", native=None)
    if request["method"] == "pgm":
        method["native"] = dict(packages=PINS.copy(), calculation="symmetric-newton-raphson",
                                max_iterations=30, error_tolerance=1e-10,
                                absolute_tolerance=radial.ABS_TOL.copy())
    profiles = [dict(name=key, percent=percent, compute_kw=request["compute_kw"] * percent // 100)
                for key, percent in PROFILES]
    return dict(
        revision=REVISION, mode="synthetic", request=request, operational_authority=False,
        provenance=dict(origin="invented-parallel-site/v1", radial_loaded_sha256=original,
                        code_sha256=digest({name: sha(raw) for name, raw in application()})),
        frequency_hz=radial.FREQUENCY_HZ, grid_template=grid, method=method,
        units=dict(u_rated="V line-to-line", sk="VA", p_specified="W", q_specified="var",
                   r1="ohm", x1="ohm", i_n="A", arcs="kW", loading_ppm="1e-6 of rating",
                   receiving_ppm="1e-6 of rated voltage", current_ma="mA", margin_ma="mA"),
        site=dict(load_id=41, profiles=profiles, cooling_kw_per_compute_kw=[1, 4],
                  auxiliary_kw=300, auxiliary_offsets_kw=[-request["spread_kw"], 0, request["spread_kw"]],
                  dependencies={"cooling": ["compute"], "41": ["compute", "cooling", "auxiliary"]}),
        limits=dict(screen_kw={"21": 4000, "31": 2500, "32": 1900}, minimum_receiving_pu=0.95),
        omit_one=list(OUTAGES),
        assumptions=["one steady snapshot", "independent single omissions",
                     "constant three-phase P and Q at node 12", "fixed reactive demand",
                     "lossless directed kW caps only in screen", "full requested load in AC",
                     "balanced series lines without shunts", "no switching or redispatch",
                     "three deterministic auxiliary samples, no probability or envelope guarantee"],
    )


def cases(plan):
    """Compile the same identities, outages and loads for both stages."""
    site = plan["site"]
    data = plan["grid_template"]["data"]
    load = data["sym_load"][0]
    require(load["id"] == site["load_id"], "load-id")
    caps = plan["limits"]["screen_kw"]
    top, bottom = site["cooling_kw_per_compute_kw"]
    for profile in site["profiles"]:
        compute = profile["compute_kw"]
        cooling = compute * top // bottom
        for offset in site["auxiliary_offsets_kw"]:
            auxiliary = site["auxiliary_kw"] + offset
            demand = compute + cooling + auxiliary
            for omitted in plan["omit_one"]:
                sources = [s for s in data["source"] if s["id"] != omitted]
                lines = [line for line in data["line"] if line["id"] != omitted]
                grid = dict(plan["grid_template"], data=dict(
                    data, source=sources, line=lines,
                    sym_load=[dict(load, p_specified=float(demand * 1000))]))
                arcs = [[s["id"], "+", s["node"], caps[str(s["id"])]] for s in sources]
                arcs.extend([x["id"], x["from_node"], x["to_node"], caps[str(x["id"])]]
                            for x in lines)
                arcs.append([site["load_id"], load["node"], "-", demand])
                yield dict(profile=profile["name"], omitted=omitted, offset_kw=offset,
                           compute_kw=compute, cooling_kw=cooling, auxiliary_kw=auxiliary,
                           demand_kw=demand, arcs=arcs, grid=grid)
