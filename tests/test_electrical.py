"""Offline reference and checker tests. No fixture here is a native solver result."""
import json
import math
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from electrical import native
from electrical.radial import CASES, Withheld, benchmark, encode, pgm_input, reference


def specimen(case):
    """Analytic values in a hypothetical solver-shaped record to exercise checks."""
    r = reference(case)
    return {
        "type": "sym_output", "version": "1.0", "is_batch": False, "attributes": {},
        "data": {
            "node": [{"id": 12, "energized": 1, "u": r["receiving_v"], "u_pu": r["receiving_pu"]},
                     {"id": 11, "energized": 1, "u": r["sending_v"]}],
            "line": [{"id": 31, "energized": 1, "i_from": r["current_a"], "i_to": r["current_a"],
                      "p_from": r["injection_w"], "p_to": -r["load_w"],
                      "q_from": r["injection_var"], "q_to": -r["load_var"],
                      "loading": r["loading_pu"]}],
            "source": [{"id": 21, "energized": 1, "p": r["injection_w"], "q": r["injection_var"]}],
            "sym_load": [{"id": 41, "energized": 1, "p": r["load_w"], "q": r["load_var"]}],
        },
    }


class Radial(unittest.TestCase):
    def test_ac_reference_against_independent_phasor_iteration(self):
        # Iterate the receiving voltage per phase instead of solving the quadratic.
        for case in CASES:
            data = pgm_input(case)["data"]
            p, q = CASES[case]
            demand = complex(p, q) / 3
            self.assertEqual(data["sym_load"][0]["p_specified"], p)
            self.assertEqual(data["sym_load"][0]["q_specified"], q)
            base = voltage = 10000.0 / math.sqrt(3)
            for _ in range(25):
                current = (demand / voltage).conjugate()
                sending = base - (0.12 + 0.16j) * current
                voltage = sending - (0.4 + 0.3j) * current
            injection = 3 * sending * current.conjugate()
            r = reference(case)
            self.assertAlmostEqual(r["sending_v"], abs(sending) * math.sqrt(3))
            self.assertAlmostEqual(r["receiving_v"], abs(voltage) * math.sqrt(3))
            self.assertAlmostEqual(r["current_a"], abs(current))
            self.assertAlmostEqual(r["injection_w"], injection.real)
            self.assertAlmostEqual(r["line_loss_var"], injection.imag - q)
            self.assertAlmostEqual(r["line_loss_w"], injection.real - p)

    def test_input_identity_and_units(self):
        a, b = pgm_input("idle"), pgm_input("loaded")
        self.assertEqual(a["data"]["node"][0]["u_rated"], 10000)
        self.assertEqual(b["data"]["sym_load"][0]["p_specified"], 1800000)
        self.assertEqual(b["data"]["sym_load"][0]["q_specified"], 650000)
        a["data"]["sym_load"][0].update(p_specified=1800000, q_specified=650000)
        self.assertEqual(a, b)
        self.assertEqual(reference("idle")["line_loss_w"], 0)
        self.assertAlmostEqual(reference("loaded")["receiving_v"], 9874.81120384, places=7)
        self.assertAlmostEqual(reference("loaded")["current_a"], 111.89209057, places=7)
        with self.assertRaises(Withheld):
            pgm_input("other")

    def test_input_round_trip_rejects_numeric_lookalikes(self):
        baseline = native._rows(pgm_input("loaded"), "input")
        self.assertEqual(baseline[31]["to_status"], 1)
        for component, name, value in (
                ("line", "to_status", True), ("source", "status", True),
                ("sym_load", "type", False), ("line", "c1", False),
                ("source", "u_ref", "1"), ("node", "u_rated", math.inf)):
            data = pgm_input("loaded")
            data["data"][component][0][name] = value
            with self.subTest(name=name), self.assertRaisesRegex(Withheld, "invalid-native-value"):
                native._rows(data, "input")

    def test_match_by_id_and_fail_closed(self):
        for case in CASES:
            checked = native.compare(case, specimen(case))
            self.assertEqual(checked["values"]["receiving_v"], reference(case)["receiving_v"])
        for component, attribute, value in (
            ("node", "energized", True), ("node", "id", 11), ("node", "u", 10000),
            ("line", "i_to", math.nan), ("line", "q_from", math.inf),
            ("line", "loading", 0), ("sym_load", "p", 1800), ("source", "p", True),
        ):
            data = specimen("loaded")
            data["data"][component][0][attribute] = value
            with self.subTest(attribute=attribute), self.assertRaises(Withheld):
                native.compare("loaded", data)
        # Equal and opposite corruption leaves net losses unchanged.
        data = specimen("loaded")
        data["data"]["line"][0]["p_from"] += 100
        data["data"]["line"][0]["p_to"] -= 100
        with self.assertRaisesRegex(Withheld, "terminal-mismatch"):
            native.compare("loaded", data)
        with self.assertRaises(Withheld):
            native.compare("loaded", specimen("idle"))

    def test_negative_control_identifies_the_specific_broken_reference(self):
        class Diagnostic:
            component = "line"
            field = "to_node"
            ids = [31]

        error = Diagnostic()
        self.assertTrue(native._missing_node_error(error, Diagnostic))
        self.assertFalse(native._missing_node_error(error, ValueError))
        for name, replacement in (("field", "from_node"), ("component", "sym_load"),
                                  ("ids", [41]), ("ids", None)):
            error = Diagnostic()
            setattr(error, name, replacement)
            self.assertFalse(native._missing_node_error(error, Diagnostic))

    def test_native_failure_never_falls_back_to_reference(self):
        with patch("electrical.native.importlib.metadata.version", return_value="unreviewed"):
            with self.assertRaisesRegex(Withheld, "unsupported-power-grid-model"):
                native.qualify()
        with patch("electrical.native._check_pins"), patch("electrical.native._run",
                                                           side_effect=RuntimeError("sensitive")):
            with self.assertRaisesRegex(Withheld, "^native-execution-failed$"):
                native.qualify()

    def test_isolated_commands(self):
        root = Path(__file__).resolve().parents[1]
        cmd = [sys.executable, "-B", "-S", "-m", "electrical"]
        for args, expected in [(("input", "loaded"), pgm_input("loaded")),
                               (("reference",), benchmark())]:
            result = subprocess.run([*cmd, *args], capture_output=True, check=True, cwd=root)
            self.assertEqual(result.stdout.decode(), encode(expected) + "\n")
        self.assertFalse(benchmark()["native_import_verified"])
        result = subprocess.run([*cmd, "native"], capture_output=True, cwd=root,
                                env={"PYTHONPATH": ""})
        self.assertEqual(result.returncode, 2)
        response = json.loads(result.stdout)
        self.assertEqual(response["status"], "withheld")
        self.assertNotIn("cases", response)
        self.assertFalse(response["native_import_verified"])
