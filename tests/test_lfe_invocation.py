"""Keep guest replay timeouts distinct from host launcher failures."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lfe import apple, podman


class ReplayCommandTests(unittest.TestCase):
    args = ("start", "--attach", "--interactive", "guest")
    timeout = b'{"error":"TimeoutExpired","status":"withheld"}\n'

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        store = podman.Store(base, base / "runtime")
        self.commands = [(apple.command, "runtime"), (store.command, "podman")]

    def test_exact_service_timeout_is_distinct_from_a_launcher_timeout(self):
        for command, prefix in self.commands:
            with self.subTest(prefix=prefix), patch.object(subprocess, "run") as run:
                run.return_value = subprocess.CompletedProcess([], 2, self.timeout, b"")
                with self.assertRaisesRegex(ValueError, "^service-step-timeout$"):
                    command(*self.args, data=b"event")
                run.side_effect = subprocess.TimeoutExpired(["start"], 2)
                with self.assertRaisesRegex(ValueError, "^" + prefix + "-timeout$"):
                    command(*self.args, data=b"event")

    def test_unrelated_or_ambiguous_failure_never_reflects_guest_text(self):
        for command, prefix in self.commands:
            for args, event, code, out, err in [
                (self.args, b"event", 1, self.timeout, b""),
                (self.args, b"event", 2, self.timeout, b"other"),
                (self.args, b"event", 2, self.timeout + b"other", b""),
                (self.args, b"event", 2, self.timeout.replace(b"TimeoutExpired", b"other"), b""),
                (self.args, None, 2, self.timeout, b""),
                (("start", "--attach", "guest"), b"event", 2, self.timeout, b""),
                (("inspect", "guest"), b"event", 2, self.timeout, b""),
            ]:
                reply = subprocess.CompletedProcess([], code, out, err)
                with self.subTest(prefix=prefix, args=args), patch.object(subprocess, "run", return_value=reply):
                    with self.assertRaisesRegex(ValueError, "^" + prefix + "-failed$"):
                        command(*args, data=event)

    def test_success_still_returns_bytes_for_receipt_validation(self):
        for command, prefix in self.commands:
            reply = subprocess.CompletedProcess([], 0, b"receipt", b"")
            with self.subTest(prefix=prefix), patch.object(subprocess, "run", return_value=reply):
                self.assertEqual(command(*self.args, data=b"event"), b"receipt")


if __name__ == "__main__":
    unittest.main()
