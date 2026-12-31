"""Rebuild the bounded public-domain clock table from a local IANA tzdb installation."""
import argparse
from datetime import date, datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo


VERSION = "2026f"
FIRST = date(2024, 1, 1)
LAST = date(2035, 12, 31)
EPOCH = date(1970, 1, 1)


def rows(path):
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            yield line.split("\t")


def transitions(path):
    with path.open("rb") as stream:
        zone = ZoneInfo.from_file(stream)

    def offset(minute):
        seconds = datetime.fromtimestamp(minute * 60, zone).utcoffset().total_seconds()
        if seconds % 60:
            raise ValueError("sub-minute-offset")
        return int(seconds // 60)

    # Pad both ends for local boundaries including non-midnight trading days.
    begin = (FIRST - EPOCH).days * 1440 - 2880
    stop = (LAST - EPOCH).days * 1440 + 4320
    current = offset(begin)
    changes = [[begin, current]]
    # In this release and date range successive changes are over a day apart.
    # Check the compiled result independently against zdump when updating tzdb.
    for end in range(begin + 1440, stop + 1, 1440):
        after = offset(end)
        if after == current:
            continue
        left, right = end - 1440, end
        while right - left > 1:
            middle = (left + right) // 2
            if offset(middle) == current:
                left = middle
            else:
                right = middle
        changes.append([right, after])
        current = after
    return changes


def generate(root):
    with (root / "tzdata.zi").open(encoding="utf-8") as source:
        version = source.readline().strip()
    if version not in ("# version " + VERSION, "# version " + VERSION + "-rearguard"):
        raise ValueError("tzdb-version")
    # zone.tab keeps a separate country-specific name even for shared clocks.
    by_area = {key: {} for key, *_ in rows(root / "iso3166.tab")}
    tables = []
    for area, _, name, *_ in sorted(rows(root / "zone.tab")):
        if name in by_area[area]:
            raise ValueError("duplicate-clock")
        table = transitions(root / name)
        if table not in tables:
            tables.append(table)
        by_area[area][name] = tables.index(table)
    return dict(tzdb=VERSION, first=FIRST.isoformat(), last=LAST.isoformat(), areas=by_area, tables=tables)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(json.dumps(generate(parser.parse_args().root), sort_keys=True, separators=(",", ":")))
