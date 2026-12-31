"""Test the study contract without fetching packages, running a solver or starting services."""
from copy import deepcopy
import importlib
import inspect
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lfe import assemble, catalog, compose, evidence, parameters, reference, routing, study
from lfe.catalog import decode, encode, select, sha
from tests.lfe_fixtures import fixed, observations


class SelectionTests(unittest.TestCase):
    def test_edge_examples_retain_identical_assumptions_for_every_project_subset(self):
        from lfe.__main__ import arguments, run
        for edge in ("low", "high"):
            doc = run(arguments().parse_args(["template", "all", "--edge", edge]), io.BytesIO())
            values = doc["parameters"]
            self.assertEqual(doc, assemble.edge_template(["all"], edge))
            for key in doc["projects"]:
                with self.subTest(edge=edge, project=key):
                    part = assemble.edge_template([key], edge)
                    self.assertEqual({k: values[k] for k in study.fields([key])}, part["parameters"])
                    self.assertEqual(study.task(part, key)["parameters"], study.task(doc, key)["parameters"])
            self.assertEqual(values["first_isp"], 1)
            self.assertEqual(values["isp_count"], 1 if edge == "low" else 96)
            self.assertEqual(sum(values["readings_kwh"]), 5 if edge == "low" else 3599)
            self.assertEqual(values["nominal_kv"], 8 if edge == "low" else 20)
            self.assertEqual(len(set(values["prices_eur_per_mwh"])), 6)
            self.assertEqual(len(set(values["peaks_a"])), 4)
            self.assertTrue(evidence.compose(["all"], observations(doc), study=doc)["comparisons"])
        with self.assertRaisesRegex(ValueError, "unknown-edge"):
            assemble.edge_template(["arras"], "middle")

    def test_directory_and_labs_are_distinct(self):
        directory = catalog.catalog()
        labs = catalog.catalog(labs=True)
        self.assertEqual(len(directory), 42)
        self.assertEqual(set(labs) - set(directory), {"hyphae-apis", "data-services"})
        self.assertEqual(set(parameters.PORTS), set(directory))
        self.assertEqual(set(select(["all"], labs=True)), set(directory))
        self.assertEqual(set(labs), set(decode((catalog.HERE / "expected.json").read_bytes())))
        self.assertEqual(set(labs), {p.stem for p in (catalog.HERE / "locks").glob("*.json")})
        self.assertEqual(len({row["url"] for row in directory.values()}), len(directory))

    def test_every_component_has_a_declared_entry_point(self):
        for key in catalog.catalog(labs=True):
            with self.subTest(key=key):
                row, lock = catalog.recipe(key)
                module = importlib.import_module("lfe.checks." + key.replace("-", "_"))
                paths = dict(catalog.code_files(key, lock))
                self.assertIn(Path(module.__file__).relative_to(catalog.ROOT).as_posix(), paths)
                self.assertTrue(callable(module.run))
                self.assertEqual(row["id"], catalog.identity(key)["project"])
                if row["scope"] == "service-lab":
                    self.assertFalse(hasattr(module, "study"))
                    continue
                self.assertEqual(tuple(inspect.signature(module.study).parameters), parameters.PORTS[key])
                self.assertTrue(row["url"].startswith("https://lfenergy.org/projects/"))

    def test_invalid_selections(self):
        for names in [None, [], {}, "arras", ["all", "arras"], ["arras", "arras"],
                      [""], ["ARRAS"], ["all", "all"], ["../../LICENSE"], [None],
                      ["data-services"], ["hyphae-apis"], [True]]:
            with self.subTest(names=names), self.assertRaises(ValueError):
                select(names)
        with self.assertRaises(ValueError):
            catalog.recipe("all")
        self.assertEqual(select(["trolie", "arras"]), ["arras", "trolie"])

    def test_reject_ambiguous_json_and_unbounded_streams(self):
        for raw in [b"{}", b'{"nested":{"a":0,"a":1}}', b"NaN", b"Infinity", b"1e999",
                    b"\xff", b"[[", b"{} []", b"[" * 1500 + b"]" * 1500]:
            with self.subTest(raw=raw[:22]), self.assertRaises(ValueError):
                decode(raw, 1 if raw == b"{}" else 4096)
        for data in (b"{}\n" * 129, b" " * evidence.MAX_RECEIPT + b"{}", b"noise\n", b"\n"):
            with self.assertRaises(ValueError):
                list(evidence.read_records(io.BytesIO(data)))

    def test_fixture_replay_covers_each_scope_and_checks_receipt_order(self):
        names = sorted(catalog.catalog(labs=True))
        records = fixed(names)
        report = evidence.compose(names, reversed(records))
        self.assertEqual(evidence.compose(names[::-1], records), report)
        self.assertEqual(len(report["comparisons"]), 15)
        self.assertEqual(report["comparisons"]["balanced-feeder"], sorted([*compose.AC, "sogno"]))
        self.assertEqual(report["comparisons"]["idle-feeder"], sorted(compose.AC))
        self.assertEqual(report["derived"]["current_margin_a"], 8.108)
        self.assertEqual(report["derived"]["forecast_rmse_kwh"], 21.21320344)
        self.assertEqual(report["derived"]["hourly_total_kwh"], 1800)
        self.assertIs(report["operational_authority"], False)
        self.assertEqual(evidence.compose(["arras"], fixed(["arras"]))["derived"], {})

    def test_fixtures_reject_mixed_receipts_even_with_a_new_digest(self):
        names = ["arras", "trolie"]
        rows = fixed(names)
        for bad in (rows[:1], rows * 2, rows + fixed(["sef"])):
            with self.assertRaises(ValueError):
                evidence.compose(names, bad)
        for change in ({"operational_authority": 0}, {"mode": "other"}, {"extra": 0},
                       {"result": {}}, {"recipe_sha256": "a" * 64}):
            row = dict(rows[0], **change)
            row.pop("record_sha256")
            with self.assertRaises(ValueError):
                evidence.verify(dict(row, record_sha256=sha(encode(row))))
        with self.assertRaises(ValueError):
            evidence.verify(dict(rows[0], record_sha256="b" * 64))


