"""Solve a small balanced network built from SOGNO CIMpy's imported CGMES objects."""
import math
from pathlib import Path
import tempfile

from electrical.radial import reference_for
from lfe.checks.feeder import feeder, series_loss
from lfe.worker import check


def run():
    return study(1800, 650, 400, 300, 10)


def study(energy_kwh, reactive_kvar, line_milliohm, reactance_milliohm, nominal_kv):
    from cimpy.cimimport import cim_import

    # Keep equipment and the steady-state hypothesis separate. The references
    # below are local RDF identifiers. No document or namespace is fetched.
    header = """<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
        xmlns:md="http://iec.ch/TC57/61970-552/ModelDescription/1#"
        xmlns:cim="http://iec.ch/TC57/2013/CIM-schema-cim16#">"""
    equipment = f"""{header}
      <md:FullModel rdf:about="urn:uuid:00000000-0000-4000-8000-000000000001">
        <md:Model.profile>http://entsoe.eu/CIM/EquipmentCore/3/1</md:Model.profile>
      </md:FullModel>
      <cim:BaseVoltage rdf:ID="_rated">
        <cim:BaseVoltage.nominalVoltage>{nominal_kv}</cim:BaseVoltage.nominalVoltage>
      </cim:BaseVoltage>
      <cim:ACLineSegment rdf:ID="_line">
        <cim:ConductingEquipment.BaseVoltage rdf:resource="#_rated"/>
        <cim:ACLineSegment.r>{line_milliohm/1000}</cim:ACLineSegment.r>
        <cim:ACLineSegment.x>{reactance_milliohm/1000}</cim:ACLineSegment.x>
      </cim:ACLineSegment>
      <cim:EnergyConsumer rdf:ID="_load"/>
    </rdf:RDF>"""
    hypothesis = f"""{header}
      <md:FullModel rdf:about="urn:uuid:00000000-0000-4000-8000-000000000002">
        <md:Model.DependentOn rdf:resource="urn:uuid:00000000-0000-4000-8000-000000000001"/>
        <md:Model.profile>http://entsoe.eu/CIM/SteadyStateHypothesis/1/1</md:Model.profile>
      </md:FullModel>
      <cim:EnergyConsumer rdf:about="#_load">
        <cim:EnergyConsumer.p>{energy_kwh/1000}</cim:EnergyConsumer.p>
        <cim:EnergyConsumer.q>{reactive_kvar/1000}</cim:EnergyConsumer.q>
      </cim:EnergyConsumer>
    </rdf:RDF>"""
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for name, content in (("EQ", equipment), ("SSH", hypothesis)):
            path = Path(folder) / (name + ".xml")
            path.write_text(content, encoding="utf-8")
            paths.append(str(path))
        model = cim_import(paths, "cgmes_v2_4_15")["topology"]
    line, demand = model["_line"], model["_load"]
    check(line.BaseVoltage is model["_rated"], "voltage-link")
    check(all(line.serializationProfile[k] == "EQ" for k in ("BaseVoltage", "r", "x"))
          and all(demand.serializationProfile[k] == "SSH" for k in ("p", "q")), "model-profiles")
    result = dict(nominal_v=line.BaseVoltage.nominalVoltage * 1000, line_r_ohm=line.r,
                  line_x_ohm=line.x, load_w=round(demand.p * 1e6, 6), load_var=round(demand.q * 1e6, 6))
    check(result == dict(nominal_v=nominal_kv * 1000, line_r_ohm=line_milliohm / 1000,
                         line_x_ohm=reactance_milliohm / 1000, load_w=energy_kwh * 1000,
                         load_var=reactive_kvar * 1000), "imported-values")
    result["flow"] = solve(result)
    target = reference_for(feeder(energy_kwh, reactive_kvar, line_milliohm,
                                  reactance_milliohm, nominal_kv))
    for name, value in result["flow"].items():
        check(math.isclose(target[name], value, rel_tol=0., abs_tol=.0006), name)
    return result


def refine_voltage(slack, measured, load, impedance):
    """Remove the residual left by PyVolt's fixed per-unit stopping threshold."""
    # The constant-power load and both series branches carry the same current.
    # For line-to-line voltages, sqrt(3) I = conjugate(S / V). A nanovolt
    # change in V can move line loss across a milliwatt rounding boundary.
    voltage = measured
    for _ in range(8):
        check(abs(voltage) > 0, "series-voltage")
        updated = slack - impedance * (load / voltage).conjugate()
        check(abs(updated - measured) <= abs(slack) * 1e-9, "voltage-residual")
        if abs(updated - voltage) <= 1e-10:
            return abs(updated)
        voltage = updated
    raise ValueError("voltage-convergence")


def solve(imported):
    from pyvolt import network, nv_powerflow

    # Node voltages are line-to-line volts. A 1 MVA three-phase base gives SI
    # currents and powers directly. Positive demand is a negative node injection.
    common = dict(base_voltage=imported["nominal_v"], base_apparent_power=1e6)
    system = network.System()
    for index, label in enumerate(("source", "sending", "receiving")):
        node = network.Node(uuid=label, index=index, v_mag=imported["nominal_v"],
                            p=-imported["load_w"] if index == 2 else 0.,
                            q=-imported["load_var"] if index == 2 else 0., **common)
        if index == 0:
            node.type = network.BusType.SLACK
        system.nodes.append(node)
    source, sending, receiving = system.nodes
    equivalent = complex(.12, .16)
    system.branches = [
        network.Branch("equivalent", equivalent.real, equivalent.imag, source, sending, **common),
        network.Branch("line", imported["line_r_ohm"], imported["line_x_ohm"],
                       sending, receiving, **common),
    ]
    system.Ymatrix_calc()
    solution, iterations = nv_powerflow.solve(system)
    check(0 < iterations <= 40, "convergence")
    slack, a, b = solution.get_voltages(pu=False)
    line = solution.branches[1]
    demand = -line.power2
    # Use the refinement only in the loss calculation. Report the solver's
    # own bus voltages, current and received power, and check both native losses.
    load = complex(imported["load_w"], imported["load_var"])
    impedance = equivalent + complex(imported["line_r_ohm"], imported["line_x_ohm"])
    voltage = refine_voltage(slack, b, load, impedance)
    loss = series_loss(voltage, load.real, load.imag, imported["line_r_ohm"],
                       abs(line.current), (line.power + line.power2).real)
    values = dict(sending_v=abs(a), receiving_v=abs(b), current_a=abs(line.current),
                  line_loss_w=loss, load_w=demand.real, load_var=demand.imag)
    return {key: round(float(value), 3) for key, value in values.items()}
