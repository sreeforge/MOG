"""Compare the aggregate and per-metric implementations on a synthetic demand series."""
import math

from lfe.worker import check


def run():
    return study([420, 450, 480, 450], [450000] * 4)


def study(readings_kwh, forecast_wh):
    import numpy as np
    from ts_core import single_user_metrics

    actual = np.array(readings_kwh, dtype=float)
    forecast = np.array(forecast_wh, dtype=float) / 1000
    fused = single_user_metrics(actual, forecast)
    separate = single_user_metrics(actual, forecast, metrics=["mae", "rmse", "r2"])
    residual = actual - forecast
    check(math.isclose(separate["mae"], np.mean(abs(residual)))
          and math.isclose(separate["rmse"], np.sqrt(np.mean(residual ** 2)))
          and math.isclose(separate["r2"], 1 - np.sum(residual ** 2) / np.sum((actual - actual.mean()) ** 2),
                           abs_tol=1e-8, rel_tol=1e-6), "forecast-error")
    check(all(math.isclose(fused[key], value) for key, value in separate.items()), "metrics-disagree")
    return dict(readings_kwh=actual.tolist(), forecast_kwh=forecast.tolist(),
                mae_kwh=round(float(fused["mae"]), 8), rmse_kwh=round(float(fused["rmse"]), 8),
                r2=round(float(fused["r2"]), 8) + 0.0)
