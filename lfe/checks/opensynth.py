"""Use the upstream fidelity metric without training or loading a model."""
from datetime import datetime, timedelta
import math
from statistics import correlation

from lfe.worker import check


def run():
    return study([420, 450, 480, 450])


def study(readings_kwh):
    import polars as pl
    from fidelity import calculate_auto_correlation_for_column

    energy = list(map(float, readings_kwh)) * 12
    start = datetime(2025, 1, 1)
    times = [start + i * timedelta(minutes=15) for i in range(len(energy))]
    df = pl.DataFrame({"datetime": times, "energy": energy})
    shifts = {"quarter": 1, "half": 2, "hour": 4}
    actual = calculate_auto_correlation_for_column(df, "energy", shifts=shifts).row(0, named=True)
    for label, lag in shifts.items():
        reference = correlation(energy[lag:], energy[:-lag])
        check(math.isclose(actual[label], reference, abs_tol=1e-9), "lag-correlation")
    return dict(samples=len(times), interval_s=900, readings_kwh=energy[:4],
                correlations={k: round(v, 8) + 0.0 for k, v in actual.items()})
