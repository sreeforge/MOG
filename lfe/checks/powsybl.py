"""Model the finite source impedance explicitly in an IIDM network."""
import math

from electrical.radial import CASES, reference_for
from lfe.checks.feeder import feeder, series_loss
from lfe.worker import check


def study(energy_kwh, reactive_kvar, line_milliohm, reactance_milliohm, nominal_kv):
    import pypowsybl as pp

    p, q = energy_kwh * 1000, reactive_kvar * 1000
    net = pp.network.create_empty("MOG")
    levels = ["Ideal", "Sending", "Receiving"]
    net.create_voltage_levels(id=levels, topology_kind=["BUS_BREAKER"] * 3, nominal_v=[float(nominal_kv)] * 3)
    net.create_buses(id=["E", "A", "B"], voltage_level_id=levels)
    net.create_generators(id="source", voltage_level_id="Ideal", bus_id="E",
                          max_p=10.0, min_p=0.0, target_p=p/1e6, target_v=float(nominal_kv),
                          voltage_regulator_on=True)
    net.create_lines(id=["impedance", "line"], voltage_level1_id=levels[:2],
                     voltage_level2_id=levels[1:], bus1_id=["E", "A"], bus2_id=["A", "B"],
                     r=[0.12, line_milliohm/1000], x=[0.16, reactance_milliohm/1000],
                     g1=[0., 0.], g2=[0., 0.],
                     b1=[0., 0.], b2=[0., 0.])
    net.create_loads(id="load", voltage_level_id="Receiving", bus_id="B", p0=p/1e6, q0=q/1e6)
    options = pp.loadflow.Parameters(distributed_slack=False, provider_parameters={
        "slackBusSelectionMode": "NAME", "slackBusesIds": "Ideal_0",
        # The six-equation residual on a 100 MVA base must resolve
        # sub-millivar errors even when the active load is several MW.
        "newtonRaphsonConvEpsPerEq": "1e-13"})
    solution, = pp.loadflow.run_ac(net, parameters=options, provider="OpenLoadFlow")
    check(solution.status.name == "CONVERGED", "load-flow")
    line = net.get_lines().loc["line"]
    buses = net.get_buses().set_index("voltage_level_id")
    receiving = float(buses.loc["Receiving", "v_mag"]) * 1000
    loss = series_loss(receiving, p, q, line_milliohm / 1000, line.i1, (line.p1 + line.p2) * 1e6)
    actual = dict(sending_v=buses.loc["Sending", "v_mag"] * 1000,
                  receiving_v=receiving, current_a=line.i1, line_loss_w=loss,
                  load_w=-line.p2 * 1e6, load_var=-line.q2 * 1e6)
    expected = reference_for(feeder(energy_kwh, reactive_kvar, line_milliohm,
                                    reactance_milliohm, nominal_kv))
    for key, value in actual.items():
        check(math.isclose(expected[key], value, rel_tol=1e-8, abs_tol=0.0001), key)
    return {key: round(float(value), 3) + 0.0 for key, value in actual.items()}


def run():
    return {key: study(p / 1000, q / 1000, 400, 300, 10) for key, (p, q) in CASES.items()}
