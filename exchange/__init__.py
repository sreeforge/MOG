"""Reviewed offline file adapters. No runtime plugins or native dependencies."""
from dataclasses import dataclass
import json
import math
from typing import Callable

from capacity import study
from electrical.radial import CASES, pgm_input
from . import hyphae

MAX_BYTES = 1024 * 1024


def decode(raw):
    def unique(pairs):
        obj = dict(pairs)
        study.require(len(obj) == len(pairs), "duplicate-field")
        return obj

    def finite(text):
        value = float(text)
        study.require(math.isfinite(value), "nonfinite-number")
        return value

    study.require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "invalid-size")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                          parse_float=finite, parse_constant=finite)
    except study.Invalid:
        raise
    except (ValueError, RecursionError) as exc:
        raise study.Invalid("invalid-json") from exc


@dataclass(frozen=True)
class Adapter:
    project: str
    direction: str
    input_format: str
    output_format: str
    convert: Callable
    choices: tuple = ()


# Each converter operates only on in-memory data. Select the format explicitly.
ADAPTERS = {
    "hyphae-web": Adapter("Hyphae", "import", "apis-web /get/log JSON",
                          "mog.storage-snapshot/v1", hyphae.web),
    "hyphae-inventory": Adapter("Hyphae", "import", "scoped apis-web records and unit roster",
                                "mog.storage-snapshot/v1", hyphae.inventory),
    "hyphae-emulator": Adapter("Hyphae", "import", "apis-emulator JSON",
                               "mog.storage-snapshot/v1", hyphae.emulator),
    "hyphae-series": Adapter("Hyphae", "import", "timed apis-emulator samples",
                             "mog.emulator-series/v1", hyphae.series),
    "power-grid-model": Adapter("Power Grid Model", "export", "built-in",
                                "PGM input JSON 1.0", pgm_input, tuple(CASES)),
    "flexmeasures": Adapter("FlexMeasures", "export", "mog.transfer/v1",
                            "event_start,event_value CSV", study.flex_csv,
                            ("demand_kw", "deliverable_upper_kw", "shortfall_lower_kw")),
}


def catalog():
    return {name: dict(project=a.project, direction=a.direction, input_format=a.input_format,
                       output_format=a.output_format, choices=list(a.choices))
            for name, a in ADAPTERS.items()}


def convert(name, raw=None, choice=None):
    """Return a complete file or withhold it. Never infer a format from the payload."""
    study.require(name in ADAPTERS, "unknown-adapter")
    adapter = ADAPTERS[name]
    args = []
    if adapter.input_format == "built-in":
        study.require(raw is None, "unexpected-input")
    else:
        args.append(decode(raw))
    if adapter.choices:
        study.require(choice in adapter.choices, "invalid-choice")
        args.append(choice)
    else:
        study.require(choice is None, "unexpected-choice")
    try:
        result = adapter.convert(*args)
        return result if isinstance(result, bytes) else study.encoded(result) + b"\n"
    except study.Invalid:
        raise
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError) as exc:
        raise study.Invalid("invalid-record") from exc
