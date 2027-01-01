"""Offline structured message adapters. No subscription, session, vendor SDK or RPC client."""
from lfe.catalog import require
from .readings import Codec, Reading, numeric, same_time
from .values import (MAX_SCALE, choice, code, fields, flag, integer, items, label, milli, number,
                     timestamp)


def _meter_map(mapping, unit):
    fields(mapping, "outlet", "outlet-map")
    integer(mapping["outlet"], 1, 65535, "outlet-id")
    require(unit in ("W", "Wh"), "charging-unit")


def _ocpp(mapping, unit, raw, at, *, modern):
    key = "evseId" if modern else "connectorId"
    fields(raw, key + " meterValue", "meter-values")
    require(integer(raw[key], 1, 65535, "outlet-id") == mapping["outlet"], "outlet-mismatch")
    event, = items(raw["meterValue"], 1, "single-event", 1)
    fields(event, "timestamp sampledValue", "meter-event")
    same_time(at, timestamp(event["timestamp"]))
    measured, = items(event["sampledValue"], 1, "single-reading", 1)
    if modern:
        fields(measured, "measurand unitOfMeasure value", "sample-201")
        spec = fields(measured["unitOfMeasure"], "unit", "charging-units", "multiplier")
        scale = integer(spec.get("multiplier", 0), -6, 6, "charging-multiplier")
        value = numeric(measured["value"])
    else:
        fields(measured, "measurand unit value", "sample-16")
        spec = measured
        require(type(measured["value"]) is str, "charging-text")
        value, scale = measured["value"], 0
    require(measured["measurand"] == ("Power.Active.Import" if unit == "W" else
            "Energy.Active.Import.Register"), "charging-quantity")
    allowed = (unit,) if modern else (unit, "k" + unit)
    choice(spec["unit"], allowed, "charging-unit")
    require(number(value) >= 0, "negative-import")
    return Reading(milli(value, scale + (3 if spec["unit"] != unit else 0)))


def charging_16(mapping, unit, raw, at):
    return _ocpp(mapping, unit, raw, at, modern=False)


def charging_201(mapping, unit, raw, at):
    return _ocpp(mapping, unit, raw, at, modern=True)


def _ua_map(mapping, unit):
    fields(mapping, "type", "ua-map")
    kind = integer(mapping["type"], 1, 11, "built-in-type")
    require(kind in (1, 6, 11) and (kind == 1) == (unit == "state"), "unsupported-variant")


def data_value(mapping, unit, raw, at):
    fields(raw, "UaType Value SourceTimestamp", "data-value", "Status ServerTimestamp")
    same_time(at, timestamp(raw["SourceTimestamp"]))
    if "ServerTimestamp" in raw:
        require(timestamp(raw["ServerTimestamp"]) >= at, "server-clock-order")
    kind = integer(raw["UaType"], 1, 11, "built-in-type")
    require(kind == mapping["type"], "variant-mismatch")
    value = raw["Value"]
    if kind == 1:
        decoded = 1000 * int(flag(value))
    elif kind == 6:
        decoded = milli(integer(value, -(2**31), 2**31 - 1, "int32"))
    else:
        decoded = milli(numeric(value))
    if "Status" in raw:
        status = fields(raw["Status"], "Code", "status-code")
        mask = integer(status["Code"], 0, 2**32-1, "status-code")
        if mask:
            return Reading(None, "bad", "ua-status") if mask >= 2**31 else Reading(
                decoded, "uncertain", "ua-status")
    return Reading(decoded)


def _sensor_map(mapping, unit):
    fields(mapping, "id", "sensor-map")
    code(mapping["id"], "sensor-id")
    require(unit == "C", "temperature-unit")


def facility(mapping, unit, raw, at):
    """DMTF Sensor projection. Omit links, IP addresses, OEM data and credentials upstream."""
    fields(raw, "@odata.type Id ReadingType ReadingTime Status Reading ReadingUnits",
           "sensor-object", "Name")
    require(raw["@odata.type"] == "#Sensor.v1_11_0.Sensor" and raw["Id"] == mapping["id"],
            "sensor-identity")
    if "Name" in raw:
        label(raw["Name"])
    require(raw["ReadingType"] == "Temperature" and raw["ReadingUnits"] == "C", "sensor-unit")
    same_time(at, timestamp(raw["ReadingTime"]))
    state = fields(raw["Status"], "State Health", "sensor-status")
    code(state["State"], "sensor-state")
    choice(state["Health"], ("OK", "Warning", "Critical"), "sensor-health")
    if raw["Reading"] is not None:
        numeric(raw["Reading"])
    if state["State"] != "Enabled" or raw["Reading"] is None or state["Health"] == "Critical":
        return Reading(None, "bad", "sensor-unavailable")
    reading = milli(raw["Reading"])
    if state["Health"] != "OK":
        return Reading(reading, "uncertain", "sensor-health")
    return Reading(reading)


