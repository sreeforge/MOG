"""Exercise the Power Grid Model parser, validator and Newton-Raphson solver."""
from electrical.native import _compare, qualify, solve
from electrical.radial import reference_for
from lfe.checks.feeder import FIELDS, feeder, series_loss


def run():
    report = qualify()
    return {name: {key: round(row["comparison"]["values"][key], 3) for key in FIELDS}
            for name, row in report["cases"].items()}


def study(energy_kwh, reactive_kvar, line_milliohm, reactance_milliohm, nominal_kv):
    document = feeder(energy_kwh, reactive_kvar, line_milliohm, reactance_milliohm, nominal_kv)
    actual = _compare(reference_for(document), solve(document))["values"]
    actual["line_loss_w"] = series_loss(actual["receiving_v"], energy_kwh * 1000, reactive_kvar * 1000,
                                        line_milliohm / 1000, actual["current_a"], actual["line_loss_w"])
    return {key: round(float(actual[key]), 3) + 0.0 for key in FIELDS}
