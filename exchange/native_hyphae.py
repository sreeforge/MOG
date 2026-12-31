"""Opt-in, one-process qualification of the Hyphae APIS emulator core.

Run only in a disposable, disconnected Linux guest with a private writable /tmp.
Use a pre-reviewed source tree. No service, field data or equipment is involved.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import tempfile

from capacity.study import Invalid, digest, encoded
from . import convert

REVISION = "1d1c3991cc9a82eda6b15dd70f2294553ca7b7e0"
PACKAGES = {"numpy": "2.4.2", "requests": "2.32.5"}
# Only these files from hyphae/apis-emulator enter the test workspace.
FILES = {
    "analyser.py": "daff1cd4615fda49f4a39c4efa1efc9a5a26f4bc99d06bd9d63819f4b703cd0d",
    "config.py": "0d54a528938ee1f6c9cbdbb66c1269f0600c5a4ee46d9433a2d047fd503d8d70",
    "core.py": "2e0e9b16b868cf09046aa242f57f6c8d788ee8851f1ea63768f77a367d08e936",
    "global_var.py": "9a190d9cf11b2dc1e291c1c91df6ad02d9fd61be72545cc344b7d8f20ea60abc",
    "inputData.py": "0a5856bda3187301a045a30717f7612ca43442157ec14f19db5ad8b0a469fdc3",
    "jsontmp/standard.json": "65dbe2f97bd74b8203ceee4c78ac99fe5a0527abcf49b5478fa0e80c52dbec00",
    "jsontmp/fakeResponse.json": "d95cc8338236832d7ed133593d53f9caadf8a91b6a8e2c8d4580254af3df28a4",
}
UNITS = ("E001", "E002")
STEP = 900
TICKS = 8


class Withheld(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Withheld(reason)


def stage(source, work):
    """Verify all bytes before importing anything from the source tree."""
    for name, pin in FILES.items():
        path = source / name
        require(path.resolve() == path and path.is_file() and path.stat().st_size < 65536,
                "missing-source")
        raw = path.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == pin, "source-mismatch")
        target = work / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(raw)


def sample(work):
    """Two invented days in the emulator's rectangular Sample CSV layout."""
    folder = work / "data/input/Sample"
    folder.mkdir(parents=True)
    # Hourly load in kW at zero-based columns 6, 8, ..., 52. ID at column 1.
    rows = [",".join("field" + str(i) for i in range(53))]
    for unit, load in enumerate(((0.2, 0.4, 0.6), (0.5, 0.3, 0.1)), start=1):
        row = [0] * 53
        row[1] = unit
        row[6:11:2] = load
        rows.extend([",".join(map(str, row))] * 2)
    (folder / "sample_load_data.csv").write_text("\n".join(rows) + "\n", encoding="ascii")
    # The upstream Sample profile assigns the same PV input, in watts, to each unit.
    solar = [100, 700, 1300] + [0] * 21
    (folder / "sample_solar_data.csv").write_text((",".join(map(str, solar)) + "\n") * 2,
                                                   encoding="ascii")


@contextmanager
def workspace(source):
    modules = [name[:-3] for name in FILES if name.endswith(".py")]
    require(not any(name in sys.modules for name in modules), "module-collision")
    with tempfile.TemporaryDirectory(prefix="mog-hyphae-", dir="/tmp") as folder:
        work = Path(folder)
        stage(source.resolve(), work)
        sample(work)
        previous = Path.cwd()
        try:
            os.chdir(work)
            sys.path.insert(0, folder)
            yield work
        finally:
            sys.path.remove(folder)
            os.chdir(previous)
            for name in modules:
                sys.modules.pop(name, None)


def snapshot(raw):
    report = json.loads(convert("hyphae-emulator", raw))
    data = report["snapshot"]
    require(report["mode"] == "synthetic" and report["freshness"] == "unknown"
            and report["native_import_verified"] is False and report["telemetry"] is False
            and report["operational_authority"] is False and data["utc_offset"] is None
            and report["snapshot_sha256"] == digest(data), "snapshot-contract")
    return data


