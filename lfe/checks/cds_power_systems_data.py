"""WG2 PSR demand, using the unit list and required fields of the demand response."""
import re

from lfe.checks.cds import instant
from lfe.worker import ASSETS, check


def run():
    return study(1800)


def study(energy_kwh):
    text = (ASSETS / "data/spec.md").read_text(encoding="utf-8")
    response = text.split("#### 5.2.3 PSR Demand\x20")[1].split("#### 5.2.4")[0]
    response = response.split("##### Response Object")[1]
    required = set(re.findall(r"`(\w+)` - .*?\(REQUIRED\)", response))
    factors = {"MWh": 1000, "kWh": 1, "Wh": .001}
    units = set(re.findall(r"\b[kM]?Wh\b", response))
    check(units == factors.keys(), "demand-units")
    record = dict(id="site", unit="MWh", demand=[dict(startDatetime="2025-01-01T00:00:00Z",
                  endDatetime="2025-01-01T01:00:00Z", value=energy_kwh / 1000)])
    row, = record["demand"]
    check(required == (record.keys() | row.keys()) - {"demand"}, "response-fields")
    duration = instant(row["endDatetime"]) - instant(row["startDatetime"])
    check(duration.total_seconds() == 3600, "duration")
    try:
        instant(row["startDatetime"][:-1])
    except ValueError:
        pass
    else:
        raise ValueError("missing-zone-accepted")
    kwh = round(row["value"] * factors[record["unit"]], 6)
    check(kwh == energy_kwh, "energy-conversion")
    return dict(energy_kwh=kwh, duration_s=int(duration.total_seconds()),
                mean_w=kwh * 3600000 / duration.total_seconds(), missing_zone_refused=True)
