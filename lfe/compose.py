"""Join only explicitly compatible results. A shared field name alone is insufficient."""
import math

from .catalog import require

AC = ("arras", "power-grid-model", "powsybl")


def subset(obj, *keys):
    return {k: obj[k] for k in keys}


def projections(project, result):
    """Named interfaces of the built-in fixtures. Numbers have the units in their keys."""
    if project in (*AC, "sogno"):
        if "idle" in result:
            yield "nominal-voltage", result["idle"]["sending_v"]
            yield "idle-feeder", result["idle"]
            result = result["loaded"]
        measured = result["flow"] if project == "sogno" else result
        yield "balanced-feeder", measured
        yield "feeder-current", measured["current_a"]
        yield "real-power-loss", measured["line_loss_w"]
    if project in (*AC, "opengridfm", "sogno", "cupid"):
        yield "feeder-load", subset(result, "load_w", "load_var")
        yield "hourly-mean-watts", result["load_w"]
    if project in ("p-swamp", "sogno", "compas"):
        yield "nominal-voltage", result["nominal_v"]
    if project == "opengridfm":
        yield "real-power-loss", result["line_loss_w"]
    if project == "urpx":
        yield "flat-energy-rate", result["rate_eur_per_mwh"]
    if project == "trolie":
        limits = {k: v for limit in result["limits"] for k, v in limit.items()}
        yield "thermal-limit", limits["amps"]
        yield "active-limit-kw", limits["mw"] * 1000
        yield "reactive-limit-kvar", limits["mvar"] * 1000
    if project == "cds-power-systems-data":
        require(result["duration_s"] == 3600, "not-one-hour")
        yield "hourly-mean-watts", result["mean_w"]
    if project in ("cds-power-systems-data", "cds-customer-data", "rtdip", "sef"):
        yield "hourly-energy", result["energy_kwh"]
    if project in ("cds-customer-data", "opensynth", "smart-hems-benchmark", "rtdip"):
        yield "quarter-hour-meter", result["readings_kwh"]
    if project in ("openstef", "smart-hems-benchmark"):
        yield "quarter-hour-forecast", result["forecast_kwh"]
    if project in ("openstef", "rtdip"):
        yield "interval-origin", result["interval_start_epoch"]
    if project in ("everest", "citrineos"):
        yield "ocpp-meter-values", subset(result, "message", "request", "ocpp")
        event, = result["request"]["meterValue"]
        sample, = event["sampledValue"]
        require(sample["unitOfMeasure"] == {"unit": "W"}, "meter-unit")
        yield "meter-active-power", sample["value"]
    if project == "geisa":
        yield "meter-active-power", result["power_w"]
    if project in ("rtc-tools", "flexmeasures"):
        if project == "flexmeasures" and "optimization" in result:
            result = result["optimization"]
        if "schedules" in result:
            schedules = [subset(row, "power_kw", "energy_kwh", "reserve_kwh", "net_cost_eur")
                         for row in result["schedules"]]
            yield "storage-optima", dict(prices_eur_per_mwh=result["prices_eur_per_mwh"],
                                         schedules=schedules)
            result = schedules[0]
        else:
            yield "storage-optima", result
        yield "storage-replay", subset(result, "power_kw", "energy_kwh")
    if project == "citylearn":
        yield "storage-replay", subset(result, "power_kw", "energy_kwh")


def compare(results):
    """Cross-check compatible components and compute derived values only when inputs exist."""
    signals = {}
    for key, data in sorted(results.items()):
        for name, value in projections(key, data):
            source = signals.setdefault(name, {})
            require(not source or value == next(iter(source.values())), "disagreement-" + name)
            source[key] = value

    def value(label):
        return next(iter(signals[label].values()))

    derived = {}
    if {"feeder-current", "thermal-limit"} <= signals.keys():
        derived["current_margin_a"] = round(value("thermal-limit") - value("feeder-current"), 3)
    if {"active-limit-kw", "reactive-limit-kvar", "feeder-load"} <= signals.keys():
        load = value("feeder-load")
        derived["active_margin_kw"] = round(value("active-limit-kw") - load["load_w"] / 1000, 3)
        derived["reactive_margin_kvar"] = round(value("reactive-limit-kvar") - load["load_var"] / 1000, 3)
    if {"quarter-hour-meter", "quarter-hour-forecast"} <= signals.keys():
        actual, forecast = value("quarter-hour-meter"), value("quarter-hour-forecast")
        errors = [x - y for x, y in zip(actual, forecast, strict=True)]
        rmse = round(math.sqrt(sum(v*v for v in errors) / len(errors)), 8)
        if "smart-hems-benchmark" in results:
            require(rmse == results["smart-hems-benchmark"]["rmse_kwh"], "forecast-error")
        derived["forecast_rmse_kwh"] = rmse
    if {"quarter-hour-meter", "hourly-energy"} <= signals.keys():
        require(sum(value("quarter-hour-meter")) == value("hourly-energy"), "energy-total")
        derived["hourly_total_kwh"] = value("hourly-energy")
    if {"hourly-energy", "flat-energy-rate"} <= signals.keys():
        # The study uses integral kWh for exactly one hour. Retain the millieuro
        # charge resolution and exclude taxes, demand charges and fixed fees.
        derived["hourly_energy_charge_eur"] = value("hourly-energy") * value("flat-energy-rate") / 1000
    links = {key: sorted(group) for key, group in sorted(signals.items()) if len(group) > 1}
    return dict(comparisons=links, derived=derived)
