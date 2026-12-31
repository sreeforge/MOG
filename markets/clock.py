"""Local trading days on a bounded IANA snapshot. All arithmetic is in whole minutes."""
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
import re

from lfe.catalog import decode, require, sha


TABLE_SHA256 = "ea84ae10e6a837fc78f9cb9c2202987f82b5460897eb704a540aea80e292893d"
STEPS = (5, 15, 30, 60)
EPOCH = datetime(1970, 1, 1)
FIXED = re.compile(r"UTC([+-])([0-9]{2}):(00|15|30|45)")


@lru_cache(maxsize=1)
def _clocks():
    raw = Path(__file__).with_name("clock.json").read_bytes()
    require(sha(raw) == TABLE_SHA256, "clock-snapshot-mismatch")
    return decode(raw, 65536)


def _territory(area):
    require(type(area) is str, "invalid-area")
    code = "GB" if area in ("GB-GBN", "GB-NIR") else area
    require(code in _clocks()["areas"], "invalid-area")
    return code


def directory(area=None):
    data = _clocks()
    names = data["areas"] if area is None else {area: data["areas"][_territory(area)]}
    return dict(tzdb=data["tzdb"], first=data["first"], last=data["last"], clock_sha256=TABLE_SHA256,
                areas={key: sorted(names[key]) for key in sorted(names)}, interval_minutes=list(STEPS),
                fixed_offset_available=True, operational_authority=False, mode="synthetic")


def _table(area, zone):
    names = _clocks()["areas"][_territory(area)]
    require(type(zone) is str, "invalid-zone")
    if zone == "UTC":
        return [[0, 0]]
    fixed = FIXED.fullmatch(zone)
    if fixed:
        value = (int(fixed[2]) * 60 + int(fixed[3])) * (-1 if fixed[1] == "-" else 1)
        require(value != 0 and -720 <= value <= 840, "invalid-offset")
        return [[0, value]]
    require(zone in names, "zone-outside-area")
    return _clocks()["tables"][names[zone]]


def _bounds(table, wall):
    """Resolve a boundary to its first occurrence, or the transition if skipped."""
    previous = None
    for index, (start, offset) in enumerate(table):
        candidate = wall - offset
        if previous is not None and start + previous <= wall < start + offset:
            return start
        if start <= candidate and (index + 1 == len(table) or candidate < table[index + 1][0]):
            return candidate
        previous = offset
    raise ValueError("invalid-day-boundary")


def _stamp(table, minute):
    instant = EPOCH + timedelta(minutes=minute)
    index = bisect_right(table, [minute, 1440]) - 1
    require(index >= 0, "outside-clock-range")
    zone = timezone(timedelta(minutes=table[index][1]))
    local = instant.replace(tzinfo=timezone.utc).astimezone(zone)
    return instant.isoformat(timespec="minutes") + "Z", local.isoformat(timespec="minutes")


def calendar(area, zone, day, interval_minutes, start_local="00:00"):
    """Enumerate elapsed periods with unique UTC keys and explicit local offsets."""
    data = _clocks()
    table = _table(area, zone)
    require(type(interval_minutes) is int and interval_minutes in STEPS, "invalid-interval")
    require(type(day) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day)
            and data["first"] <= day <= data["last"], "invalid-market-day")
    try:
        start = date.fromisoformat(day)
    except ValueError:
        raise ValueError("invalid-market-day") from None
    require(type(start_local) is str and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", start_local),
            "invalid-local-start")
    hour, minute = map(int, start_local.split(":"))
    wall = (start - EPOCH.date()).days * 1440 + hour * 60 + minute
    first, stop = _bounds(table, wall), _bounds(table, wall + 1440)
    require(stop > first and (stop - first) % interval_minutes == 0, "partial-market-period")
    periods = []
    left, local = _stamp(table, first)
    for minute in range(first, stop, interval_minutes):
        right, end = _stamp(table, minute + interval_minutes)
        periods.append(dict(number=len(periods) + 1, utc_start=left, utc_end=right,
                            local_start=local, local_end=end))
        left, local = right, end
    return dict(revision="mog.market-day/v1", mode="synthetic", operational_authority=False,
                area=area, zone=zone, day=day, start_local=start_local, interval_minutes=interval_minutes,
                minutes=stop - first, count=len(periods), periods=periods,
                tzdb=data["tzdb"], clock_sha256=TABLE_SHA256)