def check_step(data, tick, charge):
    """Independent reference for this fixed, two-unit synthetic case only."""
    label = (datetime(2020, 1, 1) + timedelta(seconds=STEP * (tick + 1))).strftime("%Y/%m/%d-%H:%M:%S")
    pv = 100 + 150 * tick
    demand = (200 + 50 * tick, 500 - 50 * tick)
    require(data["local_time"] == label and data["unit_count"] == len(data["units"]) == 2,
            "time-or-count")
    for i, row in enumerate(data["units"]):
        # Fixed no-transfer losses are 151 W plus 14% of load. With 4800 Wh
        # capacity, 192 W sustained for a quarter hour changes charge by 1%.
        power = pv - 151 - Decimal("1.14") * demand[i]
        charge[i] = round(charge[i] + power / 192, 2)
        require(row == {"id": UNITS[i], "demand_w": demand[i], "pv_w": pv,
                        "rsoc_percent": float(charge[i])}, "native-unit-mismatch")
    require(data["demand_w"] == 700 and data["pv_w"] == 2 * pv
            and data["demand_minus_pv_w"] == 700 - 2 * pv
            and data["min_rsoc_percent"] == float(min(charge))
            and data["max_rsoc_percent"] == float(max(charge)), "native-total-mismatch")


def negative_controls(raw, previous):
    check_step(snapshot(raw), TICKS - 1, previous.copy())
    for reason in ("mixed-local-time", "unit-mismatch", "invalid-reading"):
        bad = json.loads(raw)
        unit = bad[UNITS[1]]
        if reason == "mixed-local-time":
            unit["time"] = "2020/01/01-01:00:00"
        elif reason == "unit-mismatch":
            unit["oesunit"]["id"] = "other"
        else:
            del unit["emu"]["rsoc"]
        try:
            snapshot(encoded(bad))
        except Invalid as exc:
            require(str(exc) == reason, "unexpected-rejection")
        else:
            raise Withheld("bad-record-accepted")
    altered = snapshot(raw)
    altered["units"][0]["rsoc_percent"] += 1
    try:
        check_step(altered, TICKS - 1, previous.copy())
    except Withheld as exc:
        require(str(exc) == "native-unit-mismatch", "unexpected-comparison")
    else:
        raise Withheld("bad-charge-accepted")


def check_series(samples, snapshots, cumulative):
    run = {"start_local": "2020/01/01-00:00:00", "end_local": "2020/01/01-02:00:00",
           "step_seconds": STEP, "samples": samples}
    report = json.loads(convert("hyphae-series", encoded(run)))
    series = report["series"]
    require(report["revision"] == "mog.emulator-series/v1" and report["mode"] == "synthetic"
            and report["freshness"] == "unknown" and report["telemetry"] is False
            and report["native_import_verified"] is False and report["operational_authority"] is False
            and series["utc_offset"] is None and series["sample_count"] == TICKS
            and series["unit_count"] == len(UNITS) and series["step_seconds"] == STEP
            and series["start_local"] == run["start_local"] and series["end_local"] == run["end_local"]
            and report["series_sha256"] == digest(series)
            and series["snapshots_sha256"] == digest(snapshots), "series-mismatch")
    require([(row["id"], row["final_rsoc_percent"]) for row in series["units"]] ==
            [(row["id"], row["rsoc_percent"]) for row in snapshots[-1]["units"]],
            "final-unit-mismatch")
    require(series["pv_wh"] == cumulative["pv"] == 2500
            and series["demand_wh"] == cumulative["demand"] == 1400
            and [row["demand_wh"] for row in series["units"]] == [750, 650]
            and [row["pv_wh"] for row in series["units"]] == [1250, 1250],
            "native-energy-mismatch")
    try:
        convert("hyphae-series", encoded(dict(run, samples=samples[:-1])))
    except Invalid as exc:
        require(str(exc) == "incomplete-series", "unexpected-rejection")
    else:
        raise Withheld("truncated-series-accepted")
    return series


