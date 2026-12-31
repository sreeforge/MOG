"""Measure the reference filter's amplitude response using two generated sine waves."""
import json
import subprocess

from lfe.checks.debian import TRIPLET, USR, toolchain
from lfe.worker import ASSETS, ROOT, SCRATCH, check


def run():
    result = study(50)
    return dict(sample_hz=result["sample_hz"], gain_50_hz=result["notch_gain"],
                gain_150_hz=result["harmonic_gain"])


def study(frequency_hz):
    env, common = toolchain()
    exe = SCRATCH / "measure"
    source = ASSETS / "src"
    subprocess.run([USR / f"bin/{TRIPLET}-gcc-12", *common, "-I" + str(source),
                    source / "notch_filter.c", ROOT / "lfe/checks/filter.c", "-lm", "-o", exe],
                   env=env, check=True, timeout=30)
    raw = subprocess.check_output([exe, str(frequency_hz)], env=env, timeout=10)
    reject, passed = json.loads(raw)
    check(0 <= reject < .001 and .98 < passed < 1.02, "frequency-response")
    return dict(sample_hz=1000, notch_hz=frequency_hz, third_harmonic_hz=3 * frequency_hz,
                notch_gain=round(reject, 6), harmonic_gain=round(passed, 6))
