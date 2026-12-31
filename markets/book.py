"""Project one verified synthetic meter hour into an illustrative import account."""
from lfe import events, intervals, routing, study
from lfe.catalog import encode, require, sha

from .clock import TABLE_SHA256, calendar
from .review import review


LAYOUTS = ("single-price", "nodal", "zonal")
DELIVERY = {"area", "zone", "day", "interval_minutes", "start_local"}
BOOK = {"revision", "mode", "operational_authority", "delivery", "first_period", "currency",
        "layout", "clock_sha256", "orders", "five_minute_kwh"}
QUANTITIES = {
    "day_ahead_kwh": (0, 3600),
    "intraday_delta_kwh": (-3600, 3600),
    "right_kwh": (0, 3600),
    "capacity_kw": (0, 14400),
    "reserve_kw": (0, 14400),
}
PRICES = ("day_ahead_milli_per_mwh", "intraday_milli_per_mwh", "balancing_milli_per_mwh",
          "source_milli_per_mwh", "capacity_milli_per_mw_period", "reserve_milli_per_mw_period")
TOTALS = ("meter_kwh", "day_ahead_kwh", "intraday_delta_kwh", "scheduled_kwh", "imbalance_kwh",
          "day_ahead_micro", "intraday_micro", "balancing_micro", "capacity_credit_micro",
          "reserve_credit_micro", "right_credit_micro", "net_import_cost_micro")


def _window(delivery, first):
    require(type(delivery) is dict and set(delivery) == DELIVERY, "invalid-delivery")
    day = calendar(**delivery)
    count = 60 // day["interval_minutes"]
    require(type(first) is int and 1 <= first <= day["count"] - count + 1, "hour-outside-day")
    return day["periods"][first - 1:first - 1 + count]


def _labels(currency, layout):
    require(type(currency) is str and len(currency) == 3 and currency.isascii()
            and currency.isalpha() and currency.isupper(), "invalid-currency-label")
    require(layout in LAYOUTS, "invalid-layout")


def template(area, zone, day, interval_minutes, *, start_local="00:00", first_period=1,
             currency="XTS", layout="single-price"):
    """The optional five-minute scenario matches the standard synthetic study only."""
    _labels(currency, layout)
    delivery = dict(area=area, zone=zone, day=day, interval_minutes=interval_minutes, start_local=start_local)
    periods = _window(delivery, first_period)
    orders = [dict(utc_start=period["utc_start"], day_ahead_kwh=1800 // len(periods),
                   intraday_delta_kwh=0, day_ahead_milli_per_mwh=50000, intraday_milli_per_mwh=60000,
                   balancing_milli_per_mwh=80000, right_kwh=0, source_milli_per_mwh=0,
                   capacity_kw=0, capacity_milli_per_mw_period=0, reserve_kw=0,
                   reserve_milli_per_mw_period=0) for period in periods]
    split = [140] * 3 + [150] * 3 + [160] * 3 + [150] * 3 if interval_minutes == 5 else []
    return dict(revision="mog.market-book/v1", mode="synthetic", operational_authority=False,
                clock_sha256=TABLE_SHA256, delivery=delivery, first_period=first_period, layout=layout,
                currency=currency, orders=orders, five_minute_kwh=split)


def _validate_order(order, period, layout):
    require(type(order) is dict and set(order) == set(QUANTITIES).union(PRICES, {"utc_start"})
            and order["utc_start"] == period["utc_start"], "invalid-period-order")
    for key, (low, high) in QUANTITIES.items():
        require(type(order[key]) is int and low <= order[key] <= high, "invalid-quantity")
    for key in PRICES:
        require(type(order[key]) is int and abs(order[key]) <= 100000000, "invalid-price")
    require(0 <= order["day_ahead_kwh"] + order["intraday_delta_kwh"] <= 3600, "invalid-net-import")
    if layout == "single-price":
        require(order["right_kwh"] == order["source_milli_per_mwh"] == 0, "spread-needs-two-locations")


