"""Apply a verified storage schedule to identical synthetic feeders and rerun AC power flow."""
from decimal import Decimal

from . import evidence, harbor, intervals, study
from .catalog import encode, require, sha
from .parameters import FIELDS


class StorageFlow:
    def __init__(self, doc, records, feeders):
        require(type(feeders) is int and feeders > 0, "positive-feeder-count")
        before = intervals.Hour(study.check_study(doc), records)
        self.before = before
        self.feeders = feeders
        self.optimizers = [key for key in harbor.OPTIMIZERS if key in before.results]
        require(self.optimizers, "storage-optimizer-required")
        self.schedule = before.results[self.optimizers[0]]
        for name in self.optimizers:
            require(encode(before.results[name]) == encode(self.schedule), "schedule-disagreement")
        self.prices = doc["parameters"]["prices_eur_per_mwh"]
        power, energy = self.schedule["power_kw"], self.schedule["energy_kwh"]
        require(len(power) == len(self.prices) == 6 and len(energy) == 7 and energy[0] == energy[-1] == 6000,
                "storage-extent")
        self.cases = []
        field = FIELDS["readings_kwh"]
        for i, kw in enumerate(power):
            require(energy[i+1] - energy[i] == kw, "storage-balance")
            # One hour at constant power, divided equally across feeders and quarters.
            # No rounding, clipping or change to the reactive load.
            delta, remainder = divmod(kw, 4 * feeders)
            require(remainder == 0, "fractional-quarter-kwh")
            readings = [value + delta for value in before.readings]
            require(all(field.low <= value <= field.high for value in readings), "storage-outside-meter-range")
            parameters = dict(before.base["parameters"], readings_kwh=readings)
            self.cases.append(study.check_study(dict(before.base, parameters=parameters)))

    def case(self, hour):
        require(type(hour) is int and 1 <= hour <= 6, "invalid-storage-hour")
        return self.cases[hour - 1]

    def analyze(self, files):
        require(len(files) == 6, "six-hours-required")
        base = self.before.average
        power = self.schedule["power_kw"]
        hours = []
        total = delta_eur = 0
        losses = Decimal(0)
        loss_price = Decimal(0)
        for i, (case, records) in enumerate(zip(self.cases, files, strict=True)):
            source, values = intervals.verified(case, records)
            row = intervals.point(intervals.flow(values, self.before.solvers), self.before.limit)
            change = (row["load_kw"] - base["load_kw"]) * self.feeders
            require(change == power[i], "storage-flow-disagreement")
            total += change
            delta_eur += change * self.prices[i]
            # Loss power is in W, summed for six one-hour periods across the identical feeders.
            extra_wh = self.feeders * (Decimal(str(row["line_loss_w"])) - Decimal(str(base["line_loss_w"])))
            losses += extra_wh
            loss_price += extra_wh * self.prices[i]
            hours.append(dict(row, hour=i+1, fleet_net_charge_kw=change,
                              price_eur_per_mwh=self.prices[i], study_sha256=sha(encode(case)),
                              comparison_sha256=source))
        require(total == 0 and delta_eur == 1000 * self.schedule["net_cost_eur"], "storage-cost-disagreement")
        cost = self.schedule["net_cost_eur"]
        result = dict(revision="mog.lfe-storage-flow/v1", mode="synthetic", authenticated=False,
                      operational_authority=False, baseline_comparison_sha256=self.before.source,
                      meters=self.before.meters, optimizers=self.optimizers, solvers=self.before.solvers,
                      citylearn_replay="citylearn" in self.before.results, identical_feeders=self.feeders,
                      fixed_reactive_kvar=self.before.base["parameters"]["reactive_kvar"],
                      per_feeder_baseline=base, per_feeder_hours=hours,
                      fleet_energy_kwh=self.schedule["energy_kwh"], fleet_net_charge_kwh=total,
                      fleet_storage_cost_eur=cost, fleet_loss_change_kwh=float(losses / 1000),
                      fleet_loss_cost_change_eur=float(loss_price / 1000000),
                      fleet_total_cost_change_eur=float(cost + loss_price / 1000000))
        if self.before.limit is not None:
            result.update(current_limit_a=self.before.limit, baseline_above_limit=base["current_margin_a"] < 0,
                          hours_above_limit=[h["hour"] for h in hours if h["current_margin_a"] < 0])
        return dict(result, storage_flow_sha256=sha(encode(result)))


def markdown(result):
    base = result["per_feeder_baseline"]
    lines = ["# Six-hour storage and feeder comparison", "",
             f"The model repeats a {base['load_kw']:,} kW baseline on each of "
             f"{result['identical_feeders']:,} identical feeders. Each starts at {base['current_a']:.3f} A "
             f"and {base['line_loss_w']:,.3f} W of line loss. The store charges at positive power.", "",
             "Optimizers used " + ", ".join(result["optimizers"]) + ". "
             "Power flow results from " + ", ".join(result["solvers"]) + ".", "",
             "| Hour | EUR/MWh | Fleet charge (kW) | Load (kW) | Current (A) | Receiving voltage (V) | Line loss (W) |",
             "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in result["per_feeder_hours"]:
        lines.append(f"| {row['hour']} | {row['price_eur_per_mwh']} | {row['fleet_net_charge_kw']:,} "
                     f"| {row['load_kw']:,} | {row['current_a']:.3f} | {row['receiving_v']:,.3f} "
                     f"| {row['line_loss_w']:,.3f} |")
    lines.extend(["", "Load, current, voltage and line loss are per feeder."])
    if "current_limit_a" in result:
        exceed = ", ".join(map(str, result["hours_above_limit"]))
        label = "above" if result["baseline_above_limit"] else "at or below"
        lines.append(f"The baseline is {label} the TROLIE example limit of {result['current_limit_a']} A. " +
                     (f"With storage, current exceeds it in hours {exceed}." if exceed
                      else "With storage, no hourly mean exceeds it."))
    lines.extend(["", f"Across the fleet, storage changes modeled energy cost by "
                  f"{result['fleet_storage_cost_eur']:+,} EUR before line losses. The change in line losses is "
                  f"{result['fleet_loss_change_kwh']:+,.6f} kWh. Including losses at the same hourly prices, "
                  f"the total modeled cost changes by {result['fleet_total_cost_change_eur']:+,.6f} EUR.",
                  "", "The model assumes lossless storage, fixed reactive load and balanced steady-state flows. "
                  "Hourly means can miss shorter peaks. This comparison cannot authorize operation.", "",
                  f"- Baseline SHA-256 `{result['baseline_comparison_sha256']}`",
                  f"- Result SHA-256 `{result['storage_flow_sha256']}`"])
    return "\n".join(lines)


def review(args, stream):
    experiment = StorageFlow(study.read_study(args.study), evidence.read_records(stream), args.feeders)
    if args.hour is not None:
        require(args.format == "json", "plan-produces-study-only")
        return experiment.case(args.hour)
    result = experiment.analyze([intervals.read(path) for path in args.hours])
    return markdown(result) if args.format == "markdown" else result
