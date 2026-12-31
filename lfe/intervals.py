"""Compare one hourly AC solution with four separately verified 15-minute loads."""
from decimal import Decimal
import math

from . import compose, evidence, routing, study
from .catalog import encode, require, sha

METERS = ("cds-customer-data", "rtdip")
SOLVERS = (*compose.AC, "sogno")


def verified(doc, records):
    rows = list(records)
    proof = evidence.compose(doc["projects"], rows, study=doc)
    return proof["comparison_sha256"], {row["project"]: row["result"] for row in rows}


def flow(results, solvers):
    # Composition has already compared every available solver at published precision.
    value = results[solvers[0]]
    return value.get("flow", value)


def point(values, limit):
    row = dict(load_kw=routing.integer(values["load_w"] / 1000),
               current_a=values["current_a"], receiving_v=values["receiving_v"],
               line_loss_w=values["line_loss_w"])
    if limit is not None:
        row["current_margin_a"] = round(limit - row["current_a"], 3)
    return row


class Hour:
    def __init__(self, doc, records):
        self.source, results = verified(doc, records)
        self.results = results
        self.meters = sorted(set(results).intersection(METERS))
        self.solvers = sorted(set(results).intersection(SOLVERS))
        require(self.meters, "interval-meter-required")
        require(self.solvers, "interval-solver-required")
        meter = results[self.meters[0]]
        require(meter["interval_s"] == 900, "quarter-hour-required")
        self.readings = list(map(routing.integer, meter["readings_kwh"]))
        self.limit = results["trolie"]["limits"][0]["amps"] if "trolie" in results else None
        self.average = point(flow(results, self.solvers), self.limit)
        require(sum(self.readings) == self.average["load_kw"], "hourly-mean-disagreement")
        self.base = study.template(self.solvers)
        for key in self.base["parameters"]:
            if key != "readings_kwh":
                self.base["parameters"][key] = doc["parameters"][key]

    def case(self, slot):
        """An equivalent constant-power case. Do not count its synthetic hour as extra energy."""
        require(type(slot) is int and 1 <= slot <= 4, "invalid-quarter")
        # E kWh measured over 0.25 h gives a mean load of 4E kW. The existing
        # solver interface takes the total of four readings for a one-hour mean.
        values = dict(self.base["parameters"], readings_kwh=[self.readings[slot - 1]] * 4)
        return study.check_study(dict(self.base, parameters=values))

    def analyze(self, quarters):
        require(len(quarters) == 4, "four-quarters-required")
        points = []
        for i, records in enumerate(quarters, 1):
            digest, results = verified(self.case(i), records)
            entry = point(flow(results, self.solvers), self.limit)
            reading = self.readings[i - 1]
            require(entry["load_kw"] == reading * 4, "quarter-load-disagreement")
            points.append(dict(entry, slot=i, energy_kwh=reading, comparison_sha256=digest))
        # Four quarter-hours in W, each lasting a quarter of an hour.
        losses = sum(Decimal(str(item["line_loss_w"])) for item in points) / 4000
        mean_case = Decimal(str(self.average["line_loss_w"])) / 1000
        summary = dict(revision="mog.lfe-intervals/v1", mode="synthetic", authenticated=False,
                       operational_authority=False, source_comparison_sha256=self.source,
                       meters=self.meters, solvers=self.solvers, interval_s=900, quarters=points,
                       fixed_reactive_kvar=self.base["parameters"]["reactive_kvar"],
                       total_energy_kwh=sum(self.readings), hourly_mean=self.average,
                       maximum_interval_current_a=max(x["current_a"] for x in points),
                       hourly_model_loss_kwh=float(mean_case), interval_model_loss_kwh=float(losses),
                       loss_difference_kwh=float(losses - mean_case))
        if self.limit is not None:
            exceed = [p["slot"] for p in points if p["current_margin_a"] < 0]
            summary.update(current_limit_a=self.limit, intervals_above_limit=exceed,
                           hidden_by_averaging=bool(exceed and self.average["current_margin_a"] >= 0))
        return summary


