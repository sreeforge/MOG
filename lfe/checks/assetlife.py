"""Exercise the AssetLife Weibull model against its analytic survival function."""
import math

from lfe.worker import check


def run():
    return study(20, 2)


def study(weibull_scale_years, weibull_shape):
    from assetlife.lifetime_models import Weibull

    model = Weibull(shape=float(weibull_shape), rate=1 / weibull_scale_years)
    ages = [0.0, 10.0, 20.0, 30.0]
    survival = [float(p) for p in model.sf(ages)]
    failure = [float(p) for p in model.cdf(ages)]
    for age, p, q in zip(ages, survival, failure):
        check(math.isclose(p, math.exp(-((age / weibull_scale_years) ** weibull_shape)),
                          abs_tol=1e-12) and math.isclose(p + q, 1),
              "weibull-probability")
    median = float(model.median())
    check(math.isclose(median, weibull_scale_years * math.log(2) ** (1 / weibull_shape)), "median")
    return dict(age_years=ages, survival=[round(v, 8) for v in survival],
                median_years=round(median, 6), conditional_failure_10_to_20=round(1-survival[2]/survival[1], 8))
