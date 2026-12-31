"""Shared synthetic assumptions and units for independently executed balanced solvers."""
import math

from electrical.radial import pgm_input
from lfe.worker import check

FIELDS = ("sending_v", "receiving_v", "current_a", "line_loss_w", "load_w", "load_var")


def feeder(energy_kwh, reactive_kvar, line_milliohm, reactance_milliohm, nominal_kv):
    """The one-hour energy total is the active mean load in kW."""
    doc = pgm_input("loaded")
    data = doc["data"]
    nominal = float(nominal_kv * 1000)
    for node in data["node"]:
        node["u_rated"] = nominal
    # Retain the same 0.12 + 0.16j ohm source impedance at each voltage.
    data["source"][0]["sk"] = nominal**2 / 0.2
    data["line"][0].update(r1=line_milliohm / 1000, x1=reactance_milliohm / 1000)
    data["sym_load"][0].update(p_specified=float(energy_kwh * 1000),
                               q_specified=float(reactive_kvar * 1000))
    return doc


def series_loss(receiving_v, load_w, load_var, resistance_ohm, current_a, terminal_loss_w):
    """Loss on a balanced series line carrying the specified constant power."""
    # The native solution gives line-to-line voltage at the receiving bus.
    # Use |S|² / |V|² = 3|I|² before rounding. Subtracting two large MW
    # readings directly loses precision on lightly loaded, short lines.
    check(receiving_v > 0 and resistance_ohm > 0 and current_a >= 0, "series-measurement")
    loss = (load_w**2 + load_var**2) * resistance_ohm / receiving_v**2
    for other in (3 * current_a**2 * resistance_ohm, terminal_loss_w):
        check(math.isclose(loss, other, rel_tol=1e-8, abs_tol=.0001), "line-power-balance")
    return loss
