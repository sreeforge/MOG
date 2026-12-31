"""Validate an OCPP 2.0.1 MeterValues payload and apply the upstream mapper and energy utility."""
import json

from lfe.worker import ASSETS, check
from .typescript import invoke

PROGRAM = """
['types', 'ocpp', 'mapper', 'energy'].forEach(compile);
// Export only the two upstream enum modules used by the selected code.
write('node_modules/@citrineos/types/index.js',
      "module.exports = {...require('../../../types'), OCPP2_0_1: require('../../../ocpp')};");
const {MeterValueMapper: mapper} = require('./mapper');
const {MeterValueUtils: utility} = require('./energy');
const [event] = params.meterValue;
const decoded = mapper.fromMeterValueType(event);
const encoded = mapper.toMeterValueType(decoded);
const [sample] = encoded.sampledValue;
assert.equal(encoded.timestamp, event.timestamp);
assert.equal(sample.measurand, 'Power.Active.Import');
assert.equal(sample.unitOfMeasure.unit, 'W');
assert.equal(sample.value, event.sampledValue[0].value);
assert.throws(() => mapper.toSampledValueTypes([]));
function register(timestamp, context, value) {
    return mapper.fromMeterValueType({timestamp, sampledValue: [{
        value, context, measurand: 'Energy.Active.Import.Register', unitOfMeasure: {unit: 'Wh'}
    }]});
}
// One synthetic hour at the measured constant power. Submit the readings out of order.
const values = [register('2025-01-01T01:00:00.000Z', 'Transaction.End', 5000 + sample.value),
                register(event.timestamp, 'Transaction.Begin', 5000)];
const energy = utility.getTotalKwh(values, 0);
console.log(JSON.stringify({watts: sample.value, energy, start: utility.getMeterStart(values)}));
"""


def run():
    return study(1800)


def study(meter_w):
    from jsonschema import Draft7Validator

    schema = json.loads((ASSETS / "data/schema.json").read_bytes())
    Draft7Validator.check_schema(schema)
    validator = Draft7Validator(schema)
    sample = {"value": float(meter_w), "measurand": "Power.Active.Import", "unitOfMeasure": {"unit": "W"}}
    payload = {"evseId": 1, "meterValue": [{"timestamp": "2025-01-01T00:00:00.000Z",
                                            "sampledValue": [sample]}]}
    validator.validate(payload)
    sample["value"] = "1800 W"
    check(not validator.is_valid(payload), "invalid-measurement")
    sample["value"] = float(meter_w)
    mapped = invoke(PROGRAM, payload)
    check(mapped["watts"] == meter_w and mapped["start"] == 5, "meter-start")
    check(abs(mapped["energy"] - meter_w / 1000) < 1e-8, "energy-difference")
    return dict(ocpp="2.0.1", message="MeterValues", request=payload, invalid_value_refused=True,
                constant_hour_kwh=round(mapped["energy"], 6))
