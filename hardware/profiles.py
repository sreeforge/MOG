"""Profile-specific, passive evidence conversions for DERs, facilities and mobile equipment."""
import re

from lfe.catalog import require
from .field import _octets
from .markup import tree
from .readings import Codec, Reading, numeric
from .values import fields, flag, integer, milli

SEP = "{urn:ieee:std:2030.5:ns}"
UPS = "1.3.6.1.2.1.33.1.2.4.0"


def _can(mapping, unit):
    fields(mapping, "index sub bytes signed exponent", "sdo-map")
    integer(mapping["index"], 1, 65535, "object-index")
    integer(mapping["sub"], 0, 255, "object-subindex")
    integer(mapping["bytes"], 1, 4, "object-size")
    integer(mapping["exponent"], -6, 6, "object-scale")
    flag(mapping["signed"])


def upload(mapping, unit, raw, at):
    """One expedited SDO upload response. Node/source assignment is a capture prerequisite."""
    data = _octets(raw, 8)
    size = mapping["bytes"]
    require(data[0] == (0x4f, 0x4b, 0x47, 0x43)[size-1], "expected-sdo-upload")
    require(int.from_bytes(data[1:3], "little") == mapping["index"] and data[3] == mapping["sub"],
            "sdo-binding")
    value = int.from_bytes(data[4:4+size], "little", signed=mapping["signed"])
    return Reading(milli(value, mapping["exponent"]))


def _quantity(mapping, unit):
    fields(mapping, "", "sep-map")
    require(unit in ("W", "var"), "power-unit")


def power(mapping, unit, raw, at):
    """Two IEEE 2030.5 quantity projections, outside an enclosing resource."""
    kind = "ActivePower" if unit == "W" else "ReactivePower"
    root = tree(raw, SEP + kind, "sep", size=512, nodes=3)
    require(not root.attrib and not (root.text or "").strip() and
            [n.tag for n in root] == [SEP+"multiplier", SEP+"value"], "power-quantity")
    for n in root:
        require(not len(n) and not n.attrib and not (n.tail or "").strip()
                and re.fullmatch(r"-?[0-9]{1,5}", n.text or ""), "power-field")
    scale = integer(int(root[0].text), -6, 6, "power-multiplier")
    return Reading(milli(integer(int(root[1].text), -32768, 32767, "power-integer"), scale))


def _percent(mapping, unit):
    fields(mapping, "", "percentage-map")
    require(unit == "%", "percentage-unit")


def _pack(mapping, unit):
    fields(mapping, "id", "battery-map")
    integer(mapping["id"], 0, 255, "battery-id")
    require(unit == "%", "percentage-unit")


def flight_pack(mapping, unit, raw, at):
    fields(raw, "id battery_remaining", "flight-pack")
    require(integer(raw["id"], 0, 255, "pack-id") == mapping["id"], "battery-binding")
    charge = integer(raw["battery_remaining"], -1, 100, "pack-percentage")
    if charge == -1:
        return Reading(None, "bad", "unknown-charge")
    return Reading(charge * 1000, detail="charge-only")


def agv(mapping, unit, raw, at):
    fields(raw, "batteryCharge charging", "vehicle-pack")
    charge = numeric(raw["batteryCharge"])
    require(0 <= charge <= 100, "vehicle-charge")
    if flag(raw["charging"]):
        return Reading(milli(charge), "uncertain", "charging")
    return Reading(milli(charge), detail="charge-only")


def ups(mapping, unit, raw, at):
    fields(raw, "oid integer", "ups-binding")
    require(raw["oid"] == UPS, "ups-scalar")
    return Reading(integer(raw["integer"], 0, 100, "ups-charge")*1000, detail="estimated-charge")


CODECS = {
    "sdo/v1": Codec("CANopen", "Classic", "Expedited SDO upload response", _can, upload),
    "sep/v1": Codec("IEEE 2030.5", "SEP power types", "ActivePower or ReactivePower XML",
                    _quantity, power),
    "ups/v1": Codec("UPS-MIB", "RFC 1628", "Estimated charge scalar, decoded binding", _percent, ups),
    "flight-pack/v1": Codec("MAVLink", "common 147", "BATTERY_STATUS charge projection",
                            _pack, flight_pack),
    "agv/v1": Codec("VDA 5050", "2.1.0", "batteryState charge fields", _percent, agv),
}
