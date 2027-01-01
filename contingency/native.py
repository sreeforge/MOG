"""Optional numerical cross-check. Only solve() imports external libraries."""
import json
import math

from electrical.native import _check_pins
from electrical.radial import check, encode

FIELDS = {
    "node": ("u", "u_pu"),
    "source": ("p", "q"),
    "sym_load": ("p", "q"),
    "line": ("i_from", "i_to", "loading", "p_from", "q_from", "p_to", "q_to"),
}
UNITS = dict(u="v", u_pu="pu", i_from="a", i_to="a", loading="pu",
             p_from="w", p_to="w", p="w", q_from="var", q_to="var", q="var")


def number(value):
    check(type(value) in (int, float) and math.isfinite(value), "invalid-number")
    return value


def _index(grid, document, kind):
    check(document["version"] == "1.0" and document["type"] == kind
          and document["attributes"] == {} and document["is_batch"] is False
          and document["data"].keys() == FIELDS.keys(), "native-schema")
    index = {}
    for component, fields in FIELDS.items():
        rows = document["data"][component]
        expected = {row["id"]: row for row in grid["data"][component]}
        check(type(rows) is list and len(rows) == len(expected), "native-count")
        for row in rows:
            key = row["id"]
            check(type(key) is int and key in expected and str(key) not in index, "native-id")
            if kind == "input":
                check(row == expected[key], "native-input-changed")
                for value in row.values():
                    number(value)
                index[str(key)] = row
            else:
                check(type(row["energized"]) is int and row["energized"] == 1, "unenergized")
                index[str(key)] = {f: number(row[f]) for f in fields}
    return index


def compare(expected, measured, tolerances):
    """Verify selected quantities by ID, including both terminal signs and net losses."""
    check(type(measured) is dict and measured.keys() == expected.keys(), "missing-measurement")
    maxima = dict.fromkeys(tolerances, 0.0)

    def match(a, b, unit):
        error = abs(a - number(b))
        check(error <= tolerances[unit], "native-disagreement")
        maxima[unit] = max(maxima[unit], error)

    for key, target in expected.items():
        row = measured[key]
        check(type(row) is dict and row.keys() == target.keys(), "measurement-fields")
        for field, value in target.items():
            match(value, row[field], UNITS[field])
        if "loading" in row:
            for name in ("p", "q"):
                a, b = name + "_from", name + "_to"
                match(target[a] + target[b], row[a] + row[b], UNITS[name])
    return maxima


def solve(grid, plan):
    _check_pins()
    from power_grid_model import CalculationMethod, CalculationType, PowerGridModel
    from power_grid_model.utils import json_deserialize, json_serialize
    from power_grid_model.validation import validate_input_data

    options = plan["method"]["native"]
    data = json_deserialize(encode(grid))
    errors = validate_input_data(input_data=data, calculation_type=CalculationType.power_flow,
                                 symmetric=True)
    check(not errors, "native-input")
    _index(grid, json.loads(json_serialize(data)), "input")
    model = PowerGridModel(data, system_frequency=plan["frequency_hz"])
    output = model.calculate_power_flow(
        symmetric=True, error_tolerance=options["error_tolerance"],
        max_iterations=options["max_iterations"],
        calculation_method=CalculationMethod.newton_raphson)
    return _index(grid, json.loads(json_serialize(output)), "sym_output")
