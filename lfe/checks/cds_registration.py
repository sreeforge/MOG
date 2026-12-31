"""CDS WG1 server metadata. No discovery, registration requests or identities."""
from datetime import datetime, timedelta, timezone

from lfe.checks.cds import instant, required, section
from lfe.worker import check


def run():
    result = study(1)
    check(result.pop("elapsed_days") == 1, "metadata-age")
    return result


def study(metadata_age_days):
    fields = required("metadata-object-format")
    check("coverage" in section("server-capabilities"), "capability")
    home = "https://synthetic.invalid/"
    stamp = datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=metadata_age_days)
    entry = dict(cds_metadata_version="v1", cds_metadata_url=home + "metadata",
                 created="2025-01-01T00:00:00Z", updated=stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 name="Example", description="Synthetic study", website=home,
                 documentation=home + "manual", support=home + "help",
                 capabilities=["coverage"], coverage=home + "coverage")

    def valid(row):
        return (fields <= row.keys() and row["cds_metadata_version"] == "v1"
                and instant(row["created"]) <= instant(row["updated"])
                and ("coverage" not in row["capabilities"] or bool(row.get("coverage"))))

    check(valid(entry), "metadata")
    for key in fields | {"coverage"}:
        check(not valid({k: v for k, v in entry.items() if k != key}), "incomplete-metadata")
    elapsed = instant(entry["updated"]) - instant(entry["created"])
    return dict(elapsed_days=elapsed.days, version=entry["cds_metadata_version"], required=sorted(fields),
                capabilities=entry["capabilities"], missing_coverage_refused=True)
