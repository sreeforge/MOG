"""Wired instrument samples and extracted, read-only application data. No link layer."""
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import re
import struct

from lfe.catalog import require
from .readings import Codec, Reading
from .values import fields, flag, integer, items, milli, scaled


def _octets(value, length):
    require(type(value) is str and len(value) == length * 2
            and re.fullmatch(r"[a-fA-F0-9]+", value), "object-length")
    return bytes.fromhex(value)


def _decimal(mapping, unit):
    fields(mapping, "exponent", "integer-map")
    integer(mapping["exponent"], -6, 6, "decimal-exponent")


def _loop(mapping, unit):
    fields(mapping, "low_milli high_milli", "loop-map")
    low = scaled(mapping["low_milli"], unit)
    high = scaled(mapping["high_milli"], unit)
    require(low < high and unit != "state", "loop-range")


def loop(mapping, unit, raw, at):
    """Input in microamps. Hold a loop fault, never extrapolate an unsafe value."""
    microamps = integer(raw, -100_000, 100_000, "loop-current")
    if not 4000 <= microamps <= 20000:
        return Reading(None, "bad", "outside-loop")
    low, high = mapping["low_milli"], mapping["high_milli"]
    with localcontext() as ctx:
        ctx.prec = 30
        value = Decimal((microamps - 4000) * (high - low)) / 16000 + low
        return Reading(int(value.to_integral_value(rounding=ROUND_HALF_EVEN)))


def _contact(mapping, unit):
    fields(mapping, "closed_means_active", "contact-map")
    require(unit == "state", "contact-unit")
    flag(mapping["closed_means_active"])


def contact(mapping, unit, raw, at):
    return Reading(1000 if flag(raw) == mapping["closed_means_active"] else 0)


def _register(mapping, unit):
    fields(mapping, "function register signed exponent missing", "register-map")
    integer(mapping["function"], 3, 4, "read-function")
    integer(mapping["register"], 0, 65535, "register-index")
    flag(mapping["signed"])
    integer(mapping["exponent"], -6, 6, "decimal-exponent")
    if mapping["missing"] is not None:
        integer(mapping["missing"], 0, 65535, "register-sentinel")


def _pdu(raw, mapping, count):
    # The response lacks an address. Bind the capture's independent zero-based register.
    fields(raw, "register pdu", "read-response")
    require(integer(raw["register"], 0, 65535, "register-index") == mapping["register"],
            "different-register")
    text = raw["pdu"]
    if type(text) is str and len(text) == 4:
        data = _octets(text, 2)
        require(data[0] == mapping["function"] + 128 and data[1] != 0, "invalid-exception")
        return None
    data = _octets(text, 2 + count * 2)
    require(data[0] == mapping["function"] and data[1] == 2 * count, "read-response")
    return data[2:]


def register(mapping, unit, raw, at):
    word = _pdu(raw, mapping, 1)
    if word is None:
        return Reading(None, "bad", "read-exception")
    if int.from_bytes(word, "big") == mapping["missing"]:
        return Reading(None, "bad", "register-sentinel")
    return Reading(milli(int.from_bytes(word, "big", signed=mapping["signed"]), mapping["exponent"]))


def _solar(mapping, unit):
    fields(mapping, "register function", "inverter-map")
    integer(mapping["register"], 0, 65534, "register-index")
    require(integer(mapping["function"], 3, 3, "read-function") and unit == "W", "inverter-watts")


def inverter(mapping, unit, raw, at):
    pair = _pdu(raw, mapping, 2)
    if pair is None:
        return Reading(None, "bad", "read-exception")
    watts, exponent = struct.unpack(">hh", pair)
    if -32768 in (watts, exponent):
        return Reading(None, "bad", "missing-power")
    return Reading(milli(watts, integer(exponent, -6, 6, "inverter-scale")))


def analog(mapping, unit, raw, at):
    """One DNP3 G30v1 object body after index resolution. No application or link headers."""
    flags, value = struct.unpack("<Bi", _octets(raw, 5))
    if flags != 1:
        return Reading(None, "bad", "analog-flags")
    return Reading(milli(value, mapping["exponent"]))


