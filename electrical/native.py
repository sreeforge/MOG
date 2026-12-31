"""The only module that loads the optional native libraries, on explicit request."""
import importlib.metadata
import json
import math

from .radial import (ABS_TOL, CASES, COMPONENTS, FREQUENCY_HZ, Withheld, benchmark,
                     check, encode, fingerprint, pgm_input, reference)

PINS = {"power-grid-model": "1.13.262", "numpy": "2.3.5"}


def _rows(doc, kind):
    check(doc["type"] == kind and doc["version"] == "1.0" and doc["is_batch"] is False
          and doc["attributes"] == {}, "unsupported-native-schema")
    check(set(doc["data"]) == set(COMPONENTS), "component-set-mismatch")
    indexed = {}
    for component, ids in COMPONENTS.items():
        rows = doc["data"][component]
        check(type(rows) is list and len(rows) == len(ids), "component-count-mismatch")
        for row in rows:
            uid = row["id"]
            check(type(uid) is int and uid in ids and uid not in indexed, "component-id-mismatch")
            if kind == "input":
                # All attributes in these two fixtures are numeric. Python equality
                # alone would allow JSON false and true to replace 0 and 1.
                for key in row:
                    _number(row, key)
            elif kind == "sym_output":
                check(type(row["energized"]) is int and row["energized"] == 1, "unenergized")
            indexed[uid] = row
    return indexed


def _number(row, key):
    x = row[key]
    check(type(x) in (int, float) and math.isfinite(x), "invalid-native-value")
    return x


def compare(case, output):
    """Check selected native outputs, preserving signs and matching by asset ID."""
    return _compare(reference(case), output)


def _compare(expected, output):
    rows = _rows(output, "sym_output")
    line, load, source = rows[31], rows[41], rows[21]
    measured = {
        "sending_v": _number(rows[11], "u"), "receiving_v": _number(rows[12], "u"),
        "receiving_pu": _number(rows[12], "u_pu"), "current_a": _number(line, "i_from"),
        "loading_pu": _number(line, "loading"),
        "line_loss_w": _number(line, "p_from") + _number(line, "p_to"),
        "line_loss_var": _number(line, "q_from") + _number(line, "q_to"),
        "injection_w": _number(source, "p"), "injection_var": _number(source, "q"),
        "load_w": _number(load, "p"), "load_var": _number(load, "q"),
    }
    errors = {key: abs(measured[key] - value) for key, value in expected.items()}
    for key, error in errors.items():
        check(error <= ABS_TOL[key.rsplit("_", 1)[1]], "reference-mismatch")
    # No shunt, no other connections. Check each end independently of net loss.
    for key, target, unit in (
            ("p_from", measured["injection_w"], "w"), ("p_to", -measured["load_w"], "w"),
            ("q_from", measured["injection_var"], "var"), ("q_to", -measured["load_var"], "var"),
            ("i_to", measured["current_a"], "a")):
        check(abs(_number(line, key) - target) <= ABS_TOL[unit], "terminal-mismatch")
    return {"values": measured, "absolute_error": errors}


def _check_pins():
    for package, expected in PINS.items():
        try:
            actual = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError as exc:
            raise Withheld("missing-" + package) from exc
        check(actual == expected, "unsupported-" + package)


def _missing_node_error(error, error_type):
    # The validation API can identify components and fields by enum or string.
    return (isinstance(error, error_type)
            and getattr(error.component, "name", error.component) == "line"
            and getattr(error.field, "name", error.field) == "to_node"
            and error.ids is not None and list(error.ids) == [31])


def solve(document):
    _check_pins()
    from power_grid_model import CalculationMethod, CalculationType, PowerGridModel
    from power_grid_model.utils import json_deserialize, json_serialize
    from power_grid_model.validation import validate_input_data

    def validation_errors(data):
        return validate_input_data(input_data=data, calculation_type=CalculationType.power_flow,
                                   symmetric=True)

    data = json_deserialize(encode(document))
    check(not validation_errors(data), "invalid-native-input")
    restored = json.loads(json_serialize(data))
    check(_rows(restored, "input") == _rows(document, "input"), "changed-native-input")
    model = PowerGridModel(data, system_frequency=FREQUENCY_HZ)
    output = model.calculate_power_flow(symmetric=True, error_tolerance=1e-10,
                                        max_iterations=30,
                                        calculation_method=CalculationMethod.newton_raphson)
    result = json.loads(json_serialize(output))
    return result


def _run():
    from power_grid_model import CalculationType
    from power_grid_model.utils import json_deserialize
    from power_grid_model.validation import validate_input_data
    from power_grid_model.validation.errors import InvalidIdError

    broken = pgm_input("loaded")
    broken["data"]["line"][0]["to_node"] = 999
    errors = validate_input_data(input_data=json_deserialize(encode(broken)),
                                 calculation_type=CalculationType.power_flow, symmetric=True)
    check(errors and any(_missing_node_error(error, InvalidIdError) for error in errors),
          "negative-control-failed")

    report = benchmark()
    for case in CASES:
        row = report["cases"][case]
        result = solve(row["input"])
        row["comparison"] = compare(case, result)
        row["native_output"] = result
        row["native_output_sha256"] = fingerprint(result)
    report.update(status="matched", native_import_verified=True, packages=PINS,
                  solver="symmetric-newton-raphson", absolute_tolerance=ABS_TOL,
                  negative_control={"invalid_line_id": 31, "missing_to_node": 999,
                                    "rejected": True})
    return report


def qualify():
    """All or nothing. Missing dependencies and unexpected native errors withhold output."""
    try:
        _check_pins()
        return _run()
    except Withheld:
        raise
    except Exception as exc:
        raise Withheld("native-execution-failed") from exc
