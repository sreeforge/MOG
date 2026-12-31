"""Score a synthetic baseline through OpenDSM's hourly CalTRACK metric implementation."""
import math

from lfe.worker import check


def run():
    return study([420, 450, 480, 450], [430, 440, 475, 455])


def study(hourly_kwh, hourly_baseline_kwh):
    import pandas as pd
    from opendsm.eemeter.models.hourly_caltrack.metrics import ModelMetrics

    index = pd.date_range("2025-01-01", periods=48, freq="h", tz="UTC")
    observed = pd.Series(list(map(float, hourly_kwh)) * 12, index=index)
    predicted = pd.Series(list(map(float, hourly_baseline_kwh)) * 12, index=index)
    scored = ModelMetrics(observed, predicted)
    expected = math.sqrt(sum((x - y) ** 2 for x, y in zip(hourly_kwh, hourly_baseline_kwh)) / 4)
    check(scored.merged_length == 48 and math.isclose(scored.rmse, expected)
          and math.isclose(scored.cvrmse, expected / observed.mean()), "model-metrics")
    incomplete = ModelMetrics(observed, predicted.iloc[1:])
    check(incomplete.merged_length == 47 and incomplete.warnings, "missing-observation")
    return dict(hours=scored.merged_length, rmse_kwh=round(float(scored.rmse), 8),
                cvrmse=round(float(scored.cvrmse), 8), missing_observation_flagged=True)
