"""Replaceable read-only codecs. Inputs are isolated, explicitly mapped export fragments."""
from dataclasses import dataclass
from typing import Callable

from lfe.catalog import require
from .values import QUALITIES, choice, number, scaled


@dataclass(frozen=True)
class Reading:
    milli: int | None
    quality: str = "good"
    detail: str = "decoded"


@dataclass(frozen=True)
class Codec:
    protocol: str
    version: str
    fragment: str
    check: Callable
    read: Callable
    explicit_layout: bool = False

    def describe(self):
        return dict(protocol=self.protocol, version=self.version, fragment=self.fragment,
                    mode="offline-fragment", conformance=False, hardware_tested=False,
                    writes=False, transport=False, explicit_layout=self.explicit_layout)


def result(reading, unit, supplied):
    """A local declaration can reduce quality, never upgrade a device's warning."""
    order = QUALITIES.index(choice(supplied, QUALITIES, "source-quality"))
    index = max(order, QUALITIES.index(reading.quality))
    if reading.milli is not None:
        scaled(reading.milli, unit)
    else:
        require(index == 2, "missing-value")
    return Reading(reading.milli, QUALITIES[index],
                   "source-" + supplied if index > QUALITIES.index(reading.quality) else reading.detail)


def numeric(raw):
    require(type(raw) in (int, float), "numeric-type")
    number(raw)
    return raw


def same_time(expected, actual):
    require(expected == actual, "source-time-mismatch")
