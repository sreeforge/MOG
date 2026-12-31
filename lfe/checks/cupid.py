"""Use the Java interoperability types with their original XML namespace."""
from lfe.checks.java import execute
from lfe.worker import check


def run():
    return study(1800, 650)


def study(energy_kwh, reactive_kvar):
    p, q = map(int, execute("Power", energy_kwh, reactive_kvar).splitlines())
    check((p, q) == (energy_kwh * 1000, reactive_kvar * 1000), "power-multiplier")
    return dict(load_w=p, load_var=q, namespace="urn:ieee:std:2030.5:ns")
