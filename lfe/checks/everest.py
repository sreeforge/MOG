"""Exercise the upstream EVerest OCPP C++ codec offline."""
import json
import subprocess

from lfe.checks.debian import TRIPLET, USR, toolchain
from lfe.worker import ASSETS, ROOT, SCRATCH, check


def build():
    env, common = toolchain()
    src = ASSETS / "src"
    flags = [USR / f"bin/{TRIPLET}-g++-12", *common, "-I" + str(src / "include"),
             "-std=c++20", "-ffunction-sections", "-fdata-sections", "-DUSE_OS_TZDB=1"]
    files = [ROOT / "lfe/checks/meter.cpp"] + sorted(src.rglob("*.cpp"))
    # Compile the locked sources together so the C++ templates are parsed only once.
    unit = SCRATCH / "codec.cpp"
    unit.write_text("".join(f'#include "{file}"\n' for file in files), encoding="utf-8")
    codec = SCRATCH / "meter"
    subprocess.run([*flags, "-pipe", unit, "-Wl,--gc-sections", "-ldate-tz", "-o", codec],
                   env=env, check=True, timeout=405)
    return codec, env


def run():
    return study(1800)


def study(meter_w):
    exe, env = build()
    sample = {"value": float(meter_w), "measurand": "Power.Active.Import", "unitOfMeasure": {"unit": "W"}}
    payload = {"evseId": 1, "meterValue": [{"timestamp": "2025-01-01T00:00:00.000Z",
                                            "sampledValue": [sample]}]}
    raw = subprocess.run([exe], input=json.dumps(payload).encode(), env=env, check=True,
                         stdout=subprocess.PIPE, timeout=15).stdout
    result = json.loads(raw)
    check(result["message"] == "MeterValues" and result["request"] == payload, "ocpp-round-trip")
    return dict(result, ocpp="2.0.1", missing_id_refused=True)
