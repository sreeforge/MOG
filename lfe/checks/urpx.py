"""Validate one linked electricity plan, price, ledger and billing cycle with URPX."""
from datetime import date
from decimal import Decimal

from lfe.worker import ASSETS, check


def run():
    result = study(1)
    check(result.pop("checked_start_day") == 1, "billing-day")
    return result


def study(billing_start_day):
    from pyshacl import validate
    from rdflib import Graph, Literal, Namespace, RDF, URIRef, XSD

    shapes = Graph().parse(ASSETS / "data/shacl/urpx-shacl.ttl", format="turtle")
    ontology = Graph().parse(ASSETS / "data/ontology/urpx-ontology.ttl", format="turtle")
    model = Namespace("https://urpx.org/ns/ontology/")
    data = Graph()

    def add(kind, **properties):
        node = URIRef("urn:mog:synthetic:" + kind)
        data.add((node, RDF.type, model[kind]))
        for name, value in properties.items():
            obj = value if isinstance(value, (URIRef, Literal)) else Literal(value)
            data.add((node, model[name], obj))
        return node

    interval = Literal("PT15M", datatype=XSD.duration)
    cycle = add("BillingCycle", intervalDuration=interval)
    metric = add("MetricSpecification", commodity=model.electricity, unitOfMeasure=model.kWh,
                 intervalDuration=interval)
    usage = add("MetricInput", name="Synthetic imports", metricInputType=model.measuredMetricInput,
                hasMetricSpecification=metric)
    ledger = add("Ledger", name="Energy", hasBillingCycle=cycle, referencesMetricInput=usage)
    definition = add("PriceDefinition", name="Flat energy", referencesLedger=ledger,
                     referencesMetricInput=usage, hasMetricSpecification=metric, priceCurrency="EUR")
    billing = add("BillingModel", hasLedger=ledger, hasPriceDefinition=definition)
    elements = add("PlanElements", hasBillingModel=billing, hasMetricInput=usage)
    price = add("Price", unitPrice=Decimal("0.125"), baseQuantity=Decimal("1"), priceCurrency="EUR",
                referencesPriceDefinition=definition, hasMetricSpecification=metric)
    prices = add("Prices", hasPrice=price)
    coverage = add("CoverageClaim", completenessResult=model.partial)
    group = add("RateGroup", rateGroupName="Example", rateGroupIdentifier="group-1")
    plan = add("RatePlan", name="Synthetic flat rate", ratePlanUniqueIdentifier="plan-1",
               priceCurrency="EUR", initialEffectiveDate=date(2025, 1, 1), commodity=model.electricity,
               hasRateGroup=group, timezoneIdentifier="Europe/London")
    version = add("RatePlanVersion", changeReason=model.initial, hasPlanElements=elements,
                  hasPrices=prices, hasCoverageClaim=coverage, forRatePlan=plan,
                  serviceRole=model.retailSupplyRole)
    data.add((plan, model.hasRatePlanVersion, version))

    def valid(day):
        data.set((cycle, model.cycleStartDay, Literal(day)))
        passed, report, _ = validate(data, shacl_graph=shapes, ont_graph=ontology,
                                     inference="none", do_owl_imports=False)
        check(isinstance(report, Graph), "validation-failed")
        return passed

    check(valid(1) and valid(31) and not valid(0) and not valid(32), "cycle-day")
    # The price must have exactly one representation. Recheck after restoring the valid graph.
    data.add((price, model.amount, Literal(Decimal("1"))))
    check(not valid(billing_start_day), "ambiguous-price")
    data.remove((price, model.amount, None))
    check(valid(billing_start_day), "invalid-rate")
    unit = data.value(metric, model.unitOfMeasure, any=False)
    amount = data.value(price, model.unitPrice, any=False).toPython()
    check(unit == model.kWh and data.value(price, model.baseQuantity, any=False).toPython() == 1
          and str(data.value(price, model.priceCurrency, any=False)) == "EUR", "price-units")
    check(amount * 1000 == 125, "flat-rate")
    return dict(checked_start_day=billing_start_day, valid_start_days=[1, 31], rejected_start_days=[0, 32],
                type="BillingCycle", rate_eur_per_mwh=int(amount * 1000), ambiguous_price_refused=True)
