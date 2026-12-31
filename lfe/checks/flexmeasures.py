"""Run the native import and optimizer on independent disposable socket-only databases."""
from exchange import native_flexmeasures, native_optimizer
from lfe.worker import check


def run():
    imported = native_flexmeasures.qualify()
    optimized = native_optimizer.qualify()
    check(imported["native_import_verified"] and optimized["native_optimization_verified"]
          and imported["checks"]["clean_shutdown"] and optimized["checks"]["clean_shutdown"],
          "flexmeasures-check")
    return dict(postgresql=optimized["postgresql"], imported=imported["checks"],
                optimization=optimized["checks"])


def study(prices_eur_per_mwh, reserve_mwh):
    from importlib.metadata import version
    from datetime import timedelta
    from postgres import qualification as pg

    opt = native_optimizer
    flex = native_flexmeasures
    check(all(version(name) == pin for name, pin in opt.VERSIONS.items()), "unsupported-stack")
    battery = dict(opt.fixture(), reserve_kwh=1000 * reserve_mwh)

    def compute(connect, restart):
        app, db = flex.application(flex.provision(connect))
        app.config.update(FLEXMEASURES_LP_SOLVER_OPTIONS={"time_limit": 15},
                          FLEXMEASURES_LP_SOLVER="highspy")
        with app.app_context():
            from flexmeasures import Asset, AssetType, Sensor

            try:
                db.create_all()
                asset = Asset(name="Synthetic", generic_asset_type=AssetType(name="Battery"))
                power = Sensor(name="Power", generic_asset=asset, unit="kW",
                               timezone="UTC", event_resolution=opt.HOUR)
                stock = Sensor(name="Energy", generic_asset=asset, unit="kWh",
                               timezone="UTC", event_resolution=timedelta(0))
                db.session.add_all([power, stock])
                db.session.commit()
                schedules = opt.schedule(power, stock, battery, prices_eur_per_mwh)
                raw_p, raw_e, raw_cost = opt.measurements(schedules, power, stock)
                flows = list(map(opt.whole, raw_p))
                energy = list(map(opt.whole, raw_e))
                cost = opt.whole(raw_cost)
                check(energy[0] == energy[-1] == 6000
                      and all(battery["reserve_kwh"] <= e <= 16000 for e in energy)
                      and all(a + p == b and abs(p) <= 8000 for a, b, p in zip(energy, energy[1:], flows))
                      and 1000 * cost == sum(p * v for p, v in zip(flows, prices_eur_per_mwh, strict=True)),
                      "storage-balance")
                return dict(power_kw=flows, energy_kwh=energy, net_cost_eur=cost,
                            reserve_kwh=battery["reserve_kwh"])
            finally:
                db.session.remove()
                db.engine.dispose()

    report = pg.disposable(compute, flex.DRIVER)
    check(report.pop("clean_shutdown") is True, "database-shutdown")
    return report
