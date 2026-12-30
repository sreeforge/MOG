"""Native commands opt in explicitly and withhold results on incomplete runs."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from exchange import native_flexmeasures as flex, native_hyphae as apis
from postgres import qualification as pg

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = {"flexmeasures": flex.VERSION, "timely-beliefs": flex.TIMELY,
            "psycopg-binary": flex.DRIVER}


class NativeCommands(unittest.TestCase):
    def test_commands_require_explicit_arguments(self):
        for module in (flex, apis):
            for args in ([], ["--unexpected"]):
                result = subprocess.run([sys.executable, "-B", "-S", "-m", module.__name__, *args],
                                        capture_output=True, cwd=ROOT, timeout=10)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertIn(b"usage:", result.stderr)

    def test_abbreviated_arguments_cannot_start_labs(self):
        for module, args in ((flex, ["--run"]), (pg, ["--run"]), (apis, ["--emu", "."])):
            result = subprocess.run([sys.executable, "-B", "-S", "-m", module.__name__, *args],
                                    capture_output=True, cwd=ROOT, timeout=10)
            self.assertEqual((result.returncode, result.stdout), (2, b""))
            self.assertIn(b"usage:", result.stderr)

    def test_missing_packages_never_yield_a_result(self):
        for module, args, flag in (
                (flex, ["--run-disposable-lab"], "native_import_verified"),
                (apis, ["--emulator-dir", "."], "native_emulator_tested")):
            result = subprocess.run([sys.executable, "-B", "-S", "-m", module.__name__, *args],
                                    cwd=ROOT, env={"PYTHONPATH": ""}, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            record = json.loads(result.stdout)
            self.assertEqual(set(record), {"status", flag, "reason"})
            self.assertEqual(record["status"], "withheld")
            self.assertIs(record[flag], False)

    def test_native_failures_do_not_leak_details_or_partial_results(self):
        for module, args, flag in (
                (flex, ["--run-disposable-lab"], "native_import_verified"),
                (apis, ["--emulator-dir", "."], "native_emulator_tested")):
            with patch.object(sys, "argv", ["lab", *args]), redirect_stdout(io.StringIO()) as out:
                with patch.object(module, "qualify", side_effect=RuntimeError("internal details")):
                    self.assertEqual(module.main(), 2)
            self.assertEqual(json.loads(out.getvalue()), {"status": "withheld", flag: False,
                                                         "reason": "RuntimeError"})

    def test_wrong_flex_stack_cannot_start_the_server(self):
        with patch.object(pg, "disposable") as start:
            for package in VERSIONS:
                versions = {**VERSIONS, package: "unexpected"}
                with self.subTest(package=package), patch.object(flex, "version",
                                                               side_effect=versions.__getitem__):
                    with self.assertRaisesRegex(pg.Withheld, "unsupported-flexmeasures-stack"):
                        flex.qualify()
            start.assert_not_called()

    def test_driver_pins_are_independent(self):
        self.assertEqual((pg.DRIVER, flex.DRIVER), ("3.3.11", "3.3.6"))
        with patch.object(flex, "version", side_effect=VERSIONS.__getitem__), patch.object(
                pg, "disposable", side_effect=pg.Withheld("failed")) as lab:
            for function in (pg.run, flex.qualify):
                with self.assertRaises(pg.Withheld):
                    function()
            self.assertEqual([call.args for call in lab.call_args_list],
                             [(pg.exercise, pg.DRIVER), (flex.exercise, flex.DRIVER)])

    def test_flex_lab_rejects_ambient_settings(self):
        with patch.object(flex, "version", side_effect=VERSIONS.__getitem__), patch.object(
                sys, "platform", "linux"), patch.object(os, "geteuid", return_value=65532), patch.dict(
                os.environ, {"PGHOST": "unused"}), patch.object(pg.subprocess, "run") as process:
            with self.assertRaisesRegex(pg.Withheld, "ambient-postgres-settings"):
                flex.qualify()
            process.assert_not_called()
