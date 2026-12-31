"""Common reader for the pinned WG1 and WG3 Markdown field lists."""
from datetime import datetime
import re

from lfe.worker import ASSETS, check


def section(anchor):
    text = (ASSETS / "data/spec.md").read_text(encoding="utf-8")
    title = '<a id="' + anchor + '"'
    check(text.count(title) == 1, "section-missing")
    return text.split(title)[1].split("\n#")[0]


def required(anchor):
    fields = set(re.findall(r"^\* `(\w+)` - .*? - \(REQUIRED\)", section(anchor), re.M))
    check(fields, "field-list")
    return fields


def instant(value):
    time = datetime.fromisoformat(value.replace("Z", "+00:00"))
    check(time.utcoffset() is not None, "timezone-required")
    return time
