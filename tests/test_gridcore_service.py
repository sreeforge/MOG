"""Health transitions and the exact request projection. TLS runs in an opt-in guest."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from gridcore import http, metrics, qualification, server, transport_lab
from lfe.catalog import decode


class Hosting(unittest.TestCase):
    def test_fixed_health_and_staleness(self):
        tick = [0]
        output = []
        state = server.State(lambda: tick[0], lambda *a, **k: output.append((a, k)))
        self.assertFalse(state.ready())
        self.assertTrue(state.snapshot()["live"])
        state.storage(True)
        self.assertTrue(state.ready())
        tick[0] += server.MAX_AGE
        self.assertFalse(state.ready())
        self.assertEqual(state.snapshot()["hold"], "stale-check")
        state.storage(False, "volume-low")
        state.storage(False, "volume-low")
        self.assertEqual(len(output), 2)
        self.assertEqual(state.snapshot()["hold"], "volume-low")
        state.storage(True)
        state.record(200, 0.25)
        state.record(403, 0.05)
        state.record(503, 0.10)
        state.drain()
        state.storage(True)
        now = state.snapshot()
        self.assertTrue(now["live"] and now["draining"])
        self.assertFalse(now["ready"])
        self.assertEqual(now["hold"], "draining")
        self.assertEqual((now["requests"], now["client_errors"], now["server_errors"],
                          now["duration_ms"], now["storage_failures"]), (3, 1, 1, 400, 2))

    def test_private_prometheus_snapshot(self):
        state = server.State(lambda: 14, lambda *a, **kw: None)
        text = metrics.prometheus(state.snapshot())
        self.assertNotIn("check_age", text)
        self.assertNotIn("free_bytes", text)
        state.record(503, 1.125)
        state.overloaded = 1
        state.storage(False, "secret-hold", dict(backend="sqlite", workspace_bytes=1200,
                                                 free_bytes=1024, actor="private-name"))
        sample = state.snapshot()
        sample["unreviewed"] = "arbitrary-string"
        response = metrics.prometheus(sample)
        self.assertTrue(response.endswith("\n"))
        lines = response.splitlines()
        seen = set()
        for kind, point in zip(lines[::2], lines[1::2], strict=True):
            name, value = point.split()
            self.assertRegex(name, "^mog_service_[a-z_]+$")
            self.assertNotIn(name, seen)
            seen.add(name)
            self.assertEqual(kind, "# TYPE " + name +
                             (" counter" if name.endswith("_total") else " gauge"))
            self.assertGreaterEqual(float(value), 0)
        self.assertIn("mog_service_request_duration_seconds_total 1.125", lines)
        self.assertIn("mog_service_volume_free_bytes 1024", lines)
        self.assertIn("mog_service_capacity_refusals_total 1", lines)
        self.assertNotRegex(response, r"secret|private|arbitrary|[{}]")
        for row in (dict(sample, requests=True), dict(sample, duration_ms=-1),
                    dict(sample, storage=dict(backend="sqlite", free_bytes="bad\nmetric 9"))):
            with self.assertRaises(ValueError):
                metrics.prometheus(row)

    def test_no_client_supplied_identity(self):
        headers = [(b"origin", b"https://a.invalid"), (b"host", b"a.invalid"),
                   (b"content-length", b"2"), (b"content-type", b"application/json"),
                   (b"remote-user", b"someone"), (b"x-forwarded-user", b"operator"),
                   (b"x-forwarded-proto", b"http"), (b"mog.initiator", b"author"),
                   (b"x-mog-head", b"a" * 64), (b"cookie", b"x=y")]
        env = http.environment(b"POST", b"/v1/session", b"1.1", headers, "actual")
        self.assertEqual(env["REMOTE_USER"], "actual")
        self.assertEqual(env["wsgi.url_scheme"], "https")
        self.assertEqual(env["HTTP_X_MOG_HEAD"], "a" * 64)
        self.assertNotIn("mog.initiator", env)
        self.assertNotIn("HTTP_X_FORWARDED_USER", env)

    def test_narrow_transport(self):
        for name in http.FORBIDDEN:
            with self.assertRaises(http.Refused):
                http.environment(b"GET", b"/", b"1.1", [(name, b"v")], "u")
        for method, target, headers in [
            (b"HEAD", b"/", []), (b"GET", b"/energy?q=1", []),
            (b"POST", b"/", []), (b"GET", b"/", [(b"content-length", b"1")]),
            (b"POST", b"/v1/session", [(b"content-length", b"2049")]),
            (b"POST", b"/v1/energy/cases", [(b"content-length", b"999999")]),
            (b"GET", b"/", [(b"cookie", b"1"), (b"cookie", b"2")]),
            (b"GET", b"/", [(b"x", b"x") for _ in range(65)]),
            (b"GET", b"/", [(b"x", b"x" * http.MAX_HEADERS)]),
        ]:
            with self.assertRaises(http.Refused):
                http.environment(method, target, b"1.1", headers, "u")
        self.assertEqual(dict(http.error(503)[1])["Retry-After"], "5")

    def test_runtime_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "runtime"
            with server.control_directory(root) as path:
                with self.assertRaises(BlockingIOError), server.control_directory(root):
                    self.fail("runtime already owned")
            path.write_text("unrelated")
            with self.assertRaises(ValueError), server.control_directory(root):
                self.fail("unexpected file")
            self.assertEqual(path.read_text(), "unrelated")

    def test_lab_opt_in_and_no_partial_output(self):
        with patch.object(qualification.lab, "disposable") as run, \
                patch.object(transport_lab, "exercise") as tls, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(qualification.main([]), 0)
            with patch.object(sys, "argv", ["lab"]):
                self.assertEqual(transport_lab.main(), 0)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                qualification.main(["--run-disposable"])
            run.assert_not_called()
            tls.assert_not_called()
        result = subprocess.run([sys.executable, "-B", "-S", "-m", "gridcore", "version"],
                                capture_output=True, check=True)
        self.assertFalse(decode(result.stdout)["operational_authority"])
        result = subprocess.run([sys.executable, "-B", "-S", "-m", "gridcore", "serve",
                                 "--bundle", "/missing/private-setting", "--runtime", "/missing"],
                                capture_output=True)
        self.assertEqual((result.returncode, result.stdout), (2, b""))
        self.assertNotIn(b"private-setting", result.stderr)
