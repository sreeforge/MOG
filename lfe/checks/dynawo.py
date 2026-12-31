"""Convert deterministic curves between Dynawo's HDF5 and XML exchange formats."""
import csv
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from lfe.worker import ASSETS, architecture, check


def run():
    return study(10, 50, 100000)


def study(nominal_kv, frequency_hz, dip_mv):
    import curvesUtils
    import h5py
    from lxml import etree

    volts, hz = 1000. * nominal_kv, float(frequency_hz)
    source = {"V": [volts, volts - dip_mv / 1000, volts], "f": [hz, hz - .1, hz]}
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "curves.h5")
        with h5py.File(path, "w") as output:
            output["time"] = [0., 1., 2.]
            output["curve_names"] = [b"V", b"f"]
            output["data"] = list(zip(source["V"], source["f"], strict=True))
        times, names, values = curvesUtils.readHdf5Curves(path)
        check(values == source, "transposition")
        with h5py.File(path, "r+") as output:
            del output["time"]
        try:
            curvesUtils.readHdf5Curves(path)
        except ValueError:
            pass
        else:
            raise ValueError("time-axis-required")
    ns = "{http://www.rte-france.com/dynawo}"
    root = etree.Element(ns + "curvesOutput")
    for name in names:
        row = etree.SubElement(root, ns + "curve", model="Synthetic", variable=name)
        for t, v in zip(times, values[name], strict=True):
            etree.SubElement(row, ns + "point", time=str(t), value=str(v))
    parser = etree.XMLParser(no_network=True, load_dtd=False, resolve_entities=False)
    schema = etree.XMLSchema(etree.parse(str(ASSETS / "data/curves.xsd"), parser))
    schema.assertValid(root)
    return dict(seconds=times, voltage_v=values["V"], frequency_hz=values["f"],
                missing_time_refused=True, benchmark=benchmark())


def trace(path):
    with path.open(encoding="ascii", newline="") as file:
        reader = csv.reader(file, delimiter=";")
        check(next(reader) == ["time", "SynchronousGenerator_generator_UPu",
                               "SynchronousGenerator_generator_efdPu", ""], "curve-columns")
        points = []
        for row in reader:
            check(len(row) == 4 and row[3] == "" and len(points) < 512, "curve-width")
            point = tuple(map(float, row[:3]))
            check(all(map(math.isfinite, point)), "non-finite-curve")
            # The upstream reference repeats the identical value at the step time.
            if points and point == points[-1] and point[0] == .1:
                continue
            check(not points or point[0] > points[-1][0], "curve-order")
            points.append(point)
    check(len(points) == 327 and points[0][0] == 0. and points[-1][0] == 2., "curve-domain")
    return points


def benchmark():
    reference = trace(ASSETS / "data/benchmark.csv")
    if architecture() == "amd64":
        # The upstream minimal Linux release contains an x86-64 executable.
        root = ASSETS / "dynawo"
        source = root / "examples/DynaSwing/ENTSOE/TestCase1"
        env = dict(os.environ, LD_LIBRARY_PATH=str(root / "lib"), DYNAWO_INSTALL_DIR=str(root),
                   DYNAWO_DDB_DIR=str(root / "ddb") + "/", DYNAWO_RESOURCES_DIR=str(root / "share") + "/",
                   DYNAWO_DICTIONARIES="dictionaries_mapping", DYNAWO_LOCALE="en_GB",
                   DYNAWO_USE_XSD_VALIDATION="false", DYNAWO_XSD_DIR=str(root / "share/xsd") + "/",
                   DYNAWO_LIBIIDM_EXTENSIONS=str(root / "lib"),
                   IIDM_XML_XSD_PATH=str(root / "share/iidm/xsd") + "/",
                   DYNAWO_SCRIPTS_DIR=str(root / "sbin") + "/")
        with tempfile.TemporaryDirectory() as case:
            for extension in ("jobs", "dyd", "par", "crv"):
                shutil.copyfile(source / ("TestCase1." + extension), Path(case) / ("TestCase1." + extension))
            subprocess.run([root / "bin/dynawo-1.8.0", "TestCase1.jobs"], env=env, cwd=case,
                           check=True, timeout=60, stdin=subprocess.DEVNULL)
            measured = trace(Path(case) / "outputsTestCase1/curves/curves.csv")
            check(measured == reference, "ida-reference")
    return dict(points=len(reference), seconds=reference[-1][0], peak_voltage_pu=max(p[1] for p in reference),
                final_voltage_pu=reference[-1][1], final_excitation_pu=reference[-1][2])
