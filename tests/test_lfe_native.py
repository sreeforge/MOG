"""Check the extra platform input, curve normalization and independent cross-project references."""
from copy import deepcopy
from pathlib import Path
import stat
import tarfile
import tempfile
import unittest
import zipfile

from lfe import catalog, compose, inventory, layers, reference, study, supply
from lfe.checks import dynawo

HEADER = "time;SynchronousGenerator_generator_UPu;SynchronousGenerator_generator_efdPu;\n"


class SolverReferences(unittest.TestCase):
    def test_powsybl_small_reactive_demand_at_high_active_load(self):
        import math
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        from electrical.radial import reference_for
        from lfe.checks import powsybl

        args = (3600, 1, 100, 800, 8)
        ref = reference_for(powsybl.feeder(*args))
        line = SimpleNamespace(p1=(ref["load_w"] + ref["line_loss_w"]) / 1e6,
                               p2=-3.6, q2=-.001, i1=ref["current_a"])
        pp = Mock()
        net = pp.network.create_empty.return_value
        net.get_lines.return_value.loc = {"line": line}
        net.get_buses.return_value.set_index.return_value.loc = {
            ("Sending", "v_mag"): ref["sending_v"] / 1000,
            ("Receiving", "v_mag"): ref["receiving_v"] / 1000,
        }
        pp.loadflow.run_ac.return_value = [SimpleNamespace(status=SimpleNamespace(name="CONVERGED"))]
        with patch.dict(sys.modules, {"pypowsybl": pp}):
            result = powsybl.study(*args)
            options = pp.loadflow.Parameters.call_args.kwargs["provider_parameters"]
            tolerance = float(options["newtonRaphsonConvEpsPerEq"])
            self.assertGreater(tolerance, 0)
            self.assertLess(math.sqrt(6) * tolerance * 1e8, .0001)
            self.assertEqual(result["load_var"], 1000.)
            self.assertEqual(result["line_loss_w"], 20831.992)
            # A successful solver status alone cannot validate a small demand.
            line.q2 = -999.9993 / 1e6
            with self.assertRaisesRegex(ValueError, "load_var"):
                powsybl.study(*args)

    def test_pyvolt_loss_residual_preserves_phasor_and_rejects_large_corrections(self):
        from lfe.checks.sogno import refine_voltage

        load = complex(2359000, 1668000)
        z = complex(.626, .315)
        angle = complex(.8, -.6)
        expected = 15873.859761281137 * angle
        slack = expected + z * (load / expected).conjugate()
        measured = expected + 1e-8 * angle

        def loss(v):
            return round(.506 * abs(load)**2 / v**2, 3)

        self.assertEqual(loss(abs(measured)), 16761.825)
        voltage = refine_voltage(slack, measured, load, z)
        self.assertAlmostEqual(voltage, abs(expected), places=9)
        self.assertEqual(loss(voltage), 16761.826)
        with self.assertRaisesRegex(ValueError, "voltage-residual"):
            refine_voltage(slack, measured + .001, load, z)
        with self.assertRaisesRegex(ValueError, "series-voltage"):
            refine_voltage(slack, 0j, load, z)

    def test_shunt_free_loss_uses_native_voltage_and_checks_both_power_estimates(self):
        from electrical.radial import reference_for
        from lfe.checks.feeder import feeder, series_loss

        # Both terminal power subtraction and current rounding can cross a
        # milliwatt boundary even when the measured voltage is accurate.
        for args, rounded in [((5, 1, 100, 100, 20), .007),
                              ((214, 234, 571, 363, 15), 255.794),
                              ((704, 974, 234, 400, 11), 2830.395),
                              ((2359, 1668, 506, 155, 16), 16761.826)]:
            ref = reference_for(feeder(*args))
            v, p, q = ref["receiving_v"], ref["load_w"], ref["load_var"]
            amps, loss = ref["current_a"], ref["line_loss_w"]
            data = (v, p, q, args[2] / 1000)
            self.assertEqual(round(loss - 2e-7, 3), round(rounded - .001, 3))
            measured = series_loss(*data, amps, loss - 2e-7)
            self.assertEqual(round(measured, 3), rounded)
            with self.assertRaisesRegex(ValueError, "line-power-balance"):
                series_loss(*data, amps, loss + .001)
            with self.assertRaisesRegex(ValueError, "line-power-balance"):
                series_loss(*data, amps + .1, loss)
            with self.assertRaisesRegex(ValueError, "series-measurement"):
                series_loss(0., *data[1:], amps, loss)

    def test_gridfm_small_complex_drop_retains_the_injection_loss(self):
        from electrical.radial import reference_for
        from lfe.checks.feeder import feeder
        from lfe.checks.opengridfm import branch_power

        ref = reference_for(feeder(4, 3, 104, 100, 20))
        v = ref["receiving_v"] / 20000
        z = complex(104, 100) / 400000
        drop = z * complex(4, -3) / (1000 * v)
        measured = dict(ref, injection_w=ref["injection_w"] - 2e-7)
        self.assertEqual(round(measured["injection_w"], 3), 4000.006)
        result = branch_power(v, drop, 1 / z, measured)
        self.assertEqual(round(result["injection_w"], 3), 4000.007)
        self.assertEqual(round(result["line_loss_w"], 3), .007)
        for name in result:
            with self.subTest(field=name), self.assertRaisesRegex(ValueError, "branch-power-balance"):
                branch_power(v, drop, 1 / z, dict(measured, **{name: measured[name] + .001}))
        with self.assertRaisesRegex(ValueError, "branch-power-balance"):
            branch_power(v, drop, 1 / z.conjugate(), measured)

    def test_grid_vantage_is_a_forest_with_the_same_vertices_after_separation(self):
        name = "grid-vantage"
        row, lock = catalog.recipe(name)
        self.assertEqual(row["repository"], "grid-vantage/omf")
        targets = {v["target"] for v in lock["inputs"].values() if v.get("format") == "file"}
        self.assertEqual(targets, {"omf/feeder.py", "omf/License-GPLv2.txt", "omf/Copyright and Trademark.txt"})
        doc = study.template([name])
        for n in range(3, 21):
            for split in range(1, n):
                doc["parameters"].update(path_vertices=n, separation_after=split)
                data = reference.answer(study.task(doc, name))
                self.assertEqual(data["remaining_lines"], n - 2)
                self.assertEqual(data["original_lines"], n - 1)
                self.assertEqual(data["phases"], 3)
                self.assertEqual(data["connected"][0], sum(data["separated"], []))
                self.assertEqual(list(map(len, data["separated"])), [split, n - split])
                self.assertTrue(data["directed_agreement"])

    def test_linked_rebates_and_cancelled_test_events(self):
        from lfe.checks.node_collective import tables
        doc = study.template(["node-collective", "openleadr"])
        for count in (1, 3, 20):
            doc["parameters"]["incentive_count"] = count
            result = reference.answer(study.task(doc, "node-collective"))
            self.assertEqual(result["required_tables"], 5)
            rows = tables(count)
            self.assertEqual(len(rows), 5)
            for table in ("authorities", "programs", "incentives", "geographies", "amounts"):
                expected = 1 if table == "authorities" else count
                self.assertEqual(result[table], expected)
                self.assertEqual(len(rows[table + ".csv"]), expected)
            self.assertEqual(rows["amounts.csv"][0]["value"], "250,250")
            self.assertEqual(rows["programs.csv"][0]["name"], "Storage, example 0")
        for limit in range(1, 11):
            doc["parameters"]["reply_limit"] = limit
            result = reference.answer(study.task(doc, "openleadr"))
            self.assertEqual(result["reply_limit"], limit)
            self.assertEqual(result["status"], "cancelled")
            self.assertEqual(result["opted"], "optOut")
            self.assertEqual(result["remaining"], 0)
            self.assertTrue(result["stale_response_refused"])

    def test_extra_releases_do_not_cross_platforms(self):
        for name, key in (("dynawo", "dynawo-minimal-1.8.0"), ("covxtreme", "deb-libquadmath0")):
            _, lock = catalog.recipe(name)
            digest = lock["inputs"][key]["sha256"]
            for arch in catalog.PYTHON:
                include = arch == "amd64"
                self.assertEqual(digest in supply.inputs([name], arch), include)
                bill = inventory.inventory([name], arch)
                refs = {obj["bom-ref"] for obj in bill["components"]}
                worker = next(dep for dep in bill["dependencies"] if dep["ref"] == "worker:" + name)
                self.assertEqual("input:" + digest in refs, include)
                self.assertEqual("input:" + digest in worker["dependsOn"], include)
            altered = deepcopy(lock)
            altered["inputs"][key]["architecture"] = "amd46"
            with self.assertRaises(ValueError):
                layers.artifacts(altered, "arm64")

    def test_pack_selected_libraries_as_regular_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, layer = Path(tmp) / "fixture", Path(tmp) / "example.tar.gz"
            with zipfile.ZipFile(source, "w") as archive:
                lib = zipfile.ZipInfo("dynawo/lib/model.so.1")
                lib.external_attr = (stat.S_IFREG | 0o644) << 16
                alias = zipfile.ZipInfo("dynawo/lib/model.so")
                alias.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(lib, b"model")
                archive.writestr(alias, b"model.so.1")
                archive.writestr("dynawo/examples/unused", b"example")
            with layers.layer(layer, "amd64") as output:
                output.dynawo(source)
            with tarfile.open(layer) as archive:
                self.assertEqual(len(archive.getmembers()), 2)
                for member in archive.getmembers():
                    self.assertTrue(member.isfile())
                    self.assertEqual(archive.extractfile(member).read(), b"model")
            for i, target in enumerate((b"../bin/other", b"/other", b"model.so")):
                with zipfile.ZipFile(source, "w") as archive:
                    archive.writestr(alias, target)
                with layers.layer(Path(tmp) / str(i), "amd64") as output:
                    with self.assertRaises(ValueError):
                        output.dynawo(source)

    def test_curve_preserves_step_time_and_rejects_conflicting_samples(self):
        rows = [f"{i / 1000};1.0;1.0;\n" for i in range(326)] + ["2.0;1.1;1.2;\n"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "series.csv"

            def write(samples):
                path.write_text(HEADER + "".join(samples))
                return dynawo.trace(path)

            baseline = write(rows)
            self.assertEqual(write(rows[:100] + rows[100:101] + rows[100:]), baseline)
            for samples in (rows[:-1], rows[:100] + ["0.1;1.01;1.0;\n"] + rows[100:],
                            rows[:10] + rows[10:11] + rows[10:], ["0;NaN;1;\n"] + rows[1:]):
                with self.assertRaises(ValueError):
                    write(samples)

    def test_cim_import_and_all_ac_solvers_feed_same_comparisons(self):
        keys = [*compose.AC, "sogno", "trolie"]
        for variant in (False, True):
            selection = study.template(keys, alternate=variant)
            values = {k: reference.answer(study.task(selection, k)) for k in keys}
            computed = compose.compare(values)
            self.assertEqual(computed["comparisons"]["balanced-feeder"], sorted([*compose.AC, "sogno"]))
            sogno = compose.compare({k: values[k] for k in ("sogno", "trolie")})
            self.assertEqual(sogno["derived"], computed["derived"])
            values["sogno"]["flow"]["current_a"] += .001
            with self.assertRaises(ValueError):
                compose.compare(values)

    def test_service_values_track_each_parameter(self):
        for variant in (False, True):
            doc = study.template(["citrineos", "operatorfabric", "openleadr"], alternate=variant)
            params = doc["parameters"]
            meter, reminders, events = [reference.answer(study.task(doc, k))
                                        for k in ("citrineos", "operatorfabric", "openleadr")]
            self.assertEqual(meter["constant_hour_kwh"], params["charge_ma"] * 240 / 1e6)
            self.assertEqual(reminders["reminder_offset_s"][1], 2 * params["reminder_interval_s"] - 30)
            self.assertEqual(reminders["remaining_after_delete"], 0)
            self.assertEqual(events["reply_limit"], params["reply_limit"])
            self.assertEqual(events["response_code"], 200)
