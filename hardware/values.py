"""Shared constraints for the offline interchange. UTC milliseconds, exact scaled integers."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
import re

from lfe.catalog import encode, require, sha

MAX_INPUT = 96_000
MAX_SITE = 72_000
MAX_SAMPLES = 192
MAX_POINTS = 64
MAX_ASSETS = 100
MAX_ACTIONS = 32
MAX_SCALE = 10**12
REVISION = "mog.hardware/v1"
RECORD = "mog.hardware-record/v1"
ID = r"[A-Za-z][A-Za-z0-9_-]{0,31}"
TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
                  r"(?:\.[0-9]{1,3}0{0,6})?(?:Z|[+-](?:0[0-9]|1[0-4]):[0-5][0-9])")
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
UNITS = ("C", "%", "W", "Wh", "var", "ohm", "VA", "V", "A", "Hz", "state", "kPa", "L/s", "rpm",
         "mm/s", "m/s", "ppm", "dB", "kWh/m2", "W/m2", "m", "mm", "s", "count")
QUALITIES = ("good", "uncertain", "bad")
LANES = ("simulated", "modeled", "observed-export")


def digest(obj):
    return sha(encode(obj))


def interchange(value):
    """Browser JSON collapses integral floating-point samples (including -0.0) to integers."""
    if type(value) is float and value.is_integer() and abs(value) <= 2**53 - 1:
        return int(value)
    if type(value) is dict:
        return {k: interchange(v) for k, v in value.items()}
    if type(value) is list:
        return [interchange(v) for v in value]
    return value


def fields(obj, keys, reason, optional=""):
    required = set(keys.split())
    require(type(obj) is dict and required <= obj.keys() <= required.union(optional.split()), reason)
    return obj


def integer(value, low, high, reason):
    require(type(value) is int and low <= value <= high, reason)
    return value


def items(value, high, reason, low=0):
    require(type(value) is list and low <= len(value) <= high, reason)
    return value


def flag(value):
    require(type(value) is bool, "expected-boolean")
    return value


def code(value, reason="identifier"):
    require(type(value) is str and re.fullmatch(ID, value), reason)
    return value


def choice(value, choices, reason):
    require(type(value) is str and value in choices, reason)
    return value


def label(value, size=64):
    require(type(value) is str and 0 < len(value) <= size and value.isprintable()
            and value == value.strip(), "invalid-label")
    return value


def hash_value(value):
    require(type(value) is str and re.fullmatch("[0-9a-f]{64}", value), "invalid-digest")
    return value


def instant(value):
    return integer(value, 946684800000, 4102444799999, "time-out-of-range")


def timestamp(text):
    """Require an explicit offset. Reject sub-ms loss and the unknown-offset convention."""
    require(type(text) is str and TIME.fullmatch(text) and not text.endswith("-00:00")
            and (text[-5:-3] != "14" or text.endswith(":00") or text.endswith("Z")),
            "timestamp-format")
    # Normalize fractional precision for Python 3.10 and later.
    text = re.sub(r"\.(\d+)", lambda m: "." + (m[1]+"000")[:3], text)
    try:
        delta = datetime.fromisoformat(text.replace("Z", "+00:00")) - EPOCH
    except ValueError:
        raise ValueError("timestamp-date") from None
    return instant(delta // timedelta(milliseconds=1))


def iso(epoch):
    return (EPOCH + timedelta(milliseconds=instant(epoch))).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")


def number(value):
    """Bound decimal work and retain the sign. Accept a decimal string for text protocols."""
    require(type(value) in (int, float, str), "expected-number")
    text = str(value)
    require(len(text) <= 28 and re.fullmatch(
        r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]{1,3})?", text), "invalid-decimal")
    try:
        result = Decimal(text)
    except InvalidOperation:
        raise ValueError("invalid-decimal") from None
    require(result.is_finite() and -30 <= result.as_tuple().exponent <= 12
            and result.copy_abs() <= 10**13, "number-out-of-range")
    return result


def milli(value, multiplier=0):
    """Convert once, nearest thousandth, ties to even. A state is either 0 or 1000."""
    integer(multiplier, -9, 9, "scale-out-of-range")
    with localcontext() as ctx:
        ctx.prec = 42
        exact = number(value).scaleb(3 + multiplier)
        rounded = exact.to_integral_value(rounding=ROUND_HALF_EVEN)
        require(not exact or rounded, "below-resolution")
        return integer(int(rounded), -MAX_SCALE, MAX_SCALE, "value-out-of-range")


def scaled(value, unit):
    integer(value, -MAX_SCALE, MAX_SCALE, "reading-out-of-range")
    if unit == "state":
        require(value in (0, 1000), "binary-range")
    elif unit == "%":
        require(0 <= value <= 100_000, "percentage-range")
    elif unit == "C":
        require(value >= -273150, "absolute-zero")
    return value
