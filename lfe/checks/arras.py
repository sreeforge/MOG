"""Solve all three phases explicitly with the upstream Arras powerflow solver."""
import cmath
import math

from electrical.radial import CASES, reference_for
from lfe.checks.feeder import feeder
from lfe.worker import check


def study(energy_kwh, reactive_kvar, line_milliohm, reactance_milliohm, nominal_kv):
    import arras_solver
    import numpy as np

    net = arras_solver.Network()
    base = nominal_kv * 1000 / math.sqrt(3)
    phases = [cmath.rect(base, -2 * math.pi * i / 3) for i in range(3)]

    def buses(label, kind):
        return [net.add_bus(label + str(i), base, voltage, kind)
                for i, voltage in enumerate(phases)]

    source = buses("source", "REF")
    sending = buses("sending", "PQ")
    receiving = buses("receiving", "PQ")
    line = complex(line_milliohm, reactance_milliohm) / 1000
    for left, right, z in [(source, sending, .12 + .16j), (sending, receiving, line)]:
        admittance = np.eye(3) / z
        net.add_branch(left, right, admittance, -admittance, -admittance, admittance)
    for phase in receiving:
        net.add_wye_load(phase, S=complex(energy_kwh, reactive_kvar) * 1000 / 3)
    result = arras_solver.solve(net, method="NR", tol=1e-11)
    check(result.success, "ac-load-flow")
    a, b = result.V[sending], result.V[receiving]
    amps = (a - b) / line
    demand = sum(b * amps.conjugate())
    actual = dict(sending_v=abs(a[1] - a[0]), receiving_v=abs(b[1] - b[0]),
                  current_a=abs(amps[0]), line_loss_w=sum(abs(amps)**2) * line.real,
                  load_w=demand.real, load_var=demand.imag)
    expected = reference_for(feeder(energy_kwh, reactive_kvar, line_milliohm,
                                    reactance_milliohm, nominal_kv))
    check(np.allclose(abs(amps), abs(amps[0]), atol=1e-8), "phase-balance")
    for key, value in actual.items():
        check(math.isclose(expected[key], value, rel_tol=1e-8, abs_tol=.0001), key)
    return {key: round(float(value), 3) + 0. for key, value in actual.items()}


def run():
    return {key: study(p / 1000, q / 1000, 400, 300, 10) for key, (p, q) in CASES.items()}