def validate(book):
    require(type(book) is dict and set(book) == BOOK and book["revision"] == "mog.market-book/v1"
            and book["mode"] == "synthetic" and book["operational_authority"] is False
            and book["clock_sha256"] == TABLE_SHA256, "invalid-market-book")
    _labels(book["currency"], book["layout"])
    periods = _window(book["delivery"], book["first_period"])
    orders = book["orders"]
    require(type(orders) is list and len(orders) == len(periods), "wrong-order-count")
    for order, period in zip(orders, periods):
        _validate_order(order, period, book["layout"])
    split = book["five_minute_kwh"]
    require(type(split) is list and len(split) == (12 if len(periods) == 12 else 0)
            and all(type(v) is int and 0 <= v <= 900 for v in split), "invalid-five-minute-scenario")
    return periods


def _meter(doc, records):
    study.check_study(doc)
    comparison, results = intervals.verified(doc, records)
    names = sorted(set(intervals.METERS).intersection(results))
    require(names, "interval-meter-required")
    quarters = doc["parameters"]["readings_kwh"]
    for name in names:
        output = results[name]
        require(output["interval_s"] == 900 and list(map(routing.integer, output["readings_kwh"])) == quarters
                and routing.integer(output["energy_kwh"]) == sum(quarters), "meter-disagreement")
    return dict(comparison_sha256=comparison, meters=names, quarter_kwh=list(quarters), interval_s=900,
                original_start_epoch=results.get("rtdip", {}).get("interval_start_epoch"))


def _loads(book, quarters):
    step = book["delivery"]["interval_minutes"]
    if step == 5:
        split = book["five_minute_kwh"]
        require([sum(split[i:i+3]) for i in range(0, 12, 3)] == quarters, "five-minute-energy-mismatch")
        return split
    width = step // 15
    return [sum(quarters[i:i+width]) for i in range(0, 4, width)]


def _post(period, order, meter):
    ahead, delta = order["day_ahead_kwh"], order["intraday_delta_kwh"]
    scheduled = ahead + delta
    imbalance = meter - scheduled
    # kWh * milli-units/MWh and kW * milli-units/MW-period both give micro-units.
    day_cost = ahead * order["day_ahead_milli_per_mwh"]
    trade = delta * order["intraday_milli_per_mwh"]
    balancing = imbalance * order["balancing_milli_per_mwh"]
    capacity = order["capacity_kw"] * order["capacity_milli_per_mw_period"]
    reserve = order["reserve_kw"] * order["reserve_milli_per_mw_period"]
    spread = order["right_kwh"] * (order["day_ahead_milli_per_mwh"] - order["source_milli_per_mwh"])
    net = day_cost + trade + balancing - capacity - reserve - spread
    return dict(period, meter_kwh=meter, day_ahead_kwh=ahead, intraday_delta_kwh=delta,
                scheduled_kwh=scheduled, imbalance_kwh=imbalance, day_ahead_micro=day_cost,
                intraday_micro=trade, balancing_micro=balancing, capacity_credit_micro=capacity,
                reserve_credit_micro=reserve, right_credit_micro=spread, net_import_cost_micro=net)


def reconcile(book, doc, records):
    """Revalidate the entire study before using one meter profile, even with multiple readers."""
    periods = validate(book)
    source = _meter(doc, records)
    loads = _loads(book, source["quarter_kwh"])
    require(len(loads) == len(periods), "wrong-load-count")
    rows = [_post(*values) for values in zip(periods, book["orders"], loads)]
    totals = {key: sum(row[key] for row in rows) for key in TOTALS}
    require(totals["meter_kwh"] == sum(source["quarter_kwh"])
            == totals["scheduled_kwh"] + totals["imbalance_kwh"], "unbalanced-energy")
    result = dict(revision="mog.market-account/v1", mode="synthetic", operational_authority=False,
                  book_sha256=sha(encode(book)), clock_sha256=TABLE_SHA256,
                  delivery=dict(book["delivery"]), layout=book["layout"], currency=book["currency"],
                  source=source, mapping="scenario-five-minute-split" if len(rows) == 12 else "scenario-relabel",
                  review=review(book["delivery"]["area"]), periods=rows, totals=totals)
    return dict(result, account_sha256=sha(encode(result)))


def from_journal(book, journal, key):
    event = events.unpack(key, journal.lookup(key))
    require("study" in event, "market-study-required")
    return reconcile(book, event["study"], event["receipts"])


def verify(expected, submitted):
    """Compare against an independently recomputed account, including types and metadata."""
    require(encode(expected) == encode(submitted), "market-account-mismatch")
    return dict(revision="mog.market-check/v1", mode="synthetic", operational_authority=False,
                account_sha256=expected["account_sha256"], status="recomputed-match")
