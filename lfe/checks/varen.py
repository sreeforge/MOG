"""Exercise VAREN's robust conductor fit on an invented 100 metre span."""
from lfe.worker import check


def run():
    return study(100, 5)


def study(span_m, sag_m):
    import numpy as np
    from fitting import approximateLineOrParabola, robust_polyfit_huber

    x = np.linspace(-span_m/2, span_m/2, 51)
    curve = 4 * sag_m / (span_m ** 2)
    data = 10 + curve * x ** 2
    data[25] += 20
    simple = approximateLineOrParabola(x, data, 2)
    robust = robust_polyfit_huber(x, data, 2)
    check(np.allclose(robust, [curve, 0, 10], atol=1e-6)
          and abs(simple[-1] - 10) > .1, "robust-profile")
    mid, end = np.polyval(robust, [0, span_m/2])
    return dict(span_m=span_m, samples=len(x), sag_m=round(float(end - mid), 5),
                midpoint_m=round(float(mid), 5), ordinary_midpoint_m=round(float(simple[-1]), 5))
