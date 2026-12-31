"""Compute a deterministic four-interval forecast based on prior synthetic days."""
from datetime import timedelta
from statistics import median

from lfe.worker import check


def run():
    return study([405, 435, 465, 495])


def study(history_kwh):
    import pandas as pd
    from openstef_core.datasets.validated_datasets import ForecastInputDataset
    from openstef_core.types import LeadTime, Quantile
    from openstef_models.models.forecasting.flatliner_forecaster import FlatlinerForecaster

    history = list(map(float, history_kwh)) * 48
    index = pd.date_range("2024-12-30", periods=len(history), freq="15min", tz="UTC")
    start = index[-1] + timedelta(minutes=15)
    observations = ForecastInputDataset(data=pd.DataFrame({"load": history}, index=index),
                                        sample_interval=timedelta(minutes=15), forecast_start=start)
    model = FlatlinerForecaster(quantiles=[Quantile(.5)], predict_median=True,
                                horizons=[LeadTime(timedelta(hours=1))])
    model.fit(observations)
    forecast = model.predict(observations).data
    # The upstream lead-time range includes both ends. MOG intervals are half open.
    check(forecast.index.equals(pd.date_range(start, periods=5, freq="15min")), "forecast-horizon")
    values = forecast.iloc[:-1, 0].tolist()
    check(model.is_fitted and values == [median(history_kwh)] * 4, "forecast")
    return dict(history_points=len(index), interval_s=900, interval_start_epoch=int(start.timestamp()),
                forecast_kwh=values)