def exercise(work, *, intervals=None):
    import analyser
    import config
    import core
    import global_var as gl
    import inputData

    for module in (analyser, config, core, gl, inputData):
        require(Path(module.__file__).resolve() == work / (module.__name__ + ".py"), "module-path")
    require(config.saveIndividualToDB is False, "unexpected-output")
    config.saveIndividualToCSV = config.saveToSummaryToCSV = False
    fixture = snapshot((work / "jsontmp/fakeResponse.json").read_bytes())
    require((fixture["unit_count"], fixture["demand_w"], fixture["pv_w"],
             fixture["min_rsoc_percent"], fixture["max_rsoc_percent"]) == (6, 3596, 0, 26, 95),
            "upstream-sample")
    gl.inData = inputData.inputDataManager("Sample")
    gl.acc = STEP
    for uid in UNITS:
        unit = json.loads((work / "jsontmp/standard.json").read_bytes())
        unit["oesunit"] = {"id": uid, "display": gl.displayNames[uid]}
        gl.oesunits[uid] = unit
        gl.is_ACCharging[uid] = gl.is_bypassMode[uid] = False
        gl.acloss[uid] = gl.dcloss[uid] = gl.wasted[uid] = 0
    gl.analyserObject = analyser.analyserClass()
    charge = [Decimal("50"), Decimal("50")]
    snapshots = []
    samples = []
    for tick in range(TICKS):
        # Follow the finite steps of updatePowerFlow without its background loop.
        require(gl.inData.pvcUpdate() and gl.inData.demandUpdate(), "unexpected-end")
        core.stateUpdate()
        core.lossesAndBatteryFlow(accumulateLosses=True)
        core.timeUpdate()
        core.rsocUpdate()
        core.analysis()
        raw = encoded(gl.oesunits)
        samples.append(json.loads(raw))
        data = snapshot(raw)
        previous = charge.copy()
        check_step(data, tick, charge)
        snapshots.append(data)
    series = check_series(samples, snapshots, gl.analyserObject.cumul)
    negative_controls(raw, previous)
    if intervals is not None:
        require(type(intervals) is int and 1 <= intervals <= TICKS, "invalid-interval-count")
        prefix = {"start_local": series["start_local"], "end_local": snapshots[intervals - 1]["local_time"],
                  "step_seconds": STEP, "samples": samples[:intervals]}
        selected = json.loads(convert("hyphae-series", encoded(prefix)))["series"]
        require(selected["snapshots_sha256"] == digest(snapshots[:intervals]), "prefix-mismatch")
        return {"ticks": intervals, "step_seconds": STEP, "demand_wh": selected["demand_wh"],
                "pv_wh": selected["pv_wh"],
                "final_rsoc_percent": [row["final_rsoc_percent"] for row in selected["units"]]}
    return {"status": "matched", "mode": "synthetic", "emulator_revision": REVISION,
            "packages": PACKAGES, "native_emulator_tested": True, "operational_authority": False,
            "units": len(UNITS), "ticks": TICKS, "step_seconds": STEP, "fixture_units": 6,
            "demand_wh": series["demand_wh"], "pv_wh": series["pv_wh"],
            "final_rsoc_percent": [row["final_rsoc_percent"] for row in series["units"]],
            "snapshots_sha256": digest(snapshots), "negative_controls": 5}


def qualify(source, *, intervals=None):
    require(sys.platform == "linux" and os.geteuid() != 0, "non-root-linux-required")
    for name, version in PACKAGES.items():
        require(importlib.metadata.version(name) == version, "package-version")
    with workspace(source) as work:
        return exercise(work, intervals=intervals)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--emulator-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = qualify(args.emulator_dir)
    except Exception as exc:
        print(json.dumps({"status": "withheld", "native_emulator_tested": False,
                          "reason": str(exc) if isinstance(exc, Withheld) else type(exc).__name__}))
        return 2
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