def _asdu(mapping, unit, *, serial=False):
    lengths = " cause_bytes station_bytes object_bytes" if serial else ""
    fields(mapping, "station object type exponent"+lengths, "asdu-map")
    if serial:
        integer(mapping["cause_bytes"], 1, 2, "cause-width")
        integer(mapping["station_bytes"], 1, 2, "address-width")
        integer(mapping["object_bytes"], 1, 3, "object-width")
    # A station broadcast address cannot identify a unique measurement.
    common = mapping.get("station_bytes", 2)
    address = mapping.get("object_bytes", 3)
    integer(mapping["station"], 1, (1 << (common*8))-2, "common-address")
    integer(mapping["object"], 1, (1 << (address*8))-1, "object-address")
    require(integer(mapping["type"], 1, 13, "asdu-type") in (1, 11, 13), "asdu-type")
    integer(mapping["exponent"], -6, 6, "decimal-exponent")
    if mapping["type"] == 1:
        require(unit == "state" and not mapping["exponent"], "indication-unit")
    else:
        require(unit != "state", "measured-unit")


def asdu(mapping, unit, raw, at):
    """One spontaneous object, no embedded clock. The point must provide capture time."""
    kind = mapping["type"]
    common = 2 + mapping.get("cause_bytes", 2)
    obj = common + mapping.get("station_bytes", 2)
    payload = obj + mapping.get("object_bytes", 3)
    data = _octets(raw, payload + {1: 1, 11: 3, 13: 5}[kind])
    require(data[:common] == bytes((kind, 1, 3, 0))[:common], "asdu-header")
    require(int.from_bytes(data[common:obj], "little") == mapping["station"] and
            int.from_bytes(data[obj:payload], "little") == mapping["object"], "asdu-binding")
    if kind == 1:
        if data[payload] & 0xfe:
            return Reading(None, "bad", "indication-quality")
        return Reading(1000 * data[payload])
    if data[-1]:
        return Reading(None, "bad", "measurement-quality")
    value, = struct.unpack("<h" if kind == 11 else "<f", data[payload:-1])
    return Reading(milli(value, mapping["exponent"]))



CODECS = {
    "loop/v1": Codec("current-loop", "4-20mA", "Linear microamp sample", _loop, loop),
    "contact/v1": Codec("dry-contact", "binary", "Closed-state boolean", _contact, contact),
    "register/v1": Codec("Modbus", "1.1b3", "03/04 response PDU, one word", _register, register),
    "solar/v1": Codec("SunSpec Modbus", "103", "AC watts and scale pair, 03 PDU", _solar, inverter),
    "dnp-analog/v1": Codec("DNP3", "1815-2012", "Group 30 variation 1 body", _decimal, analog),
    "serial-asdu/v1": Codec("IEC 60870-5-101", "2003+A1:2015", "Mapped spontaneous ASDU, 1/11/13",
                            lambda m, u: _asdu(m, u, serial=True), asdu),
    "asdu/v1": Codec("IEC 60870-5-104", "2006", "Single spontaneous ASDU, 1/11/13", _asdu, asdu),
}


def _meter(mapping, unit):
    fields(mapping, "obis tag exponent", "meter-map")
    parts = items(mapping["obis"], 6, "obis-length", 6)
    for octet in parts:
        integer(octet, 0, 255, "obis-octet")
    require(integer(mapping["tag"], 5, 18, "meter-tag") in (5, 6, 16, 18), "meter-tag")
    integer(mapping["exponent"], -6, 6, "decimal-exponent")


def meter(mapping, unit, raw, at):
    """An extracted COSEM Data value. OBIS, unit and scaler are separate mapping inputs."""
    fields(raw, "obis data", "meter-fragment")
    for octet in items(raw["obis"], 6, "obis-length", 6):
        integer(octet, 0, 255, "obis-octet")
    require(raw["obis"] == mapping["obis"], "object-mismatch")
    tag = mapping["tag"]
    data = _octets(raw["data"], 5 if tag in (5, 6) else 3)
    require(data[0] == tag, "data-tag-mismatch")
    return Reading(milli(int.from_bytes(data[1:], "big", signed=tag in (5, 16)), mapping["exponent"]))


def _building(mapping, unit):
    fields(mapping, "instance", "building-map")
    integer(mapping["instance"], 0, 4_194_302, "object-instance")
    require(unit != "state", "real-unit")


def building(mapping, unit, raw, at):
    fields(raw, "instance present_value", "building-fragment")
    require(integer(raw["instance"], 0, 4_194_302, "object-instance") == mapping["instance"],
            "object-mismatch")
    data = _octets(raw["present_value"], 5)
    require(data[0] == 0x44, "expected-real")
    return Reading(milli(struct.unpack(">f", data[1:])[0]))


CODECS.update({
    "cosem/v1": Codec("DLMS/COSEM", "Blue Book 17", "Tagged integer Data, OBIS supplied",
                      _meter, meter),
    "building/v1": Codec("BACnet", "REAL", "Analog Input Present_Value application tag",
                         _building, building),
})
