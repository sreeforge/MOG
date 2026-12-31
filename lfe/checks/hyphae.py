"""Use the same unmodified APIS Python emulator and safety checks as the exchange adapter."""
from exchange.native_hyphae import qualify
from lfe.worker import ASSETS, check


def run():
    result = qualify(ASSETS / "emulator")
    check(result["native_emulator_tested"] and result["status"] == "matched", "emulator")
    return {key: result[key] for key in ("units", "ticks", "step_seconds", "demand_wh", "pv_wh",
                                         "final_rsoc_percent", "negative_controls")}


def study(emulator_intervals):
    return qualify(ASSETS / "emulator", intervals=emulator_intervals)
