"""Reconstruct line flows from phasors with the GridFM DataKit balance routines."""
import cmath
import math

from electrical.radial import reference_for
from lfe.checks.feeder import feeder
from lfe.worker import check


def run():
    return study(1800, 650, 400, 300, 10)


def branch_power(v, drop, y_series, measured):
    """Resolve terminal and series powers using the shunt-free branch admittance."""
    # Keep the small complex voltage difference before polar conversion.
    # A 1 MVA base converts the per-unit complex powers directly to W and var.
    current = y_series * drop
    demand = v * current.conjugate() * 1e6
    supply = (v + drop) * current.conjugate() * 1e6
    loss = drop * current.conjugate() * 1e6
    result = dict(injection_w=supply.real, injection_var=supply.imag,
                  load_w=demand.real, load_var=demand.imag,
                  line_loss_w=loss.real, line_loss_var=loss.imag)
    for key, value in result.items():
        check(math.isclose(measured[key], value, abs_tol=.0001), "branch-power-balance")
    return result


def study(energy_kwh, reactive_kvar, line_milliohm, reactance_milliohm, nominal_kv):
    import pandas as pd
    from power_balance import compute_branch_admittances, compute_branch_powers_vectorized

    # Rotate into the receiving bus reference frame on a 1 MVA base.
    case = reference_for(feeder(energy_kwh, reactive_kvar, line_milliohm,
                                reactance_milliohm, nominal_kv))
    v = case["receiving_v"] / (1000 * nominal_kv)
    impedance = complex(line_milliohm, reactance_milliohm) / (1000 * nominal_kv**2)
    drop = impedance * complex(energy_kwh, -reactive_kvar) / (1000 * v)
    u = v + drop
    buses = pd.DataFrame(dict(scenario=[0, 0], bus=[1, 2], Vm=[abs(u), v],
                              Va=[math.degrees(cmath.phase(u)), 0.]))
    admittances = compute_branch_admittances(impedance.real, impedance.imag, 0., 1., 0.)
    line = dict(scenario=0, from_bus=1, to_bus=2)
    for key, value in zip(("Yff", "Yft", "Ytf", "Ytt"), admittances, strict=True):
        line[key + "_r"] = float(value.real)
        line[key + "_i"] = float(value.imag)
    values = compute_branch_powers_vectorized(pd.DataFrame([line]), buses, dc=False, sn_mva=1.)
    p, q, end_p, end_q = (float(column[0]) * 1e6 for column in values)
    measured = dict(injection_w=p, injection_var=q, load_w=-end_p, load_var=-end_q,
                    line_loss_w=p + end_p, line_loss_var=q + end_q)
    for key, actual in measured.items():
        check(math.isclose(actual, case[key], abs_tol=.0001), key)
    result = branch_power(v, drop, complex(admittances[0]), measured)
    return {key: round(value, 3) for key, value in result.items()}
