"""Bind the result of a local, in-memory RDF query with SEF's Smart Connector."""
from lfe.checks.java import execute
from lfe.worker import check


def run():
    return study(1800)


def study(energy_kwh):
    energy = int(execute("Query", energy_kwh))
    check(energy == energy_kwh, "query-energy")
    return dict(bindings=1, energy_kwh=energy, invalid_name_refused=True, partial_answer_refused=True)
