"""Optional FlexMeasures CSV qualification in a fresh private PostgreSQL lab."""
import argparse
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from importlib.metadata import version
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from capacity import study
from postgres import qualification as postgres
from postgres.qualification import Withheld, require
from . import convert

VERSION = "1.2.2"
TIMELY = "5.0.2"
DRIVER = "3.3.6"
START = datetime(2030, 1, 15, 17, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
METRICS = ("demand_kw", "deliverable_upper_kw", "shortfall_lower_kw")
EXPECTED = {"constrained": (32000, 30000, 2000), "headroom": (32000, 32000, 0),
            "low-supply": (32000, 20000, 12000)}


def files():
    """Verify the direction, units and interval independently of the reader."""
    result = {}
    for case, values in EXPECTED.items():
        report = study.calculate(study.defaults(case))
        require(report["snapshot"]["duration_minutes"] == 60, "wrong-interval")
        for metric, value in zip(METRICS, values):
            data = convert("flexmeasures", study.encoded(report), metric)
            expected = f"event_start,event_value\r\n2030-01-15T17:00:00Z,{value}\r\n"
            require(data == expected.encode("ascii"), "changed-export")
            result[case, metric] = data
    return result


def provision(connect):
    """Create an independent database in the ephemeral server."""
    with connect("owner") as c:
        require(c.info.server_version == 170012, "wrong-server")
        require(c.execute("SHOW listen_addresses").fetchone() == ("",), "tcp-listener")
        require(c.execute("SELECT inet_server_addr(), inet_client_addr()").fetchone()
                == (None, None), "unix-socket-required")
        socket_dir = c.info.host
        require(socket_dir.startswith("/tmp/mog-db-"), "private-socket-required")
        c.execute("CREATE ROLE mog_flex LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
        c.execute("CREATE DATABASE mog_flex OWNER mog_flex")
    return socket_dir


def application(socket_dir):
    # Register only the database and the native CLI. No web server or job queue.
    from flask import Flask
    from sqlalchemy import URL
    from flexmeasures.data import db, ma
    from flexmeasures.data.config import configure_db_for
    from flexmeasures.utils.config_defaults import Config

    app = Flask("flexmeasures")
    app.config.from_object(Config)
    app.config.update(FLEXMEASURES_TIMEZONE="UTC", SQLALCHEMY_DATABASE_URI=URL.create(
        "postgresql+psycopg", username="mog_flex", database="mog_flex",
        query={"host": socket_dir, "connect_timeout": "3",
               "passfile": str(Path(socket_dir) / "empty-passfile")}))
    configure_db_for(app)
    ma.init_app(app)
    return app, db


def ingest(app, db, data, directory):
    from flexmeasures import Asset, AssetType, Sensor, Source
    from flexmeasures.cli.data_add import add_beliefs

    db.create_all()
    asset = Asset(name="Harbor synthetic", generic_asset_type=AssetType(name="Study"))
    sensors = {m: Sensor(name=m, generic_asset=asset, unit="kW", timezone="UTC",
                         event_resolution=HOUR) for m in METRICS}
    sources = {case: Source(name="MOG " + case, type="CLI script") for case in EXPECTED}
    db.session.add_all([*sensors.values(), *sources.values()])
    db.session.commit()
    sensor_ids = {m: s.id for m, s in sensors.items()}
    source_ids = {case: s.id for case, s in sources.items()}
    runner = app.test_cli_runner()
    for (case, metric), raw in data.items():
        path = directory / f"{case}-{metric}.csv"
        path.write_bytes(raw)
        args = [str(path), "--sensor", str(sensor_ids[metric]), "--source", str(source_ids[case]),
                "--unit", "kW", "--horizon", "0", "--cp", "0.5"]
        if (case, metric) == ("constrained", "demand_kw"):
            # Its default resampler cannot infer frequency from a single record.
            failed = runner.invoke(add_beliefs, args)
            require(isinstance(failed.exception, NotImplementedError)
                    and "without a discernible frequency" in str(failed.exception),
                    "resampling-control")
            db.session.remove()
            require(db.session.execute(db.text("SELECT count(*) FROM timed_belief")).scalar_one()
                    == 0, "unexpected-insert")
        result = runner.invoke(add_beliefs, [*args, "--do-not-resample"], catch_exceptions=False)
        # This CLI can report a database error while returning exit code zero.
        require(result.exit_code == 0 and "Successfully created beliefs" in result.output,
                "native-import-failed")
        db.session.remove()
    return sensor_ids, source_ids


def readback(db, sensor_ids, source_ids, data):
    from flexmeasures import Sensor

    # Independently check the persisted values, metadata and trigger-populated pairs.
    with db.engine.connect() as c:
        require(c.exec_driver_sql("SELECT current_user, inet_server_addr(), inet_client_addr()").one()
                == ("mog_flex", None, None), "wrong-connection")
        rows = c.exec_driver_sql(
            "SELECT sensor_id, source_id, event_start, event_value, belief_horizon, "
            "cumulative_probability FROM timed_belief").all()
        expected = {(sensor_ids[m], source_ids[case], START, value, timedelta(0), 0.5)
                    for case, values in EXPECTED.items() for m, value in zip(METRICS, values)}
        require(len(rows) == len(data) and set(rows) == expected, "wrong-persisted-rows")
        pairs = c.exec_driver_sql("SELECT sensor_id, source_id FROM sensor_data_source").all()
        require(set(pairs) == {row[:2] for row in expected}, "wrong-sensor-sources")

    for (case, metric), raw in data.items():
        sensor = db.session.get(Sensor, sensor_ids[metric])
        require((sensor.name, sensor.unit, sensor.timezone, sensor.event_resolution)
                == (metric, "kW", "UTC", HOUR), "wrong-sensor")
        frame = sensor.search_beliefs(source=source_ids[case], most_recent_beliefs_only=False,
                                      use_latest_version_per_event=False)
        require(len(frame) == 1 and frame.event_resolution == HOUR, "wrong-frame")
        record = frame.reset_index().iloc[0]
        require(record["event_start"] == START and record["source"].id == source_ids[case]
                and record["source"].name == "MOG " + case, "wrong-identity")
        value = float(record["event_value"])
        require(value.is_integer(), "unexpected-fraction")
        timestamp = record["event_start"].isoformat().replace("+00:00", "Z")
        rebuilt = f"event_start,event_value\r\n{timestamp},{int(value)}\r\n"
        require(rebuilt.encode("ascii") == raw, "csv-roundtrip")


def exercise(connect, restart):
    """Run only inside the disposable lab's own PostgreSQL lifecycle."""
    data = files()
    app, db = application(provision(connect))
    with app.app_context():
        try:
            with TemporaryDirectory(dir="/tmp", prefix="mog-csv-") as work:
                ids = ingest(app, db, data, Path(work))
            db.session.remove()
            db.engine.dispose()
            restart()
            readback(db, *ids, data)
        finally:
            db.session.remove()
            db.engine.dispose()
    return {"flexmeasures": VERSION, "timely_beliefs": TIMELY, "sensor_count": len(METRICS),
            "source_count": len(EXPECTED), "records": len(data), "unit": "kW",
            "event_resolution_minutes": 60, "timezone": "UTC", "cases": list(EXPECTED),
            "default_resample_refused": True, "csv_roundtrip_after_restart": True,
            "unix_socket_only": True}


def qualify():
    require(version("flexmeasures") == VERSION and version("timely-beliefs") == TIMELY
            and version("psycopg-binary") == DRIVER, "unsupported-flexmeasures-stack")
    # Keep any dependency output separate from the single JSON result.
    with redirect_stdout(sys.stderr):
        checks = postgres.disposable(exercise, DRIVER)
    return {"status": "matched", "mode": "synthetic", "native_import_verified": True,
            "operational_authority": False, "postgresql": postgres.VERSION, "driver": DRIVER,
            "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-disposable-lab", action="store_true", required=True,
                        help="initialize a fresh, local-only server in a disconnected guest")
    parser.parse_args()
    try:
        result = qualify()
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Withheld) else type(exc).__name__
        print(json.dumps({"status": "withheld", "native_import_verified": False, "reason": reason}))
        return 2
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
