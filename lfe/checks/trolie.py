"""Resolve the pinned OpenAPI union locally. Never allow a schema to load external URLs."""
import json

from lfe.checks.java import execute
from lfe.worker import ASSETS, check


def run():
    return study(120, 1800, 650)


def study(limit_a, active_limit_kw, reactive_limit_kvar):
    import yaml
    from openapi_schema_validator import OAS31Validator

    root = ASSETS / "data"
    limits = yaml.safe_load((root / "limit.yaml").read_bytes())
    union = []
    for ref in limits["oneOf"]:
        path, _, kind = ref["$ref"].partition("#/")
        check(path in {"./limit-types/voltage.yaml", "./limit-types/current.yaml",
                       "./limit-types/reactive-power.yaml"}, "unresolved-limit")
        schemas = yaml.safe_load((root / path).read_bytes())
        union.append(schemas[kind] if kind else schemas)
    validator = OAS31Validator(dict(limits, oneOf=union))
    accepted = [{"amps": limit_a}, {"mw": active_limit_kw / 1000}, {"mvar": reactive_limit_kvar / 1000},
                {"voltage-pu-max": 1.05},
                {"voltage-pu-min": .95}]
    for record in accepted:
        validator.validate(record)
    # Exercise the SDK's local data model. Do not construct a client or open a connection.
    snapshot = json.loads(execute("Limit", limit_a))
    current = snapshot["continuous-operating-limit"]
    validator.validate(current)
    check(snapshot["resource-id"] == "synthetic-line" and snapshot["emergency-operating-limits"] == []
          and current == accepted[0], "current-limit-round-trip")
    rejected = [{"amps": 0}, {"amps": 120, "mw": 1.8}, {"watts": 10}]
    check(all(not validator.is_valid(row) for row in rejected), "invalid-limit")
    return dict(limits=accepted, refused=len(rejected), variants=len(union))
