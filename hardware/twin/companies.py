"""Controlled product names for file attribution. Never infer a protocol or trust from a brand."""
from copy import deepcopy

from lfe.catalog import require
from ..values import choice, fields

REVISION = "mog.product/v1"
STARK = "stark-industries"


def product(key, name, description, family=None):
    return dict(id=key, name=name, description=description, family=family)


def company(name, category, focus, description, *products, provider=False):
    # Categories group the directory only. They cannot select a reader or change a receipt.
    return dict(name=name, category=category, focus=focus, description=description,
                products=list(products), role="provider" if provider else "manufacturer")


# Keep these identifiers and the meaning of an existing selection stable across replays.
# Images are attributed to the capture platform, never to the manufacturer of the subject.
COMPANIES = {
    STARK: company("Stark Industries", "Energy", "Power systems", "Compact power systems",
                   product("arc-reactor", "Arc Reactor", "Power source", "unclassified")),
    "tesla": company("Tesla", "Energy", "Energy storage", "Solar generation and battery storage",
                     product("powerwall", "Powerwall", "Home battery", "home-battery"),
                     product("megapack", "Megapack", "Utility-scale battery", "industrial-battery"),
                     product("solar-panels", "Solar Panels", "Photovoltaic array", "solar-array")),
    "boom-supersonic": company("Boom Supersonic", "Energy", "Power generation", "Mobile generation for large loads",
                               product("superpower", "Superpower", "Natural gas turbine", "gas-turbine")),
    "ge-vernova": company("GE Vernova", "Grid equipment", "Grid equipment", "High-voltage substation equipment",
                          product("f35", "F35", "Gas-insulated switchgear", "switchgear")),
    "siemens-energy": company("Siemens Energy", "Grid equipment", "Transformers", "Power transformers and switching",
                              product("sensformer", "Sensformer", "Power transformer", "transformer"),
                              product("geafol", "GEAFOL", "Cast-resin transformer", "distribution-transformer"),
                              product("3av1", "3AV1", "High-voltage circuit breaker", "breaker")),
    "schneider-electric": company("Schneider Electric", "Grid equipment", "Power distribution", "Switching and power quality",
                                  product("masterpact-mtz", "MasterPacT MTZ", "Air circuit breaker", "breaker"),
                                  product("ion9000", "PowerLogic ION9000", "Power quality meter",
                                          "power-quality-meter")),
    "vertiv": company("Vertiv", "Facilities", "Power and cooling", "Data center power and thermal management",
                      product("liebert-exl-s1", "Liebert EXL S1", "Uninterruptible power supply", "ups"),
                      product("liebert-xdu", "Liebert XDU", "Coolant distribution unit", "coolant-distribution-unit")),
    "skydio": company("Skydio", "Inspection", "Aerial inspection", "Inspection aircraft and docking systems",
                      product("x10", "X10", "Inspection drone", "drone"),
                      product("dock-for-x10", "Dock for X10", "Drone dock", "dock")),
    "dronedeploy": company("DroneDeploy", "Inspection", "Reality capture", "Aerial and ground inspection imagery",
                           product("aerial", "DroneDeploy Aerial", "Aerial photography"),
                           product("ground", "DroneDeploy Ground", "Site photography"), provider=True),
}


def directory():
    return dict(revision=REVISION, companies=[dict(id=key, **deepcopy(value))
                                             for key, value in COMPANIES.items()],
                verified_integration=False, connected=False, operational_authority=False)


def resolve(selection, role):
    """Resolve an explicit product key. Local inventory names never enter this registry."""
    fields(selection, "revision company product", "product-fields")
    require(selection["revision"] == REVISION, "product-version")
    org = COMPANIES[choice(selection["company"], COMPANIES, "unknown-company")]
    require(org["role"] == role, "product-role")
    products = {p["id"]: p for p in org["products"]}
    return org, products[choice(selection["product"], products, "unknown-product")]


def isolated(facility, site):
    # Hardware-only exports lose the facility label. Preserve isolation on reimport.
    return (facility in ("Fictional profile", "Separate inventory") or
            any(a.get("manufacturer") == COMPANIES[STARK]["name"] for a in site.assets.values()))
