"""Project one verified charging session onto a balanced feeder and check the new run."""
from . import combine, evidence, intervals, routing, study
from .catalog import encode, require, sha
from .parameters import FIELDS

# Re-run just the consumers of the modified readings, feeder inputs, limits and price.
CONSUMERS = {*intervals.METERS, *intervals.SOLVERS, "cds-power-systems-data", "cupid", "opengridfm",
             "sef", "trolie", "urpx"}


class Charging:
    def __init__(self, doc, records, sessions):
        require(type(sessions) is int and 0 < sessions <= 60000 and sessions % 3 == 0,
                "balanced-session-count")
        self.before = intervals.Hour(doc, records)
        results = self.before.results
        require("citrineos" in results, "charging-register-required")
        sample = results["citrineos"]
        # The upstream utility measured a one-hour difference between the OCPP
        # start and end registers. Check against the independent active power field.
        self.watts = routing.integer(sample["constant_hour_kwh"] * 1000)
        event, = sample["request"]["meterValue"]
        reading, = event["sampledValue"]
        require(reading["value"] == self.watts and reading["unitOfMeasure"] == {"unit": "W"},
                "charging-register-disagreement")
        self.sessions = sessions
        per_quarter, fraction = divmod(sessions * self.watts, 4000)
        require(fraction == 0, "fractional-quarter-kwh")
        self.extra = 4 * per_quarter
        values = [kwh + per_quarter for kwh in self.before.readings]
        require(max(values) <= FIELDS["readings_kwh"].high, "charging-outside-meter-range")
        adjusted = combine.subset(doc, sorted(CONSUMERS.intersection(results)))
        adjusted["parameters"]["readings_kwh"] = values
        self.case = study.check_study(adjusted)

    def compare(self, records):
        first = self.before
        second = intervals.Hour(self.case, records)
        base, loaded = first.average, second.average
        require(first.limit == second.limit and loaded["load_kw"] - base["load_kw"] == self.extra,
                "charging-disagreement")
        result = dict(revision="mog.lfe-charging/v1", mode="synthetic", operational_authority=False,
                      authenticated=False, duration_minutes=60, sessions_per_phase=self.sessions // 3,
                      sessions=self.sessions, session_power_w=self.watts, added_energy_kwh=self.extra,
                      charging_sources=sorted({"geisa", "everest", "citrineos"}.intersection(first.results)),
                      meters=first.meters, solvers=first.solvers,
                      fixed_reactive_kvar=self.case["parameters"]["reactive_kvar"],
                      base_comparison_sha256=first.source, loaded_comparison_sha256=second.source,
                      loaded_study_sha256=sha(encode(self.case)), base=base, loaded=loaded,
                      base_readings_kwh=first.readings, loaded_readings_kwh=second.readings,
                      current_change_a=round(loaded["current_a"] - base["current_a"], 3),
                      line_loss_change_w=round(loaded["line_loss_w"] - base["line_loss_w"], 3))
        if first.limit is not None:
            result.update(current_limit_a=first.limit, base_above_limit=base["current_margin_a"] < 0,
                          loaded_above_limit=loaded["current_margin_a"] < 0)
        if "urpx" in first.results:
            rate = first.results["urpx"]["rate_eur_per_mwh"]
            require(second.results["urpx"]["rate_eur_per_mwh"] == rate, "different-price")
            result.update(energy_rate_eur_per_mwh=rate, added_energy_charge_eur=self.extra * rate / 1000)
        return dict(result, charging_sha256=sha(encode(result)))


def markdown(data):
    lines = ["# Synthetic one-hour charging comparison", "",
             f"{data['sessions']} sessions at {data['session_power_w']:,} W each add "
             f"{data['added_energy_kwh']:,} kWh to the original metered hour. "
             f"The example assigns {data['sessions_per_phase']} sessions to each phase.",
             "", "Charging data from " + ", ".join(data["charging_sources"]) + ". "
             "Meter readings from " + ", ".join(data["meters"]) + ". "
             "AC results from " + ", ".join(data["solvers"]) + ".", "",
             "| Case | Load (kW) | Current (A) | Receiving voltage (V) | Line loss (W) |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for label, key in (("Original", "base"), ("With charging", "loaded")):
        row = data[key]
        lines.append(f"| {label} | {row['load_kw']:,} | {row['current_a']:,.3f} | "
                     f"{row['receiving_v']:,.3f} | {row['line_loss_w']:,.3f} |")
    if "current_limit_a" in data:
        lines.extend(["", f"Against the TROLIE example limit of {data['current_limit_a']} A, "
                      f"the current margin changes from {data['base']['current_margin_a']:,.3f} A "
                      f"to {data['loaded']['current_margin_a']:,.3f} A. Negative means above the limit."])
    if "energy_rate_eur_per_mwh" in data:
        lines.extend(["", f"At the URPX example rate of {data['energy_rate_eur_per_mwh']} EUR/MWh, "
                      f"the additional metered energy costs {data['added_energy_charge_eur']:,.3f} EUR. "
                      "This excludes taxes, other charges and line losses."])
    lines.extend(["", f"The hourly model holds reactive load at {data['fixed_reactive_kvar']:,} kvar. "
                  "It assumes constant charging at unity power factor and lossless voltage conversion. "
                  "It cannot resolve interval peaks or authorize equipment use.", "",
                  f"- Original comparison SHA-256 `{data['base_comparison_sha256']}`",
                  f"- With charging SHA-256 `{data['loaded_comparison_sha256']}`",
                  f"- Result SHA-256 `{data['charging_sha256']}`"])
    return "\n".join(lines)


def review(args, stream):
    doc = study.read_study(args.study)
    trial = Charging(doc, evidence.read_records(stream), args.sessions)
    if args.plan:
        require(args.format == "json", "plan-produces-study-only")
        return trial.case
    result = trial.compare(intervals.read(args.after))
    return markdown(result) if args.format == "markdown" else result
