"""Check BDF canonical labels and a deliberately incomplete synthetic trace."""
from lfe.worker import check


def run():
    result = study([3700, 3800, 3900], [1000] * 3, 60)
    check(result.pop("integral_mwh") == 126.66666667, "cell-energy")
    return result


def study(cell_mv, cell_ma, sample_seconds):
    import pandas as pd
    from bdf._validate import validate_df

    trace = pd.DataFrame({"Test Time / s": [0., float(sample_seconds), 2. * sample_seconds],
                          "Voltage / V": [v / 1000 for v in cell_mv],
                          "Current / A": [a / 1000 for a in cell_ma]})
    valid = validate_df(trace)
    missing = validate_df(trace.drop(columns=["Current / A"]), raise_on_error=False)
    check(valid["ok"] and not missing["ok"] and missing["missing"] == ["Current / A"],
          "bdf-validation")
    check(valid["time_stats"]["monotonic"], "nonmonotonic")
    watts = trace["Voltage / V"] * trace["Current / A"]
    mwh = (watts[0] + 2 * watts[1] + watts[2]) * sample_seconds / 7.2
    return dict(integral_mwh=round(float(mwh), 8) + 0.0, required_columns=sorted(valid["required"]), samples=len(trace),
                duration_s=int(trace["Test Time / s"].iloc[-1]), missing_current_refused=True)