def _frame_map(mapping, unit, expected):
    fields(mapping, "frame", "frame-map")
    code(mapping["frame"])
    require(unit == expected, "robot-unit")


def _stamp(mapping, header, at):
    fields(header, "frame_id stamp", "message-header")
    require(header["frame_id"] == mapping["frame"], "frame-id")
    stamp = fields(header["stamp"], "sec nanosec", "message-stamp")
    seconds = integer(stamp["sec"], 0, 2**31 - 1, "seconds")
    ns = integer(stamp["nanosec"], 0, 999_999_999, "nanoseconds")
    require(ns % 1_000_000 == 0, "submillisecond-stamp")
    same_time(at, seconds * 1000 + ns // 1_000_000)


def battery(mapping, unit, raw, at):
    fields(raw, "header percentage present power_supply_health", "battery-projection")
    _stamp(mapping, raw["header"], at)
    health = integer(raw["power_supply_health"], 0, 8, "battery-health")
    value = raw["percentage"]
    if value is not None:
        require(0 <= numeric(value) <= 1, "charge-fraction")
    if not flag(raw["present"]) or value is None or health > 1:
        return Reading(None, "bad", "battery-unavailable")
    return Reading(milli(value, 2), "good" if health else "uncertain",
                   "decoded" if health else "unknown-health")


def temperature(mapping, unit, raw, at):
    fields(raw, "header temperature variance", "temperature-message")
    _stamp(mapping, raw["header"], at)
    require(numeric(raw["variance"]) >= 0, "negative-variance")
    return Reading(milli(numeric(raw["temperature"])), detail=(
        "decoded" if raw["variance"] else "unknown-variance"))


def _tag_map(mapping, unit):
    fields(mapping, "tag", "tag-map")
    code(mapping["tag"], "tag-id")


def tag_value(mapping, unit, raw, at):
    fields(raw, "tag unit milli", "tag-payload")
    require(raw["tag"] == mapping["tag"] and raw["unit"] == unit, "tag-binding")
    return Reading(integer(raw["milli"], -MAX_SCALE, MAX_SCALE, "tag-reading"))


def snapshot(mapping, unit, raw, at):
    """Read one redacted PI Web API Stream.GetEnd object. Bind the stream out of band."""
    fields(raw, "Timestamp UnitsAbbreviation Good Questionable Substituted Annotated Value",
           "historian-snapshot")
    same_time(at, timestamp(raw["Timestamp"]))
    require(raw["UnitsAbbreviation"] == unit, "historian-unit")
    good, suspect, substituted, annotated = (flag(raw[k]) for k in
                                              ("Good", "Questionable", "Substituted", "Annotated"))
    if raw["Value"] is not None or good:
        numeric(raw["Value"])
    if not good:
        return Reading(None, "bad", "historian-bad")
    value = milli(raw["Value"])
    if suspect or substituted:
        return Reading(value, "uncertain", "historian-substituted" if substituted else
                       "historian-questionable")
    return Reading(value, detail="annotated" if annotated else "decoded")


CODECS = {
    "snapshot/v1": Codec("PI Web API", "Stream.GetEnd", "Timed numeric value fields",
                         _tag_map, snapshot),
    "charging-16/v1": Codec("OCPP", "1.6J", "MeterValues, single import", _meter_map, charging_16),
    "charging-201/v1": Codec("OCPP", "2.0.1", "MeterValues, single import", _meter_map, charging_201),
    "ua/v1": Codec("OPC UA JSON", "1.05", "Scalar DataValue, type 1/6/11", _ua_map, data_value),
    "facility/v1": Codec("Redfish", "Sensor.v1_11_0", "Temperature fields", _sensor_map, facility),
    "robot-battery/v1": Codec("ROS 2", "Jazzy", "sensor_msgs/BatteryState projection",
                              lambda m, u: _frame_map(m, u, "%"), battery),
    "robot-temperature/v1": Codec("ROS 2", "Jazzy", "sensor_msgs/Temperature",
                                  lambda m, u: _frame_map(m, u, "C"), temperature),
    "historian/v1": Codec("MOG tags", "1", "Historian interchange", _tag_map, tag_value),
    "cim/v1": Codec("CIM16", "CGMES 2.4.15", "Imported EQ/SSH projection", _tag_map, tag_value),
    "study/v1": Codec("MOG study", "1", "Modeled interval projection", _tag_map, tag_value),
}
