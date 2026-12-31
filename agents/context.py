"""One frozen, synthetic problem per run. The caller provides evidence outside MCP."""
from copy import deepcopy
from dataclasses import asdict, dataclass

from lfe import intervals, study
from lfe.catalog import encode, require, sha

SITES = ("east", "west")
PROFILES = ("shared", "east-only", "withdrawn", "manual", "unreconciled", "revoked")
QUARTERS = (1, 2, 3, 4)
ORIGINAL = 3
BLOCK_KWH = 20
UNCERTAINTY_KWH = 10
MAX_AGE_S = 300
POLICY = {
    "revision": "mog.shift-policy/v1",
    "owner": "synthetic-study-desk",
    "sites": list(SITES),
    "interval_s": 900,
    "original_slot": ORIGINAL,
    "block_kwh_per_site": BLOCK_KWH,
    "independent_error_kwh": [-UNCERTAINTY_KWH, UNCERTAINTY_KWH],
    "max_age_s": MAX_AGE_S,
    "voltage_permille": [950, 1050],
    "line_rating_a": 200,
    "source_milliohm": [120, 160],
    "objective": ["lowest-peak-current-ma", "fewest-moves", "east-slot", "west-slot"],
}


@dataclass(frozen=True)
class Frame:
    """Inputs are either study defaults or the projection of a fully checked comparison."""

    source: str
    study_sha256: str
    comparison_sha256: str | None
    projects: tuple[str, ...]
    readings_kwh: tuple[int, ...]
    nominal_kv: int
    line_milliohm: int
    reactance_milliohm: int
    reactive_kvar: int
    limit_a: int
    active_limit_kw: int
    reactive_limit_kvar: int
    profile: str
    age_s: int

    @property
    def participants(self):
        if self.profile == "shared":
            return SITES
        return ("east",) if self.profile == "east-only" else ()

    @property
    def holds(self):
        reasons = []
        if self.age_s > MAX_AGE_S:
            reasons.append("stale-snapshot")
        if not self.participants:
            reasons.append(self.profile)
        # Both blocks are included in the original quarter, even if a site opts out.
        if (min(self.readings_kwh) <= UNCERTAINTY_KWH or
                self.readings_kwh[ORIGINAL - 1] <= len(SITES) * BLOCK_KWH + UNCERTAINTY_KWH):
            reasons.append("insufficient-baseline")
        return reasons

    def context(self):
        # No raw receipts, commands, agent-provided policy or free text.
        inputs = asdict(self)
        inputs.update(projects=list(self.projects), readings_kwh=list(self.readings_kwh))
        data = dict(revision="mog.shift-context/v1", mode="synthetic", operational_authority=False,
                    authenticated=False, purpose="quarter-hour-comparison", clock="simulation",
                    inputs=inputs, policy={**deepcopy(POLICY), "participants": list(self.participants)},
                    holds=self.holds)
        return dict(data, context_sha256=sha(encode(data)))


def freeze(doc, records, *, profile="shared", age_s=0):
    """Reconcile upstream evidence first. Never treat a caller's summary as a comparison."""
    study.check_study(doc)
    hour = intervals.Hour(doc, records)
    require(hour.limit is not None, "trolie-limit-required")
    return _project(doc, hour.source, profile, age_s)


def from_event(key, payload, **settings):
    from lfe import events

    value = events.unpack(key, payload)
    require("study" in value, "configured-study-required")
    return freeze(value["study"], value["receipts"], **settings)


def fixture(*, alternate=False, profile="shared", age_s=0):
    """Local numeric examples. No simulated worker receipts or claims of execution."""
    doc = study.template(["cds-customer-data", "power-grid-model", "trolie"], alternate=alternate)
    return _project(doc, None, profile, age_s)


def _project(doc, comparison, profile, age_s):
    require(profile in PROFILES and type(age_s) is int and 0 <= age_s <= 86400, "invalid-scenario")
    p = doc["parameters"]
    return Frame("study-match" if comparison else "example-inputs", sha(encode(doc)), comparison,
                 tuple(doc["projects"]), tuple(p["readings_kwh"]), p["nominal_kv"],
                 p["line_milliohm"], p["reactance_milliohm"], p["reactive_kvar"],
                 p["limit_a"], p["active_limit_kw"], p["reactive_limit_kvar"], profile, age_s)
