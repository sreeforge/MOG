"""Independent, standard-library acceptance criteria for configurable synthetic tasks."""
from decimal import Decimal
import math
from statistics import correlation, mean, median, variance

from electrical.radial import reference_for
from .catalog import encode, require
from .checks.feeder import FIELDS, feeder
from .compose import AC
from .evidence import expected
from .study import storage


def flow(key, params):
    ref = reference_for(feeder(**params))
    if key == "opengridfm":
        fields = ["load_w", "load_var", "injection_w", "injection_var", "line_loss_w", "line_loss_var"]
    else:
        fields = FIELDS
    return {field: round(ref[field], 3) for field in fields}


def readings(key, p):
    actual = list(map(float, p["readings_kwh"]))
    result = expected(key)
    result["readings_kwh"] = actual
    if key in ("cds-customer-data", "rtdip"):
        result["energy_kwh"] = sum(actual)
    elif key == "opensynth":
        data = actual * 12
        result["correlations"] = {label: round(correlation(data[lag:], data[:-lag]), 8) + 0.
                                  for label, lag in (("quarter", 1), ("half", 2), ("hour", 4))}
    else:
        forecast = [n / 1000 for n in p["forecast_wh"]]
        errors = [a - b for a, b in zip(actual, forecast, strict=True)]
        squared = sum(x**2 for x in errors)
        result.update(forecast_kwh=forecast, mae_kwh=round(mean(map(abs, errors)), 8),
                      rmse_kwh=round(math.sqrt(squared / 4), 8),
                      r2=round(1 - squared / sum((v - mean(actual))**2 for v in actual), 8) + 0.)
    return result


