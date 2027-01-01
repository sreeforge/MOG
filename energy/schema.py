"""Portable input shape. energy.model.validate remains authoritative for cross-field rules."""
from lfe.catalog import encode
from markets import clock
from review import core
from . import feeder, model


def obj(**fields):
    return dict(type="object", required=list(fields), properties=fields, additionalProperties=False)


def number(low, high, *, nullable=False):
    return dict(type=["integer", "null"] if nullable else "integer", minimum=low, maximum=high)


def array(items, high=model.MAX_INTERVALS, low=1):
    return dict(type="array", minItems=low, maxItems=high, items=items)


def choices(values):
    return dict(enum=list(values))


def request():
    """JSON Schema Draft 2020-12. No external references or payload-supplied imports."""
    label = dict(type="string", minLength=1, maxLength=80, pattern=r"^[ -~]*[!-~][ -~]*$")
    identifier = dict(type="string", pattern=r"^[a-z][a-z0-9-]{0,30}$",
                      **{"not": choices(("bus", "grid"))})
    token = dict(type="string", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")
    switch = dict(type="boolean")
    factor = number(0, 1000)
    efficiency = number(1, 1000)
    rating = number(1, model.MAX_W)
    power = number(0, model.MAX_W)
    energy = number(0, model.MAX_WH)
    price = number(-2000, 2000, nullable=True)
    capacity = number(0, 10**11, nullable=True)
    potential = number(0, model.MAX_W, nullable=True)
    common = dict(id=identifier, name=label, availability=array(factor))
    trace = dict(**common, rated_w=rating, seed_w=potential, profile_w=array(potential))
    asset = dict(oneOf=[
        obj(**trace, kind=dict(const="load"), priority=number(1, 3), cooling_permille=factor),
        obj(**trace, kind=dict(const="solar"), enrolled=switch),
        obj(**common, kind=choices(model.STORES), capacity_wh=number(1, model.MAX_WH),
            charge_w=rating, discharge_w=rating, min_wh=energy, max_wh=energy, initial_wh=energy,
            reserve_wh=energy, terminal_wh=energy, wear_per_mwh=number(0, 2000), enrolled=switch,
            eta_in=efficiency, eta_out=efficiency),
        obj(**common, kind=dict(const=model.GAS), maintenance=array(switch), rated_w=rating,
            **{key: number(*limits, nullable=True) for key, limits in model.GAS_PARAMETERS.items()}),
    ])
    site = obj(id=identifier, name=label, import_w=power, export_w=power, request_import_w=power,
               request_export_w=power, derate_permille=factor, queue_months=number(0, 600, nullable=True),
               stage=choices(("unknown", "concept", "queued", "screened")),
               connection_cost=capacity, upgrade_cost=capacity)
    tariff = number(0, 100_000)
    policy = obj(objective=choices(model.OBJECTIVES), mode=choices(("grid", "islanded")),
                 currency=choices(model.CURRENCIES), grid_charge=switch, allow_export=switch,
                 release_reserve=switch, peak_milli_per_kw=tariff, shed_per_mwh=tariff,
                 shortfall_per_mwh=tariff, solar_stress_permille=factor,
                 price_shift_per_mwh=number(-2000, 2000), fuel_stress_permille=number(0, 3000))
    day = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    zones = sorted(clock.directory()["areas"]) + ["GB-GBN", "GB-NIR"]
    time = obj(area=choices(zones), zone=dict(type="string", minLength=1, maxLength=64),
               day=dict(type="string", pattern="^" + day + "$"), first=number(1, 576),
               interval_minutes=choices(clock.STEPS))
    period = obj(utc_start=dict(type="string", pattern="^" + day + "T[0-9]{2}:[0-9]{2}Z$"),
                 import_per_mwh=price, export_per_mwh=price, target_w=power, quiet=switch, outage=switch)
    epoch = number(0, 4102444800)
    claims = [
        obj(role=dict(const=k), reference=token, origin=choices(core.ORIGINS),
            state=choices(core.STATES), recorded=epoch, expires=epoch)
        for k in model.ROLES]
    value = obj(revision=dict(const=model.REVISION), mode=dict(const="synthetic"), name=label,
                time=time, periods=array(period), assets=array(asset, 10), sites=array(site, 3),
                policy=policy, assumptions=array(label, 8),
                sources=dict(type="array", minItems=4, maxItems=5, prefixItems=claims))
    value["properties"]["feeder"] = dict(oneOf=[
        dict(type="null"), obj(template=dict(const=feeder.TEMPLATE), pairs=number(1, 64),
                               meter_var=array(number(-model.MAX_W, model.MAX_W, nullable=True)))])
    value["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    value["title"] = "MOG synthetic energy planning v1"
    value["description"] = (
        "Check exact integer tokens, input size, IDs, calendar membership, UTC alignment, "
        "lengths, asset mix, source windows, fuel role, ratings and energy bounds in MOG.")
    return value


if __name__ == "__main__":
    print(encode(request()).decode("ascii"))
