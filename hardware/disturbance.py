"""Bounded, read-only COMTRADE-1999 ASCII excerpts. No protection or live signal path."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import re

from lfe.catalog import require
from .values import EPOCH, MAX_SCALE, choice, code, digest, fields, instant, integer, number

FORMAT = "comtrade-1999/v1"
PROFILE = "COMTRADE 1999 ASCII"
MAX_CHANNELS = 8
MAX_ROWS = 1024
MAX_CELLS = 4096


def _rows(raw, bound):
    require(type(raw) is str and 0 < len(raw) <= bound and raw.isascii(), "capture-text")
    text = raw.replace("\r\n", "\n").removesuffix("\n")
    require(re.fullmatch(r"[ -~\n]+", text) and "\n\n" not in text, "capture-text")
    return text.split("\n")


def _parts(row, count):
    parts = row.split(",", count)
    require(len(parts) == count, "capture-columns")
    return parts


def _int(value, low, high):
    require(re.fullmatch(r"-?[0-9]{1,10}", value), "capture-integer")
    return integer(int(value), low, high, "capture-range")


def _zone(value):
    require(type(value) is str and re.fullmatch(r"[+-](?:0[0-9]|1[0-4]):[0-5][0-9]", value)
            and value != "-00:00" and (value[1:3] != "14" or value.endswith(":00")), "capture-offset")
    return timezone(timedelta(minutes=(int(value[1:3])*60 + int(value[4:])) *
                              (-1 if value[0] == "-" else 1)))


def _utc(line, zone):
    match = re.fullmatch(r"([0-9]{2})/([0-9]{2})/([0-9]{4}),([0-9]{2}):([0-9]{2}):"
                         r"([0-9]{2})\.([0-9]{6})", line)
    require(match, "capture-timestamp")
    day, month, year, h, m, s, us = map(int, match.groups())
    try:
        dt = datetime(year, month, day, h, m, s, us, tzinfo=zone)
    except ValueError:
        raise ValueError("capture-timestamp") from None
    stamp = (dt - EPOCH) // timedelta(microseconds=1)
    instant(stamp // 1000)
    return stamp


def _channel(line, index, analog):
    seq, name, phase, circuit, *tail = _parts(line, 13 if analog else 5)
    require(_int(seq, 1, MAX_CHANNELS) == index, "capture-index")
    if circuit:
        code(circuit, "capture-alias")
    info = dict(id=code(name, "capture-alias"), phase=choice(phase, ("", "A", "B", "C", "N"),
                "capture-phase"), circuit=circuit, values_milli=[])
    if not analog:
        return dict(info, unit="state", normal=_int(tail[0], 0, 1)), None
    unit, a, b, skew, lo, hi, primary, secondary, side = tail
    low, high = _int(lo, -99999, 99998), _int(hi, -99999, 99998)
    require(low < high and number(a) != 0 and number(skew) == 0, "capture-scale")
    require(number(primary) > 0 and number(secondary) > 0, "capture-ratio")
    info.update(unit=choice(unit, ("A", "V"), "capture-unit"),
                side=choice(side, ("P", "S"), "capture-side"),
                primary=primary, secondary=secondary, multiplier=a, offset=b)
    return info, (low, high, number(a), number(b))


def _value(text, scale):
    if scale is None:
        return _int(text, 0, 1) * 1000
    low, high, a, b = scale
    sample = _int(text, -99999, 99999)
    if sample == 99999:
        return None
    require(low <= sample <= high, "capture-out-of-range")
    # The declared conversion is already on the indicated side. Do not apply CT/VT ratios twice.
    exact = (sample*a + b)*1000
    result = int(exact.to_integral_value(rounding=ROUND_HALF_EVEN))
    require(not exact or result, "below-resolution")
    return integer(result, -MAX_SCALE, MAX_SCALE, "reading-out-of-range")


def _summarize(channel):
    values = channel["values_milli"]
    if channel["unit"] == "state":
        channel["transitions"] = [i+1 for i in range(1, len(values)) if values[i] != values[i-1]]
        return
    good = [v for v in values if v is not None]
    missing = len(values)-len(good)
    # Whole-window descriptive RMS of normalized samples. Never fill a gap or estimate a phasor.
    rms = None if missing else (Decimal(sum(v*v for v in good))/len(good)).sqrt()
    channel.update(missing=missing, min_milli=min(good, default=None), max_milli=max(good, default=None),
                   rms_milli=None if rms is None else int(rms.to_integral_value(rounding=ROUND_HALF_EVEN)))


def _header(data):
    fields(data, "cfg dat utc_offset clock_error_us", "capture-fields")
    cfg = _rows(data["cfg"], 4096)
    require(len(cfg) >= 10, "capture-config")
    station, recorder, edition = _parts(cfg[0], 3)
    require(edition == "1999", "capture-edition")
    code(station, "capture-alias")
    code(recorder, "capture-alias")
    return cfg, station, recorder


def read(data, now):
    cfg, station, recorder = _header(data)
    zone = _zone(data["utc_offset"])
    error = data["clock_error_us"]
    if error is not None:
        integer(error, 0, 60_000_000, "capture-clock-error")
    count, analog, status = _parts(cfg[1], 3)
    n = _int(count, 1, MAX_CHANNELS)
    require(analog.endswith("A") and status.endswith("D"), "capture-counts")
    na, nd = _int(analog[:-1], 1, n), _int(status[:-1], 0, n)
    require(n == na + nd and len(cfg) == n+9, "capture-counts")
    frequency, rates, rate, start, trigger, encoding, multiplier = cfg[n+2:]
    require(number(frequency) in (50, 60) and rates == "1" and encoding == "ASCII"
            and number(multiplier) == 1, "capture-profile")
    hz, count = _parts(rate, 2)
    hz = number(hz)
    require(1 <= hz <= 1_000_000 and hz == hz.to_integral_value(), "capture-rate")
    hz, count = int(hz), _int(count, 2, MAX_ROWS)
    require(n*count <= MAX_CELLS, "capture-size")
    first, trigger_at = _utc(start, zone), _utc(trigger, zone)
    channels, scales = [], []
    for i in range(n):
        channel, scale = _channel(cfg[i+2], (i if i < na else i-na)+1, i < na)
        channels.append(channel)
        scales.append(scale)
    require(len({c["id"] for c in channels}) == n, "duplicate-channel")
    rows = _rows(data["dat"], 48_000)
    require(len(rows) == count, "capture-row-count")
    offsets = []
    with localcontext() as ctx:
        ctx.prec = 64
        for i, row in enumerate(rows):
            seq, timestamp, *samples = _parts(row, n+2)
            require(_int(seq, 1, count) == i+1, "capture-sequence")
            elapsed = _int(timestamp, 0, 9_999_999_999)
            # Keep exported microseconds. Allow only the <1 us quantization of a uniform rate.
            require((not i or elapsed > offsets[-1]) and
                    abs(elapsed*hz - i*1_000_000) < hz, "capture-time-grid")
            offsets.append(elapsed)
            for channel, scale, value in zip(channels, scales, samples):
                channel["values_milli"].append(_value(value, scale))
        for channel in channels:
            _summarize(channel)
    require(first <= trigger_at <= first+offsets[-1] <= instant(now)*1000, "capture-window")
    return dict(revision="mog.disturbance/v1", profile=PROFILE, station=station, recorder=recorder,
                frequency_hz=int(number(frequency)), samples_per_second=hz, offsets_us=offsets,
                start_us=first, trigger_us=trigger_at, clock_error_us=error, utc_offset=data["utc_offset"],
                channels=channels, source_sha256=digest(data), operational_authority=False)


def convert(doc, data, add):
    _, _, recorder = _header(data)
    add(doc, recorder, recorder, "fault-recorder", profile=PROFILE)
    doc["disturbance"] = data


def validate(site):
    doc = site.doc
    if "disturbance" not in doc:
        return None
    require(site.lane == "observed-export" and not site.points and not site.samples and
            not site.edges and len(site.assets) == 1 and
            not {"inspection", "bill", "response", "study_sha256"}.intersection(doc), "capture-isolation")
    trace = read(doc["disturbance"], site.now)
    asset = site.assets.get(trace["recorder"])
    require(asset and asset["kind"] == "fault-recorder" and asset["stage"] == "unverified" and
            asset["owner"] == site.owner and asset["source"] == doc["reference"] and
            asset.get("profile") == PROFILE and not asset.get("ports"), "capture-recorder")
    source = {k: doc[k] for k in ("name", "id", "owner", "reference", "now")}
    source.update(revision="mog.hardware-import/v1", format=FORMAT, data=doc["disturbance"])
    require(doc.get("source_sha256") == digest(source), "capture-source")
    return trace


def alignment(previous, current):
    """Compare trigger time intervals, never infer causal ordering from matching waveforms."""
    delta = current["trigger_us"] - previous["trigger_us"]
    a, b = previous["clock_error_us"], current["clock_error_us"]
    error = None if a is None or b is None else a + b
    state = ("unknown" if error is None else "overlap" if abs(delta) <= error else
             "earlier" if delta < 0 else "later")
    return dict(baseline=previous["recorder"], candidate=current["recorder"], delta_us=delta,
                combined_error_us=error, candidate_trigger=state)