def meter(key, p):
    if key in ("cds-customer-data", "rtdip", "opensynth", "smart-hems-benchmark"):
        return readings(key, p)
    result = expected(key)
    if key == "cds-power-systems-data":
        result.update(energy_kwh=float(p["energy_kwh"]), mean_w=1000. * p["energy_kwh"])
    elif key == "sef":
        result["energy_kwh"] = p["energy_kwh"]
    elif key == "openstef":
        result["forecast_kwh"] = [median(p["history_kwh"])] * 4
    elif key == "opendsm":
        observed, baseline = p["hourly_kwh"], p["hourly_baseline_kwh"]
        rmse = math.sqrt(mean((x - y)**2 for x, y in zip(observed, baseline, strict=True)))
        result.update(rmse_kwh=round(rmse, 8), cvrmse=round(rmse / mean(observed), 8))
    elif key == "geisa":
        result.update(power_w=float(240 * p["charge_ma"] // 1000), current_a=p["charge_ma"] / 1000)
    elif key in ("everest", "citrineos"):
        result["request"]["meterValue"][0]["sampledValue"][0]["value"] = float(p["meter_w"])
        if key == "citrineos":
            result.update(constant_hour_kwh=p["meter_w"] / 1000)
    else:
        raise ValueError("unsupported-meter")
    return result


def power(key, p):
    if key in (*AC, "opengridfm"):
        return flow(key, p)
    if key in ("rtc-tools", "flexmeasures"):
        return storage(**p)
    if key == "citylearn":
        energy = [6000]
        for step in p["power_kw"]:
            energy.append(energy[-1] + step)
        return dict(energy_kwh=energy, power_kw=p["power_kw"])
    result = expected(key)
    if key == "sogno":
        result.update(flow=flow(key, p), line_r_ohm=p["line_milliohm"] / 1000,
                      line_x_ohm=p["reactance_milliohm"] / 1000,
                      nominal_v=1000. * p["nominal_kv"], load_w=1000. * p["energy_kwh"],
                      load_var=1000. * p["reactive_kvar"])
    elif key == "cupid":
        result.update(load_w=1000 * p["energy_kwh"], load_var=1000 * p["reactive_kvar"])
    elif key == "trolie":
        result["limits"][:3] = [{"amps": p["limit_a"]}, {"mw": p["active_limit_kw"] / 1000},
                                {"mvar": p["reactive_limit_kvar"] / 1000}]
    elif key == "energnn":
        r = p["line_milliohm"]
        result["branch_r_ohm"] = [[.12, r / 1000], [.12, (r + 200) / 1000]]
    else:
        raise ValueError("unsupported-power-model")
    return result


def emulator(n):
    levels = [Decimal(50), Decimal(50)]
    total_pv = 0.
    for i in range(n):
        pv = 100 + 150 * i
        total_pv += pv / 2
        for j, load in enumerate((200 + 50*i, 500 - 50*i)):
            balance = pv - 151 - Decimal("1.14") * load
            levels[j] = round(levels[j] + balance / 192, 2)
    return dict(ticks=n, step_seconds=900, pv_wh=total_pv, demand_wh=175. * n,
                final_rsoc_percent=list(map(float, levels)))


def model(key, p):
    result = expected(key)
    if key == "ainetus":
        a, b = p["reference_scores"], p["shifted_scores"]
        gap = mean(a) - mean(b)
        result.update(reference=round(float(mean(a)), 8), shifted=round(float(mean(b)), 8),
                      drop=round(float(gap), 8), relative=round(abs(gap) / mean(a), 8),
                      standard_error=round(math.sqrt((variance(a) + variance(b)) / 3), 8))
    elif key == "assetlife":
        shape, scale = p["weibull_shape"], p["weibull_scale_years"]
        sf = [math.exp(-((age / scale)**shape)) for age in result["age_years"]]
        result.update(survival=[round(v, 8) for v in sf], median_years=round(scale * math.log(2)**(1/shape), 6),
                      conditional_failure_10_to_20=round(1 - sf[2] / sf[1], 8))
    elif key == "battery-data-alliance":
        a, b, c = [v * i for v, i in zip(p["cell_mv"], p["cell_ma"], strict=True)]
        dt = p["sample_seconds"]
        result.update(duration_s=2 * dt, integral_mwh=round((a + 2*b + c) * dt / 7200000, 8) + 0.)
    elif key == "grid-vantage":
        n, end = p["separation_after"], p["path_vertices"]
        labels = list("ABCDEFGHIJKLMNOPQRST"[:end])
        result.update(connected=[labels], separated=[labels[:n], labels[n:]], original_lines=end - 1,
                      remaining_lines=end - 2)
    elif key == "hyphae":
        return emulator(p["emulator_intervals"])
    elif key == "varen":
        result.update(span_m=p["span_m"], sag_m=float(p["sag_m"]))
    elif key == "covxtreme":
        thresholds = [p["limit_a"] + delta for delta in (-1, 0, 1)]
        counts = [sum(peak <= t for peak in p["peaks_a"]) for t in thresholds]
        return dict(threshold_a=thresholds, empirical=[[0, .25, .5, .75, 1][i] for i in counts],
                    weighted=[[0, .1, .3, .8, 1][i] for i in counts])
    elif key == "seapath":
        offsets = p["latency_us"]
        result.update(latency_us=offsets, matched_latency_us=offsets[:1] + offsets[2:])
    else:
        raise ValueError("unsupported-metric")
    return result


def protocol(key, p):
    result = expected(key)
    if key == "cds-registration":
        result.update(elapsed_days=p["metadata_age_days"])
    elif key == "compas":
        result.update(nominal_v=p["nominal_kv"] * 1000)
    elif key == "p-swamp":
        result.update(nominal_v=p["nominal_kv"] * 1000., sample_hz=float(p["frequency_hz"]))
    elif key == "dynawo":
        v, f = p["nominal_kv"] * 1000., float(p["frequency_hz"])
        result.update(voltage_v=[v, v - p["dip_mv"]/1000, v], frequency_hz=[f, f - .1, f])
    elif key == "node-collective":
        count = p["incentive_count"]
        result.update(programs=count, incentives=count, amounts=count, geographies=count)
    elif key == "urpx":
        result.update(checked_start_day=p["billing_start_day"])
    elif key == "openleadr":
        result.update(reply_limit=p["reply_limit"])
    elif key == "operatorfabric":
        t = p["reminder_interval_s"]
        result.update(next_offset_s=[t, t, 2*t, 3*t, None], expiry_offset_s=3*t,
                      reminder_offset_s=[t-30, 2*t-30, t-30])
    elif key == "shapeshifter":
        result.update(first_isp=p["first_isp"], isp_count=p["isp_count"], window_minutes=15 * p["isp_count"])
    else:
        raise ValueError("unsupported-protocol")
    return result


def answer(request):
    key = request["project"]
    inputs = request["parameters"]
    if key in ("cds-customer-data", "rtdip", "opensynth", "smart-hems-benchmark",
               "cds-power-systems-data", "sef", "openstef", "opendsm", "geisa", "everest", "citrineos"):
        return meter(key, inputs)
    if key in (*AC, "opengridfm", "rtc-tools", "flexmeasures", "citylearn",
               "sogno", "cupid", "trolie", "energnn"):
        return power(key, inputs)
    if key in ("ainetus", "assetlife", "battery-data-alliance", "grid-vantage",
               "hyphae", "varen", "covxtreme", "seapath"):
        return model(key, inputs)
    if key in ("fidopower", "grid2op", "ores"):
        return test_vector(key, inputs)
    return protocol(key, inputs)


def verify_result(request, actual):
    """Compare complete, explicitly rounded outputs, including JSON scalar types."""
    target = answer(request)
    require(encode(target) == encode(actual), "unexpected-observation")


def test_vector(key, p):
    """Small, finite regression tables for the upstream educational cases and C filter."""
    if key == "fidopower":
        pct = p["four_bus_load_pct"]
        loss = {80: 3.97630, 90: 4.27894, 100: 4.80908, 110: 5.57340}[pct]
        return dict(branches=4, buses=4, demand_mw=5. * pct, generation_mw=round(5*pct + loss, 5),
                    losses_mw=loss)
    if key == "ores":
        hz = p["frequency_hz"]
        notch, third = {50: (.000006, 1.003485), 60: (.000004, 1.002420)}[hz]
        return dict(sample_hz=1000, notch_hz=hz, third_harmonic_hz=3 * hz,
                    notch_gain=notch, harmonic_gain=third)
    if key == "grid2op":
        n = p["simulation_steps"]
        demand = (258.3, 258.6, 258.8, 258.1, 257.1, 260.2, 253.4, 253.2)
        return dict(branches=20, substations=14, storage_units=2, step=n, total_demand_mw=demand[n-1])
    raise ValueError("no-vector")
