"""A change of provider or routing is distinct from a change to a reported quantity."""
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest

from lfe import changes, reference, study, worker
from lfe.__main__ import arguments, run
from lfe.catalog import encode, identity
from tests.lfe_fixtures import observations


def pair(names):
    doc = study.template(names)
    return doc, observations(doc)


class StudyChangeTests(unittest.TestCase):
    def test_switch_both_meter_and_solver(self):
        a = pair(["cds-customer-data", "arras", "cds-power-systems-data"])
        b = pair(["rtdip", "powsybl", "cds-power-systems-data"])
        original = deepcopy((a, b))
        result = changes.compare(a, b)
        self.assertEqual(original, (a, b))
        self.assertFalse(result["authenticated"] or result["operational_authority"])
        self.assertEqual(result["added"], ["powsybl", "rtdip"])
        self.assertEqual(result["removed"], ["arras", "cds-customer-data"])
        self.assertFalse(result["parameters"] or result["derived"])
        power = result["retained"]["cds-power-systems-data"]
        self.assertEqual(power["routes"], {"energy_kwh": {"before": "cds-customer-data", "after": "rtdip"}})
        self.assertFalse(power["result_changed"] or power["inputs"])
        for name in ("quarter-hour-meter", "balanced-feeder", "feeder-current", "real-power-loss"):
            self.assertEqual(result["shared_signals"][name], dict(providers_changed=True, value_changed=False))

    def test_same_total_with_different_intervals(self):
        doc, rows = pair(["rtdip", "cds-power-systems-data", "sogno"])
        other = deepcopy(doc)
        numbers = other["parameters"]["readings_kwh"]
        numbers[0] += 1
        numbers[1] -= 1
        result = changes.compare((doc, rows), (other, observations(other)))
        self.assertEqual(list(result["parameters"]), ["readings_kwh"])
        self.assertTrue(result["shared_signals"]["quarter-hour-meter"]["value_changed"])
        self.assertFalse(result["shared_signals"]["hourly-energy"]["value_changed"])
        self.assertTrue(result["retained"]["rtdip"]["result_changed"])
        self.assertFalse(result["retained"]["sogno"]["inputs"])
        self.assertFalse(result["retained"]["sogno"]["result_changed"])

    def test_preserve_architecture_and_input_identity(self):
        doc, rows = pair(["all"])
        cpu = []
        for name in doc["projects"]:
            task = study.task(doc, name)
            cpu.append(worker.receipt(identity(name, "amd64"), reference.answer(task), task))
        result = changes.compare((doc, rows), (doc, reversed(cpu)))
        self.assertEqual(len(result["retained"]), 42)
        self.assertEqual(set(result["after"]["architectures"].values()), {"amd64"})
        self.assertFalse(any(entry["result_changed"] for entry in result["retained"].values()))
        self.assertNotEqual(result["before"]["records"], result["after"]["records"])
        self.assertEqual(result["before"]["study_sha256"], result["after"]["study_sha256"])

    def test_no_fictitious_zeroes_or_implicit_signal_equivalence(self):
        a = pair(["rtdip", "urpx"])
        b = pair(["assetlife"])
        result = changes.compare(a, b)
        self.assertEqual(result["derived"]["hourly_energy_charge_eur"], {"before": 225})
        self.assertFalse(result["shared_signals"] or result["retained"])
        self.assertEqual(changes.difference({}, {"x": 0}), {"x": {"after": 0}})

    def test_both_studies_must_verify(self):
        a = pair(["rtdip", "arras"])
        b = pair(["cds-customer-data", "arras"])
        bad = deepcopy(a)
        bad[1][0]["result"].clear()
        for broken in (bad, (a[0], a[1][:1]), (b[0], a[1]), (a[0], a[1] * 2)):
            with self.assertRaises(ValueError):
                changes.compare(broken, b)
            with self.assertRaises(ValueError):
                changes.compare(a, broken)

    def test_cli_checks_both_full_files_before_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = ["changes"]
            for side, names in (("before", ["all"]), ("after", ["rtdip", "arras"])):
                doc, rows = pair(names)
                path = Path(tmp) / side
                stream = path.with_suffix(".jsonl")
                path.write_bytes(encode(doc))
                stream.write_bytes(b"".join(encode(r) + b"\n" for r in reversed(rows)))
                args.extend(["--" + side, str(path), str(stream)])

            def call(*options):
                return run(arguments().parse_args(args + list(options)), io.BytesIO())

            summary = call()
            text = call("--format", "markdown")
            self.assertIn(summary["before"]["comparison_sha256"], text)
            self.assertIn(summary["after"]["comparison_sha256"], text)
            self.assertIn("Signals in both studies", text)
            self.assertIn("absent", text)
            stream.write_bytes(stream.read_bytes() + b"{}\n")
            with self.assertRaises(ValueError):
                call("--format", "markdown")
