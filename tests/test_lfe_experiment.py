"""Combined experimental cases must retain all of their original inputs and receipts."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from lfe import evidence, experiment, feeder_chart, reference, study, worker
from lfe.__main__ import arguments, run
from lfe.catalog import decode, encode, identity, sha


def baseline():
    names = ["rtdip", "power-grid-model", "trolie", "covxtreme", "rtc-tools", "citrineos"]
    doc = study.template(names)
    doc["parameters"]["readings_kwh"] = [300, 370, 620, 510]
    return doc


def synthetic(doc, arch="arm64"):
    rows = []
    for key in study.ordered(doc["projects"]):
        task = study.task(doc, key)
        rows.append(worker.receipt(identity(key, arch), reference.answer(task), task))
    return rows


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.doc = baseline()
        self.options = dict(quarters=True, sessions=120, feeders=10, with_cdf=True)

    def simulate(self, arch="arm64"):
        return experiment.evaluate(self.doc, self.options, lambda _, doc: synthetic(doc, arch))

    def test_shared_baseline_with_separate_projections_on_either_cpu(self):
        for arch in ["arm64", "amd64"]:
            capture = self.simulate(arch)
            checked = experiment.verify(self.doc, self.options, arch, BytesIO(encode(capture)))
            self.assertEqual(checked, capture)
            self.assertFalse(capture["authenticated"])
            self.assertFalse(capture["operational_authority"])
            self.assertEqual(len(capture["cases"]), 13)
            self.assertEqual(capture["total_receipts"], 20)
            results = capture["analyses"]
            self.assertEqual(results["storage"]["hours_above_limit"], [2, 3, 6])
            self.assertEqual(results["charging"]["added_energy_kwh"], 216)
            self.assertEqual(results["quarters"]["intervals_above_limit"], [3, 4])
            self.assertEqual(results["quarters"]["covxtreme"]["at_or_below_limit"], 0.5)
            self.assertEqual(self.doc, baseline())
            with self.assertRaises(ValueError):
                experiment.verify(self.doc, self.options, "amd64" if arch == "arm64" else "arm64",
                                  BytesIO(encode(capture)))

    def test_recomputes_projections_and_summaries_even_if_capture_digest_is_replaced(self):
        original = self.simulate()
        for change in ("result", "switch", "omit", "add", "order", "values", "arch", "authority"):
            bad = deepcopy(original)
            steps = bad["cases"]
            if change == "result":
                bad["analyses"]["storage"]["hours_above_limit"] = []
            elif change == "switch":
                steps["quarter-1"] = steps["quarter-2"]
            elif change == "omit":
                del steps["distribution"]
            elif change == "add":
                steps["hour-7"] = steps["hour-1"]
            elif change == "order":
                steps["baseline"]["records"].reverse()
            elif change == "values":
                steps["hour-1"]["records"][0]["result"] = {}
            elif change == "arch":
                steps["charging"]["records"] = synthetic(steps["charging"]["study"], "amd64")
            else:
                bad["operational_authority"] = True
            del bad["experiment_sha256"]
            bad["experiment_sha256"] = sha(encode(bad))
            with self.subTest(change=change), self.assertRaises(ValueError):
                experiment.verify(self.doc, self.options, "arm64", BytesIO(encode(bad)))

    def test_requires_the_reviewers_study_and_analysis_selection(self):
        capture = self.simulate()
        raw = encode(capture)
        for doc, settings in [(self.doc, dict(quarters=True)), (study.template(self.doc["projects"]), self.options),
                              (self.doc, dict(self.options, sessions=240))]:
            with self.assertRaises(ValueError):
                experiment.verify(doc, settings, "arm64", BytesIO(raw))
        for raw in [b'{}', b'[]', b'{"cases":[]}', b'{"cases":{},"cases":{}}', b' ' * experiment.LIMIT + b'{}']:
            with self.assertRaises(ValueError):
                experiment.verify(self.doc, self.options, "arm64", BytesIO(raw))

    def test_invalid_selections_stop_before_requesting_a_worker(self):
        def unexpected(label, doc):
            self.fail("invalid selections must not start containers")

        for kwargs in [{}, dict(sessions=4), dict(feeders=0), dict(quarters="true"),
                       dict(with_cdf=True, sessions=120), dict(sessions=True), dict(feeders=False)]:
            with self.assertRaises(ValueError):
                experiment.evaluate(self.doc, kwargs, unexpected)
        for key in self.doc["projects"]:
            with self.assertRaises(ValueError):
                experiment.evaluate(study.template(sorted(set(self.doc["projects"]) - {key})),
                                    self.options, unexpected)

    def test_svg_uses_verified_currents_on_one_accessible_zero_based_scale(self):
        capture = self.simulate("amd64")
        chart = feeder_chart.render(capture)
        self.assertIn("AMD64", chart)
        self.assertIn(capture["experiment_sha256"], chart)
        svg = ET.fromstring(chart)
        self.assertEqual(svg.attrib["role"], "img")
        self.assertEqual(svg.attrib["aria-labelledby"], "title description")
        self.assertEqual({item.tag.split("}")[1] for item in svg.iter()},
                         {"svg", "text", "line", "rect", "title", "desc"})
        self.assertFalse(any("href" in k or k.startswith("on") for node in svg.iter() for k in node.attrib))
        description = svg.find('{*}desc').text
        self.assertIn("TROLIE", description)
        self.assertIn("EV charging", description)
        self.assertIn("Storage schedule", description)
        parts = capture["analyses"]
        rows = [parts["quarters"]["hourly_mean"], *parts["quarters"]["quarters"],
                parts["charging"]["loaded"], *parts["storage"]["per_feeder_hours"]]
        limit = parts["quarters"]["current_limit_a"]
        bars = svg.findall(f'{{*}}rect[@fill="{feeder_chart.FOREST}"]')
        over = svg.findall(f'{{*}}rect[@fill="{feeder_chart.ABOVE}"]')
        self.assertEqual(len(bars), len(rows))
        self.assertEqual(len(over), sum(row["current_a"] > limit for row in rows))
        self.assertGreater(len(over), 0)
        scale = float(bars[0].attrib["width"]) / rows[0]["current_a"]
        for bar, row in zip(bars, rows):
            amps = row["current_a"]
            self.assertIn(f"{amps:.3f} A", description)
            self.assertEqual(float(bar.attrib["x"]), feeder_chart.START)
            width = float(bar.attrib["width"])
            self.assertLessEqual(width, feeder_chart.SPAN)
            self.assertAlmostEqual(width, amps * scale, delta=0.0001)
            self.assertIn(f'{row["current_margin_a"]:+.3f}', chart)
        for bar in over:
            self.assertAlmostEqual(float(bar.attrib["x"]), feeder_chart.START + limit * scale, delta=0.0001)

    def test_svg_can_show_small_currents_and_unrated_feeders(self):
        for rated in (False, True):
            doc = study.template(["rtdip", "power-grid-model"] + (["trolie"] if rated else []))
            doc["parameters"].update(readings_kwh=[1, 1, 1, 2], reactive_kvar=1, nominal_kv=20)
            if rated:
                doc["parameters"]["limit_a"] = 600
            capture = experiment.evaluate(doc, {"quarters": True}, lambda _, case: synthetic(case))
            svg = feeder_chart.render(capture)
            self.assertIn("Above the chart scale." if rated else "Line loss (W)", svg)
            self.assertNotIn("stroke-dasharray", svg)
            self.assertNotIn("EV charging", svg)
            self.assertNotIn("Storage schedule", svg)
            self.assertIn("0.147 A", svg)

    def test_svg_renders_independent_and_combined_comparisons(self):
        for bits in range(1, 8):
            flags = dict(quarters=bool(bits & 1), sessions=120 if bits & 2 else None,
                         feeders=10 if bits & 4 else None)
            capture = experiment.evaluate(self.doc, flags, lambda _, case: synthetic(case))
            chart = feeder_chart.render(capture)
            self.assertEqual("Quarter-hour demand" in chart, bool(bits & 1))
            self.assertEqual("EV charging" in chart, bool(bits & 2))
            self.assertEqual("Storage schedule" in chart, bool(bits & 4))
            self.assertEqual(chart.count("Hourly mean load</text>"), 1)

    def test_cli_extracts_a_verified_case_and_rejects_unrelated_changes(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "baseline.json"
            path.write_bytes(encode(self.doc))
            common = ["--study", str(path), "--feeders", "10", "--quarters"]
            parser = arguments()

            def call(*args, data=b""):
                return run(parser.parse_args([*args, *common]), BytesIO(data))

            with patch("lfe.runtime.run", side_effect=lambda names, **kw: synthetic(kw["study"])) as launch:
                capture = call("experiment", "--engine", "apple", "--cache", folder)
                self.assertEqual(launch.call_count, 11)
            review = ["verify-experiment", "--arch", "arm64"]
            raw = encode(capture)
            with patch("lfe.runtime.run", side_effect=AssertionError("offline only")):
                text = call(*review, "--format", "markdown", data=raw)
                self.assertIn(capture["experiment_sha256"], text)
                svg = call(*review, "--format", "svg", data=raw)
                self.assertEqual(svg, feeder_chart.render(capture))
                info = call(*review, data=raw)
                self.assertEqual(info["total_receipts"], 16)
                select = [*review, "--case", "hour-2"]
                case = call(*select, "--format", "study", data=raw)
                records = call(*select, "--format", "records", data=raw)
                rows = [decode(line.encode()) for line in records.splitlines()]
                report = evidence.compose(case["projects"], rows, study=case)
                self.assertEqual(info["comparisons"]["hour-2"], report["comparison_sha256"])
                for args in [select, [*review, "--format", "study"], [*review, "--case", "hour-7", "--format", "study"]]:
                    with self.assertRaises(ValueError):
                        call(*args, data=raw)
                del capture["cases"]["quarter-1"]
                with self.assertRaises(ValueError):
                    call(*review, "--format", "svg", data=encode(capture))
                with self.assertRaises(ValueError):
                    call(*select, "--format", "study", data=encode(capture))