class StudyTests(unittest.TestCase):
    def test_all_selections_compile_without_network_or_upstream_dependencies(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            for name in select(["all"]):
                with self.subTest(name=name):
                    doc = study.template([name])
                    self.assertEqual(set(doc["parameters"]), set(study.describe([name])))
                    request = study.task(doc, name)
                    self.assertEqual(set(request["parameters"]), set(parameters.PORTS[name]))
                    self.assertEqual(parameters.read_task(name, encode(request)), request)
                    self.assertEqual(routing.collect([name], doc, observations(doc))["routes"], {})

    def test_full_study_composes_in_either_order(self):
        for alternate in (False, True):
            doc = study.template(["all"], alternate=alternate)
            rows = observations(doc)
            first = evidence.compose(["all"], rows, study=doc)
            self.assertEqual(first, evidence.compose(["all"], reversed(rows), study=doc))
            self.assertEqual(first["study_sha256"], sha(encode(doc)))
            self.assertEqual(len(first["records"]), 42)
            self.assertFalse(first["operational_authority"])
            self.assertEqual(first["routes"]["citylearn"]["power_kw"], "rtc-tools")
            self.assertEqual(first["routes"]["citrineos"]["meter_w"], "everest")
            self.assertEqual(first["routes"]["arras"]["energy_kwh"], "sogno")
            self.assertEqual(first["routes"]["smart-hems-benchmark"]["forecast_wh"], "openstef")
            self.assertEqual(first["derived"]["current_margin_a"], -23.373 if alternate else 8.108)
            self.assertEqual(first["derived"]["active_margin_kw"], -200 if alternate else 700)
            self.assertEqual(first["derived"]["reactive_margin_kvar"], -85 if alternate else 250)
            self.assertEqual(first["derived"]["hourly_total_kwh"], 2300 if alternate else 1800)
            self.assertEqual(len(first["comparisons"]), 14)
            digest = first.pop("comparison_sha256")
            self.assertEqual(digest, sha(encode(first)))

    def test_routing_uses_only_verified_upstream_values(self):
        doc = study.template(["cds-customer-data", "rtdip", "cds-power-systems-data", "arras"])
        doc["parameters"]["readings_kwh"] = [460, 400, 390, 450]
        stream = routing.Pipeline(doc)
        rows = {r["project"]: r for r in observations(doc)}
        for key in ("cds-customer-data", "rtdip", "cds-power-systems-data"):
            self.assertEqual(stream.next_task()["project"], key)
            stream.accept(rows[key])
        self.assertEqual(stream.next_task()["parameters"]["energy_kwh"], 1700)
        self.assertEqual(stream.ports["energy_kwh"]["source"], "cds-power-systems-data")
        with self.assertRaises(ValueError):
            stream.report()
        stream.ports["energy_kwh"]["value"] = 42
        with self.assertRaises(ValueError):
            stream.next_task()
        self.assertNotIn("arras", stream.records)

    def test_no_unrelated_parameters_or_ambient_authority(self):
        template = study.template(["rtdip", "openstef"])
        for change in ({"mode": "operational"}, {"projects": ["rtdip"]}, {"extra": True},
                       {"revision": "next"}, {"projects": template["projects"][::-1]}):
            with self.assertRaises(ValueError):
                study.check_study(dict(template, **change))
        request = study.task(template, "rtdip")
        self.assertNotIn("history_kwh", request["parameters"])
        with self.assertRaises(ValueError):
            parameters.read_task("rtdip", encode(dict(request, endpoint="synthetic.invalid")))
        with self.assertRaises(ValueError):
            study.task(template, "arras")
        with self.assertRaises(ValueError):
            study.check_study(template, ["rtdip"])
        with self.assertRaises(ValueError):
            parameters.read_task("openstef", encode(request))
        self.assertEqual(set(study.describe(["all"])), parameters.FIELDS.keys() - study.DERIVED.keys())

    def test_study_and_task_bounds(self):
        doc = study.template(["all"])
        for name, rule in parameters.FIELDS.items():
            for value in (True, 0.0, None, "4", rule.low - 1, rule.high + 1):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    rule.check([value] * rule.length if rule.length else value)
            if rule.length:
                with self.assertRaises(ValueError):
                    rule.check([rule.low] * (rule.length - 1))
        for edit in ({"charge_ma": 251}, {"prices_eur_per_mwh": [2]*6}, {"readings_kwh": [4]*4},
                     {"separation_after": 4}, {"frequency_hz": 55}, {"peaks_a": [1, 4, 3, 5]},
                     {"first_isp": 96}, {"active_limit_kw": 999}, {"extra": [1]}):
            with self.assertRaises(ValueError):
                study.check_study(dict(doc, parameters=dict(doc["parameters"], **edit)))
        for flow in ([8000] * 6, [1000] * 6, [-8000, 8000, 0, 0, 0, 0]):
            with self.assertRaises(ValueError):
                parameters.validate(dict(power_kw=flow), ["power_kw"], ["citylearn"])
        doc["parameters"].update(readings_kwh=[1, 2, 1, 1], active_limit_kw=1000)
        self.assertEqual(study.task(doc, "trolie")["parameters"]["active_limit_kw"], 1000)
        self.assertEqual(study.task(doc, "cupid")["parameters"]["energy_kwh"], 5)

    def test_cross_study_replay_and_forged_values(self):
        names = ["rtdip", "cds-customer-data"]
        doc = study.template(names)
        rows = observations(doc)
        other = study.template(names, alternate=True)
        for sequence in (rows[:1], rows * 2, fixed(names), observations(other)):
            with self.assertRaises(ValueError):
                evidence.compose(names, sequence, study=doc)
        for bad in (False, 0, 1800, 1799.0):
            row = deepcopy(rows[0])
            row["result"]["energy_kwh"] = bad
            row.pop("record_sha256")
            forged = dict(row, record_sha256=sha(encode(row)))
            with self.assertRaises(ValueError):
                evidence.compose(names, [forged, rows[1]], study=doc)
        with self.assertRaises(ValueError):
            compose.compare({"cds-customer-data": rows[0]["result"],
                             "rtdip": dict(rows[1]["result"], energy_kwh=1500)})
        with self.assertRaises(ValueError):
            routing.integer(1.5)

    def test_improved_domain_score_keeps_signed_drop_and_nonnegative_gap(self):
        doc = study.template(["ainetus"])
        doc["parameters"].update(reference_scores=[1, 2, 1], shifted_scores=[1000, 1000, 1000])
        result = reference.answer(study.task(doc, "ainetus"))
        self.assertEqual(result["relative"], 749.)
        self.assertEqual(result["drop"], -998.66666667)
        doc["parameters"].update(shifted_scores=[2, 1, 1])
        self.assertEqual(reference.answer(study.task(doc, "ainetus"))["relative"], 0.)

    def test_study_reader_has_a_byte_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "request.json"
            doc = study.template(["arras"])
            path.write_text(json.dumps(doc))
            self.assertEqual(study.read_study(path), doc)
            path.write_bytes(encode(doc) + b" " * parameters.MAX_STUDY)
            with self.assertRaises(ValueError):
                study.read_study(path)


if __name__ == "__main__":
    unittest.main()
