"""Compare synthetic flexibility windows without inferring commitments or common identities."""
from . import compose, intervals, routing, study
from .catalog import encode, require, sha


def compare(doc, records):
    checked, results = intervals.verified(study.check_study(doc), records)
    require("shapeshifter" in results, "window-required")
    request = results["shapeshifter"]
    periods = request["isp_count"]
    seconds = request["window_minutes"] * 60
    require(request["response_matched"] and seconds == periods * 900, "unmatched-window")
    low, high = request["min_power"], request["max_power"]
    sources = {}
    for project in ("geisa", "citrineos", "everest"):
        if project in results:
            values = dict(compose.projections(project, results[project]))
            sources[project] = routing.integer(values["meter-active-power"])
    require(sources, "meter-power-required")
    require(len(set(sources.values())) == 1, "conflicting-meter-values")
    watts = next(iter(sources.values()))
    # Quarter-hours and integer watts produce an exact multiple of 0.25 Wh.
    energy_wh = watts * periods / 4
    if "citrineos" in results:
        register_w = routing.integer(1000 * results["citrineos"]["constant_hour_kwh"])
        require(watts == register_w, "charging-register-disagreement")

    report = dict(revision="mog.lfe-flexibility/v1", mode="synthetic", operational_authority=False,
                  comparison_sha256=checked, transaction_matched=False, delivery_verified=False,
                  first_isp=request["first_isp"], last_isp=request["first_isp"] + periods - 1,
                  duration_s=seconds, requested_min_w=low, requested_max_w=high,
                  measured_power_w=sources, magnitude_in_range=low <= watts <= high,
                  constant_power_energy_wh=energy_wh)
    if "urpx" in results:
        rate = results["urpx"]["rate_eur_per_mwh"]
        report["flat_price"] = dict(eur_per_mwh=rate, modeled_eur=energy_wh * rate / 1_000_000)
    if "hyphae" in results:
        # This APIS replay has its own local clock. Never rescale or truncate a trace.
        trace = results["hyphae"]
        duration = trace["ticks"] * trace["step_seconds"]
        totals = dict(duration_s=duration, equal_duration=duration == seconds,
                      pv_wh=trace["pv_wh"], demand_wh=trace["demand_wh"])
        if duration == seconds:
            totals["demand_plus_charge_minus_pv_wh"] = trace["demand_wh"] + energy_wh - trace["pv_wh"]
        report["emulator"] = totals
    if "operatorfabric" in results:
        expiry = results["operatorfabric"]["expiry_offset_s"]
        report["reminder"] = dict(expiry_after_s=expiry, covers_duration=expiry >= seconds)
    if "openleadr" in results:
        notice = results["openleadr"]
        require(notice["status"] == "cancelled" and notice["opted"] == "optOut" and
                notice["remaining"] == 0, "cancellation-required")
        report["independent_event"] = dict(status=notice["status"], opt_type=notice["opted"],
                                           acknowledged=notice["response_code"] == 200,
                                           qualifying_events=0)
    return dict(report, report_sha256=sha(encode(report)))
