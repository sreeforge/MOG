"""Prompts for a human review, with no path to operational approval."""
from .clock import directory


EU = frozenset("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE".split())


def review(area):
    directory(area)
    checks = ["local-authority-and-entity", "market-rules-and-time-basis", "data-handling-and-retention",
              "access-and-change-control", "incident-response-and-recovery"]
    if area == "US":
        checks.extend(["nerc-cip-applicability-and-categorization", "federal-state-and-market-rules"])
    if area in EU:
        checks.extend(["national-nis2-implementation", "eu-cross-border-electricity-network-code-scope"])
    if area in ("GB", "GB-GBN", "GB-NIR"):
        checks.append("uk-nis-scope")
        if area == "GB":
            checks.append("identify-uk-jurisdiction")
        if area in ("GB", "GB-GBN"):
            checks.append("great-britain-ofgem-oes")
        if area in ("GB", "GB-NIR"):
            checks.append("northern-ireland-nis-competent-authority")
    if area == "IN":
        checks.extend(["cea-power-sector-instruments-and-commencement", "cert-in-directions",
                       "cerc-state-grid-and-market-rules"])
    return dict(area=area, revision="mog.market-review/v1", status="not-assessed",
                operational_authority=False, review_required=checks)
