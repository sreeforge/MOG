"""CDS WG3 usage segments. One electric usage format with four 15 minute readings."""
import re

from lfe.checks.cds import instant, required, section
from lfe.worker import check


def run():
    return study([420, 450, 480, 450])


def study(readings_kwh):
    fields = required("usage-segment-format")
    format_fields = required("usage-segment-electric-usage-value-format")
    units = re.findall(r'`"([kM]?Wh)"`', section("usage-segment-electric-usage-value-format"))
    start, end = "2025-01-01T00:00:00Z", "2025-01-01T01:00:00Z"
    fmt = dict(id="read", type="electric_usage", units="kWh", direction="net", quality="raw")
    usage = dict(cds_usagesegment_id="synthetic", cds_created=end, cds_modified=end, cds_synced=end,
                 related_aggregations=[], related_accounts=[], related_servicecontracts=[],
                 related_servicepoints=["site"], related_meterdevices=["meter"], related_billsections=[],
                 segment_start=start, segment_end=end, interval=900, formats=[fmt],
                 values=[[{"eu": kwh}] for kwh in map(float, readings_kwh)])

    def valid(segment):
        return (fields <= segment.keys() and format_fields <= segment["formats"][0].keys()
                and segment["formats"][0]["type"] == "electric_usage"
                and segment["formats"][0]["units"] in units
                and segment["interval"] * len(segment["values"]) ==
                (instant(segment["segment_end"]) - instant(segment["segment_start"])).total_seconds()
                and all(len(row) == 1 and type(row[0].get("eu")) in (int, float)
                        for row in segment["values"]))

    check(valid(usage) and not valid(dict(usage, values=usage["values"][:-1])), "interval-count")
    readings = [row[0]["eu"] for row in usage["values"]]
    check(readings == readings_kwh, "net-energy")
    return dict(interval_s=usage["interval"], readings_kwh=readings, energy_kwh=sum(readings),
                missing_interval_refused=True)
