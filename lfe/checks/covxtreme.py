"""Run the project's MATLAB-language CDF function without changing its source."""
import json
import subprocess

from lfe.checks.debian import LIB, USR, prepare
from lfe.worker import ASSETS, check


def measure(peaks, thresholds):
    env = prepare(LIB / "blas", LIB / "lapack", LIB / "octave/7.3.0")
    env["OCTAVE_HOME"] = str(USR)
    expression = ("A = jsondecode(fgetl(stdin)); Z = A.peaks(:); X = A.thresholds(:)';"
                  "disp(jsonencode([CDFInterp1(Z,X);CDFInterp1(Z,X,[.1;.3;.8;1]);"
                  "CDFInterp1(Z(2),X)]));")
    result = subprocess.run([USR / "bin/octave-cli", "--no-init-file", "--no-history", "--quiet",
                             "--path", ASSETS / "data", "--eval", expression],
                            env=env, check=True, stdout=subprocess.PIPE, timeout=20,
                            input=(json.dumps(dict(peaks=peaks, thresholds=thresholds)) + "\n").encode())
    return json.loads(result.stdout)


def run():
    measured = measure([96, 112, 120, 145], [89, 96, 110, 120, 153])
    check(measured == [[0, .25, .25, .75, 1], [0, .1, .1, .8, 1], [0, 0, 0, 1, 1]], "cdf")
    return dict(threshold_a=[89, 96, 110, 120, 153], empirical=measured[0],
                weighted=measured[1], singleton=measured[2])


def study(peaks_a, limit_a):
    x = [limit_a - 1, limit_a, limit_a + 1]
    empirical, weighted, _ = measure(peaks_a, x)
    check(empirical == [sum(z <= v for z in peaks_a) / len(peaks_a) for v in x], "peak-cdf")
    return dict(threshold_a=x, empirical=empirical, weighted=weighted)
