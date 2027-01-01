"""Read small exports with explicit exchange context. No protocol sessions or subscriptions."""
import struct

from lfe.catalog import require
from .readings import Codec, Reading, numeric, same_time
from .values import (choice, code, fields, flag, hash_value, instant, integer, items, label, milli,
                     timestamp)


def _float32(value):
    """Normalize a decoded number to the declared field precision before rounding to milli-units."""
    original = numeric(value)
    result, = struct.unpack(">f", struct.pack(">f", original))
    require(not original or result, "below-resolution")
    return milli(result)


def _pmu(mapping, unit):
    fields(mapping, "id time_base configuration_sha256 frequency_format", "pmu-map")
    integer(mapping["id"], 1, 65534, "pmu-id")
    integer(mapping["time_base"], 1, 0xffffff, "pmu-time-base")
    hash_value(mapping["configuration_sha256"])
    require(mapping["frequency_format"] == "FLOAT" and unit == "Hz", "pmu-frequency")


def frequency(mapping, unit, raw, at):
    """One single-PMU frequency projection. No rounding of the source time to fit our clock."""
    fields(raw, "IDCODE SOC FRACSEC STAT FREQ configuration_sha256", "pmu-fields")
    require(integer(raw["IDCODE"], 1, 65534, "pmu-id") == mapping["id"] and
            raw["configuration_sha256"] == mapping["configuration_sha256"], "pmu-binding")
    seconds = integer(raw["SOC"], 0, 0xffffffff, "pmu-seconds")
    fraction = integer(raw["FRACSEC"], 0, 0xffffffff, "pmu-fraction")
    status = integer(raw["STAT"], 0, 65535, "pmu-status")
    ticks = fraction & 0xffffff
    base = mapping["time_base"]
    require(ticks < base, "pmu-fraction")
    ms, remainder = divmod(ticks*1000, base)
    require(not remainder, "pmu-time-resolution")
    same_time(at, instant(seconds*1000 + ms))
    value = _float32(raw["FREQ"])
    if fraction >> 24 or status:
        # Also withhold leap indicators, trigger flags and vendor-specific status.
        return Reading(None, "bad", "pmu-time-or-status")
    require(value > 0, "pmu-frequency")
    return Reading(value)


def _bilateral(mapping, unit):
    fields(mapping, "domain point bilateral_sha256", "iccp-map")
    code(mapping["domain"])
    code(mapping["point"])
    hash_value(mapping["bilateral_sha256"])
    require(unit != "state", "real-point")


def indication(mapping, unit, raw, at):
    """Redacted projection of an already-decoded point. Named flags avoid vendor bit numbering."""
    fields(raw, "domain point bilateral_sha256 value unit time_ms time_valid validity source normal",
           "iccp-fields")
    require(all(raw[k] == v for k, v in mapping.items()) and raw["unit"] == unit, "iccp-binding")
    same_time(at, instant(raw["time_ms"]))
    value = _float32(raw["value"])
    source = choice(raw["source"], ("TELEMETERED", "CALCULATED", "ENTERED", "ESTIMATED"), "iccp-source")
    validity = choice(raw["validity"], ("VALID", "HELD", "SUSPECT", "NOTVALID"), "iccp-validity")
    normal, timed = flag(raw["normal"]), flag(raw["time_valid"])
    if not timed or validity != "VALID":
        return Reading(None, "bad", "iccp-time-or-validity")
    if not normal or source != "TELEMETERED":
        return Reading(value, "uncertain", "iccp-source-or-normal")
    return Reading(value)


PERIOD_MS = {"PT15M": 900_000, "PT30M": 1_800_000, "PT1H": 3_600_000}


def _usage(mapping, unit):
    fields(mapping, "client resource event duration", "usage-map")
    code(mapping["client"])
    code(mapping["resource"])
    label(mapping["event"], 48)
    choice(mapping["duration"], PERIOD_MS, "usage-period")
    require(unit == "Wh", "usage-energy")


def usage(mapping, unit, raw, at):
    """One Direct Read usage interval, timestamped at the exclusive end of the period."""
    fields(raw, "clientName reportName eventID payloadDescriptors resources", "usage-fields")
    label(raw["reportName"])
    require(raw["clientName"] == mapping["client"] and raw["eventID"] == mapping["event"],
            "usage-binding")
    require(raw["payloadDescriptors"] == [dict(payloadType="USAGE", readingType="DIRECT_READ",
                                               units="KWH")], "usage-descriptor")
    resource, = items(raw["resources"], 1, "usage-resource", 1)
    fields(resource, "resourceName intervalPeriod intervals", "usage-resource")
    require(resource["resourceName"] == mapping["resource"], "usage-resource")
    period = fields(resource["intervalPeriod"], "start duration", "usage-period")
    require(period["duration"] == mapping["duration"], "usage-period")
    same_time(at, instant(timestamp(period["start"]) + PERIOD_MS[period["duration"]]))
    interval, = items(resource["intervals"], 1, "usage-interval", 1)
    fields(interval, "id payloads", "usage-interval")
    integer(interval["id"], 0, 0, "usage-index")
    payload, = items(interval["payloads"], 1, "usage-payload", 1)
    fields(payload, "type values", "usage-payload")
    require(payload["type"] == "USAGE", "usage-type")
    value, = items(payload["values"], 1, "usage-count", 1)
    require(numeric(value) >= 0, "negative-usage")
    return Reading(milli(value, 3))


CODECS = {
    "frequency/v1": Codec("IEEE C37.118.2", "2011", "Decoded single PMU FLOAT frequency",
                          _pmu, frequency),
    "indication/v1": Codec("ICCP/TASE.2", "Edition 2", "Data_RealQTimeTagExtended projection",
                           _bilateral, indication),
    "usage/v1": Codec("OpenADR", "3.1.0", "One DIRECT_READ USAGE interval in KWH", _usage, usage),
}
