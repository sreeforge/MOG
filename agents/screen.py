"""Independent, finite supervision for a synthetic two-bus study. No inference."""
from itertools import product
from math import isqrt

from lfe.catalog import require
from .context import BLOCK_KWH, ORIGINAL, POLICY, QUARTERS, SITES, UNCERTAINTY_KWH

PAIRS = tuple(product(QUARTERS, repeat=2))
BASELINE = (ORIGINAL, ORIGINAL)


def choices(east, west):
    require(all(type(x) is int and x in QUARTERS for x in (east, west)), "invalid-slots")
    return east, west


def profile_after(readings, pair):
    values = list(readings)
    for slot in choices(*pair):
        values[ORIGINAL - 1] -= BLOCK_KWH
        values[slot - 1] += BLOCK_KWH
    require(sum(values) == sum(readings), "energy-not-conserved")
    return values


def bounds(frame, kw):
    """Conservative receiving mV and current mA for the high-voltage solution.

    B = E² - 2(RP + XQ), D = B² - 4|Z|²|S|². With mΩ and kW/kvar the
    products are already in V². Floor the squared voltage in mV². An upper
    bound on current follows from |S|² = 3|V|²|I|², using line-line voltage.
    """
    require(type(kw) is int and kw >= 0, "negative-load")
    r = frame.line_milliohm + POLICY["source_milliohm"][0]
    x = frame.reactance_milliohm + POLICY["source_milliohm"][1]
    q = frame.reactive_kvar
    s2 = kw * kw + q * q
    b = (frame.nominal_kv * 1000) ** 2 - 2 * (r * kw + x * q)
    d = b * b - 4 * (r * r + x * x) * s2
    if b <= 0 or d < 0:
        return None
    v2 = (b * 10**6 + isqrt(d * 10**12)) // 2
    if v2 <= 0:
        return None
    # ceil(sqrt(n/d)) = 1 + floor(sqrt((n - 1) // d)) for positive integers.
    max_ma = 1 + isqrt((s2 * 10**18 - 1) // (3 * v2))
    min_mv = isqrt(v2)
    # For all positive loads and impedances in this case, V <= E.
    return min_mv, max_ma


def interval(frame, kwh):
    if kwh <= UNCERTAINTY_KWH or kwh + UNCERTAINTY_KWH > 900:
        return dict(reasons=["outside-meter-range"])
    limit_ma = 1000 * min(frame.limit_a, POLICY["line_rating_a"])
    min_mv = frame.nominal_kv * 1000 * POLICY["voltage_permille"][0]
    high_kw = 4 * (kwh + UNCERTAINTY_KWH)
    mv, ma = frame.nominal_kv * 10**6, 0
    # The constraints are separable across slots. Cover every integral error
    # in each slot. Never combine the best of one scenario with another.
    for error in range(-UNCERTAINTY_KWH, UNCERTAINTY_KWH + 1):
        result = bounds(frame, 4 * (kwh + error))
        if result is None:
            return dict(reasons=["no-ac-solution"])
        mv, ma = min(mv, result[0]), max(ma, result[1])
    margins = {"current_ma": limit_ma - ma, "voltage_mv": mv - min_mv,
               "active_kw": frame.active_limit_kw - high_kw,
               "reactive_kvar": frame.reactive_limit_kvar - frame.reactive_kvar}
    return dict(max_current_ma=ma, min_voltage_mv=mv, margin=margins,
                reasons=[name for name, margin in margins.items() if margin < 0])


def compare(frame):
    """Check every pair, including the unchanged case and the individually feasible moves."""
    if frame.holds:
        return []
    cache = {}
    rows = []
    for pair in PAIRS:
        loads = profile_after(frame.readings_kwh, pair)
        for load in loads:
            if load not in cache:
                cache[load] = interval(frame, load)
        slots = [cache[v] for v in loads]
        vetoes = [site + "-opt-out" for site, slot in zip(SITES, pair, strict=True)
                  if site not in frame.participants and slot != ORIGINAL]
        for index, slot in enumerate(slots, 1):
            vetoes.extend(f"q{index}-{code}" for code in slot["reasons"])
        row = dict(east=pair[0], west=pair[1], readings_kwh=loads, vetoes=vetoes)
        if all("margin" in s for s in slots):
            row.update(peak_ma=max(s["max_current_ma"] for s in slots),
                       min_margin={key: min(s["margin"][key] for s in slots)
                                   for key in slots[0]["margin"]})
        rows.append(row)
    return rows


def score(row):
    changes = int(row["east"] != ORIGINAL) + int(row["west"] != ORIGINAL)
    return row["peak_ma"], changes, row["east"], row["west"]


def best(rows):
    return min((row for row in rows if not row["vetoes"]), key=score, default=None)
