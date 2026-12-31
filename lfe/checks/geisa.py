"""GEISA instantaneous quantities, with a phase enum violation as a negative control."""
import json

from lfe.worker import ASSETS, check


def run():
    return study(7500)


def study(charge_ma):
    from jsonschema import Draft202012Validator

    schema = json.loads((ASSETS / "data/schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    phase = {"message-version": 1, "phase": "PHASE_A", "voltage-micro-v": 240000000,
             "current-micro-a": charge_ma * 1000, "active-power-micro-w-sum": 240 * charge_ma * 1000}
    frame = {"geisa-instantaneous-quantities": {
        "message-version": 1, "timestamp-us": 1735689600000000, "phase-a": phase}}
    validator.validate(frame)
    watts = phase["active-power-micro-w-sum"] / 1e6
    check(phase["voltage-micro-v"] * phase["current-micro-a"] / 1e12 == watts, "si-conversion")
    phase["phase"] = "UNKNOWN_PHASE"
    check(not validator.is_valid(frame), "invalid-phase")
    return dict(voltage_v=phase["voltage-micro-v"] / 1e6, current_a=phase["current-micro-a"] / 1e6,
                power_w=watts, invalid_phase_refused=True)