def distribution_case(summary):
    """Ceiling preserves x <= L for an integral threshold L. Never drop duplicate samples."""
    require("current_limit_a" in summary, "trolie-limit-required")
    samples = sorted(math.ceil(x["current_a"]) for x in summary["quarters"])
    require(len(set(samples)) == 4, "covxtreme-distinct-samples-required")
    doc = study.template(["covxtreme"])
    doc["parameters"].update(peaks_a=samples, limit_a=summary["current_limit_a"])
    return study.check_study(doc)


def read(path):
    with path.open("rb") as stream:
        return list(evidence.read_records(stream))


def review(args, stream):
    source = study.read_study(args.study)
    hour = Hour(source, evidence.read_records(stream))
    if args.slot is not None:
        require(args.format == "json" and args.cdf is None, "slot-produces-study-only")
        return hour.case(args.slot)
    data = hour.analyze([read(path) for path in args.quarters])
    if args.format == "covxtreme-study":
        require(args.cdf is None, "cdf-not-expected")
        return distribution_case(data)
    result = summary(data, read(args.cdf) if args.cdf is not None else None)
    return markdown(result) if args.format == "markdown" else result


def summary(data, cdf=None):
    data = dict(data)
    if cdf is not None:
        doc = distribution_case(data)
        digest, results = verified(doc, cdf)
        fraction = results["covxtreme"]["empirical"][1]
        require(fraction == 1 - len(data["intervals_above_limit"]) / 4, "interval-cdf-disagreement")
        data["covxtreme"] = dict(comparison_sha256=digest, at_or_below_limit=fraction,
                                 samples_rounded_up_a=doc["parameters"]["peaks_a"])
    data["intervals_sha256"] = sha(encode(data))
    return data


def markdown(data):
    rated = "current_limit_a" in data
    lines = ["# Synthetic feeder over one hour", "",
             "Meters from " + ", ".join(data["meters"]) + ". AC results from " + ", ".join(data["solvers"]) + ".",
             f"Reactive load stays at {data['fixed_reactive_kvar']:,} kvar. Each row uses mean power over its interval.",
             "", "| Interval | Load (kW) | Current (A) | Receiving voltage (V) | Line loss (W) |"
             + (" Current margin (A) |" if rated else ""),
             "| --- | ---: | ---: | ---: | ---: |" + (" ---: |" if rated else "")]
    for i, row in enumerate([data["hourly_mean"], *data["quarters"]]):
        name = f"Q{i}" if i else "Hourly model"
        lines.append(f"| {name} | {row['load_kw']:,} | {row['current_a']:,.3f} | {row['receiving_v']:,.3f} "
                     f"| {row['line_loss_w']:,.3f} |" + (f" {row['current_margin_a']:,.3f} |" if rated else ""))
    lines.extend(["", f"The four readings total {data['total_energy_kwh']:,} kWh. "
                  f"The hourly model estimates {data['hourly_model_loss_kwh']:.6f} kWh of line loss. "
                  f"The four interval estimates sum to {data['interval_model_loss_kwh']:.6f} kWh."])
    if rated:
        slots = ", ".join(f"Q{i}" for i in data["intervals_above_limit"])
        limit = data["current_limit_a"]
        lines.extend(["", f"The current exceeds the {limit} A TROLIE example limit in {slots}." if slots
                      else f"No interval exceeds the {limit} A TROLIE example limit."])
        if data["hidden_by_averaging"]:
            lines.append("The hourly model misses this exceedance.")
    if "covxtreme" in data:
        lines.append(f"covXtreme places {data['covxtreme']['at_or_below_limit']:.0%} of the four samples at or below the limit.")
    lines.extend(["", "These are steady-state estimates. They cannot resolve shorter peaks, authenticate execution "
                  "or authorize equipment operation.", "", f"Result digest `{data['intervals_sha256']}`"])
    return "\n".join(lines)
