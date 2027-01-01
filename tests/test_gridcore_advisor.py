"""CLI replay, policy input, aggregate-only read tools and detached trial assembly."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from agents import mcp
from gridcore import advisor, comparison, examples, service_tools
from lfe.catalog import decode, encode
from test_gridcore_deploy import API, CLASS, doc


def launch(module, *args, raw=b"", expected=0):
    command = [sys.executable, "-B", "-S", "-m", "gridcore." + module, *map(str, args)]
    proc = subprocess.run(command, input=raw, capture_output=True, timeout=12)
    if proc.returncode != expected or (expected and proc.stdout) or (not expected and proc.stderr):
        raise AssertionError((proc.returncode, proc.stdout[:256], proc.stderr[:256]))
    return proc.stderr if expected else proc.stdout


def rpc(name, arguments):
    meta = {mcp.PREFIX + "protocolVersion": mcp.VERSION, mcp.PREFIX + "clientCapabilities": {}}
    return dict(jsonrpc="2.0", id=1, method="tools/call",
                params=dict(name=name, arguments=arguments, _meta=meta))


class OperatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()
        self.record = examples.example("slower")
        self.report = comparison.evaluate(self.record)

    def write(self, name, raw):
        path = self.path / name
        path.write_bytes(raw)
        path.chmod(0o600)
        return path

    def test_deploy_profile_needs_exact_serving_plan(self):
        self.write("settings.json", encode(doc(False)))
        for target in ("compose", "kubernetes"):
            cmd = ["deploy", target, "--arch", "arm64", "--image", API, "--slot", "app",
                   "--bundle", self.path]
            if target == "kubernetes":
                cmd.extend(["--storage-class", CLASS])
            plan = launch(*cmd)
            out = launch(*cmd, "--check", "--profile", raw=plan)
            self.assertEqual(comparison.validate_profile(decode(out))["target"], target)
            self.assertNotIn(b"example.invalid", out)
            launch(*cmd, "--profile", raw=plan, expected=2)
            launch(*cmd, "--profile", "--check", raw=plan.replace(b"8443", b"9443"), expected=2)
            if target == "compose":
                launch(*cmd, "--action", "init", "--profile", "--check",
                       raw=launch(*cmd, "--action", "init"), expected=2)

    def test_cli_replay_examples_and_refusals(self):
        raw = launch("advisor", "example")
        self.assertEqual(decode(raw), self.record)
        review = launch("advisor", "review", raw=raw)
        self.assertEqual(decode(review), self.report)
        self.assertEqual(launch("advisor", "review", "--expect", self.report["report_sha256"],
                                raw=raw), review)
        launch("advisor", "review", "--expect", "b"*64, raw=raw, expected=2)
        launch("advisor", "review", "--text", "--text", raw=raw, expected=2)
        text = launch("advisor", "review", "--text", raw=raw)
        self.assertIn(b"-28.57%", text)
        self.assertIn(b"throughput-regression", text)
        self.assertIn(b"Missing", text)
        for bad in (b" " * (advisor.LIMIT + 1), b'{"x":1,"x":2}', b"[]", b"NaN",
                    encode(dict(self.record, path="/hidden/secret")), b'{"\xff":1}'):
            error = launch("advisor", "review", raw=bad, expected=2)
            self.assertNotIn(b"secret", error)

    def test_static_report_only_after_replay(self):
        raw = encode(self.record)
        report = launch("advisor", "review", "--html", raw=raw)
        self.assertIn(b"default-src 'none'", report)
        self.assertNotIn(b"<script", report)
        self.assertNotIn(b"<form", report)
        self.assertIn(b"Response rate fell beyond the allowed drop", report)
        self.assertIn(self.report["report_sha256"].encode(), report)
        self.assertNotIn(self.record["candidate"]["profile"]["settings_sha256"].encode(), report)
        launch("advisor", "review", "--html", "--expect", "d"*64, raw=raw, expected=2)
        launch("advisor", "review", "--html", "--text", raw=raw, expected=2)
        self.record["basis"] = "<script>wrong</script>"
        launch("advisor", "review", "--html", raw=encode(self.record), expected=2)

    def test_physical_window_without_a_plan_or_listener(self):
        run = self.record["baseline"]
        profile = run["profile"]
        raw = b"".join(encode(row) + b"\n" for row in run["samples"])
        command = ["advisor", "window", "--settings-sha256", profile["settings_sha256"],
                   "--code-sha256", profile["code_sha256"], "--as-of-ms", self.record["as_of_ms"],
                   "--min-successes", 40, "--max-p95-ms", 50, "--storage"]
        good = launch(*command, "postgres-synchronous", raw=raw)
        self.assertEqual(launch(*command, "postgres-synchronous", raw=raw), good)
        checked = decode(good)
        self.assertEqual(checked["outcome"], "within-sample-limits")
        self.assertEqual(checked["window"]["totals"]["successes"], 40)
        self.assertNotIn(b"settings_sha256", good)
        other = decode(launch(*command, "postgres-single", raw=raw))
        self.assertIn("durability-mismatch", other["window"]["holds"])
        self.assertEqual(decode(launch(*command, "sqlite"))["outcome"], "hold")
        launch(*command, "sqlite", raw=raw*30, expected=2)
        info = subprocess.run([sys.executable, "-B", "-S", "-m", "gridcore", "inventory"],
                              capture_output=True, check=True, timeout=10)
        self.assertEqual(decode(info.stdout)["code_sha256"], profile["code_sha256"])

    def test_assemble_keeps_sources_unchanged_and_no_links(self):
        command = ["advisor", "assemble"]
        for side in comparison.SIDES:
            trial = self.record[side]
            raw = b"".join(encode(v) + b"\n" for v in [trial["profile"], *trial["samples"]])
            path = self.write(side, raw)
            command.extend(["--" + side, path, "--" + side + "-workload", trial["workload_sha256"]])
        policy = launch("advisor", "policy")
        output = decode(launch(*command, raw=policy))
        self.assertEqual(output["basis"], "supplied")
        self.assertGreater(output["as_of_ms"], 0)
        for key in ("baseline", "candidate", "policy"):
            self.assertEqual(output[key], self.record[key])
        self.assertEqual(path.read_bytes(), raw)
        path.chmod(0o644)
        launch(*command, raw=policy, expected=2)
        path.chmod(0o600)
        renamed = path.rename(self.path / "saved")
        path.symlink_to(renamed)
        launch(*command, raw=policy, expected=2)
        self.assertEqual(renamed.read_bytes(), raw)

    def test_stdio_tools_can_only_read_one_pinned_projection(self):
        path = self.write("case", encode(self.record))
        digest = self.report["report_sha256"]
        args = ["advisor", "mcp", "--record", path, "--expect"]
        calls = [rpc("mog_change_summary", {}), rpc("mog_change_capacity", {"report_sha256": digest}),
                 rpc("mog_change_trials", {"report_sha256": digest}), rpc("mog_change_trials", {}),
                 rpc("mog_change_capacity", {"report_sha256": digest, "path": "/private"}),
                 rpc("drain", {})]
        wire = b"".join(encode(r) + b"\n" for r in calls)
        launch(*args, "c"*64, raw=wire, expected=2)
        reply = launch(*args, digest, raw=wire)
        responses = [decode(line) for line in reply.splitlines()]
        self.assertEqual(len(responses), len(calls))
        for item in responses[:3]:
            body = item["result"]["structuredContent"]
            self.assertEqual(body["report_sha256"], digest)
            self.assertEqual(body["outcome"], "hold")
            self.assertFalse(body["release_authorized"] or body["operational_authority"])
            self.assertEqual(body, decode(item["result"]["content"][0]["text"].encode()))
        self.assertNotIn("windows", responses[0]["result"]["structuredContent"])
        self.assertIn("budget_remaining", responses[1]["result"]["structuredContent"])
        self.assertIn("windows", responses[2]["result"]["structuredContent"])
        for item in responses[3:5]:
            self.assertTrue(item["result"]["isError"])
        self.assertEqual(responses[5]["error"]["code"], -32602)
        for term in (b'"instance"', b"1"*32, b"2"*32, b"/private", b"settings_sha256", b"workload_sha256",
                     b"manifest", b"plan_sha256", b"code_sha256", b"input_sha256"):
            self.assertNotIn(term, reply)
        self.assertEqual(path.read_bytes(), encode(self.record))

    def test_call_budget_and_immutable_snapshot(self):
        original = deepcopy(self.report)
        session = service_tools.Session(self.report)
        self.report["holds"].clear()
        self.assertEqual(len(session.definitions), 3)
        for tool in session.definitions.values():
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["annotations"]["openWorldHint"])
        call = rpc("mog_change_summary", {})
        for _ in range(mcp.MAX_CALLS):
            item = session.handle(call)["result"]["structuredContent"]
            self.assertEqual(item["holds"], original["holds"])
            item["holds"].clear()
        self.assertTrue(session.handle(call)["result"]["isError"])
