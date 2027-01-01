"""Service measurements stay separate from study data and authenticated review."""
import asyncio
from copy import deepcopy
import unittest

from gridcore import comparison, examples, http, inventory, metrics, server, trials
from lfe.catalog import decode, encode, sha


class ProbeTests(unittest.TestCase):
    def test_inventory_and_small_private_sample(self):
        items = {name: sha(data) for name, data in inventory.application()}
        self.assertEqual(inventory.fingerprint(), sha(encode(items)))
        self.assertIn("gridcore/inventory.py", items)
        for name in ("advisor", "service_tools", "comparison", "trials", "examples", "deploy"):
            self.assertNotIn("gridcore/" + name + ".py", items)
        with self.assertRaises(ValueError):
            server.State().sample()
        now = [10]
        state = server.State(lambda: now[0], lambda *a, **kw: None, identity=("a"*64, "b"*64))
        first = state.sample()
        trials.validate(first)
        now[0] += 1
        details = dict(backend="sqlite", workspace_bytes=128, free_bytes=2**30, user="hidden")
        state.storage(True, details=details)
        for status, duration in [(200, .010), (201, .010001), (304, .050), (200, 5.01),
                                 (401, 0), (499, 0), (503, 0)]:
            state.record(status, duration, overloaded=status == 503)
        latest = state.sample()
        trials.validate(latest)
        self.assertEqual(latest["uptime_ms"], 1000)
        self.assertEqual(first["instance"], latest["instance"])
        self.assertEqual(first["success_bins"], [0]*10)
        self.assertEqual(latest["success_bins"], [1, 1, 1, 0, 0, 0, 0, 0, 0, 1])
        self.assertEqual(latest["status"]["overloaded"], 1)
        self.assertLess(len(encode(latest)), 2048)
        self.assertNotIn(b"hidden", encode(latest))
        self.assertNotIn("instance", state.snapshot())
        self.assertNotIn("instance", metrics.prometheus(state.snapshot()))

    def test_readiness_and_age_use_the_same_clock_read(self):
        clock = iter([0, 1, 30.999, 31])
        state = server.State(lambda: next(clock), lambda *a, **kw: None,
                             identity=("a"*64, "b"*64))
        state.storage(True)
        before = state.sample()["status"]
        after = state.sample()["status"]
        self.assertTrue(before["ready"])
        self.assertEqual(before["check_age_s"], 29)
        self.assertEqual(after["hold"], "stale-check")
        self.assertEqual(after["check_age_s"], 30)

    def test_distinct_read_only_socket_command(self):
        class Pipe:
            def __init__(self, command):
                self.command, self.out, self.closed = command, b"", False

            async def readexactly(self, length):
                return self.command[:length]

            def write(self, data):
                self.out += data

            async def drain(self):
                pass

            def close(self):
                self.closed = True

        state = server.State(identity=("c"*64, "d"*64))
        for command, revision in [(b"T", metrics.SAMPLE), (b"S", "mog.service-status/v1"), (b"?", None)]:
            pipe = Pipe(command)
            asyncio.run(server.observe(state, pipe, pipe))
            self.assertTrue(pipe.closed)
            self.assertFalse(state.draining)
            if revision:
                self.assertEqual(decode(pipe.out)["revision"], revision)
            else:
                self.assertFalse(pipe.out)


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.record = examples.example("steady")
        self.run = self.record["candidate"]
        self.rows = self.run["samples"]

    def window(self):
        return trials.analyze(self.rows, self.run["profile"], self.record["as_of_ms"],
                              self.record["policy"])

    def test_measure_one_window_and_subtract_prior_errors(self):
        for row in self.rows:
            status = row["status"]
            status.update(server_errors=9, client_errors=1, overloaded=2, storage_failures=1,
                          delivery_errors=2, requests=status["requests"] + 10)
        win = self.window()
        self.assertEqual(win["holds"], [])
        self.assertEqual(win["totals"]["successes"], 40)
        self.assertEqual(win["totals"]["delivery_errors"], 0)
        self.assertEqual(win["totals"]["p95_upper_ms"], 50)
        self.assertEqual(win["totals"]["successes_per_second_milli"], 2000)

    def test_recovered_quorum_preserves_failure_history(self):
        from gridcore.replication_lab import check_samples

        first, lost, last = self.rows
        lost["status"].update(ready=False, hold="storage", storage={}, storage_failures=1,
                              server_errors=1, requests=1, duration_ms=10)
        lost["success_bins"][2] = 0
        last["status"].update(storage_failures=2, server_errors=2, requests=3, duration_ms=60)
        last["success_bins"][2] = 1
        check_samples(*self.rows, first["settings_sha256"])
        window = self.window()
        self.assertTrue(last["status"]["ready"])
        self.assertEqual(window["totals"]["successes"], 1)
        self.assertTrue({"storage", "storage-failed", "server-errors"} <= set(window["holds"]))
        for change in (dict(server_errors=0), dict(storage_failures=0), dict(ready=False)):
            with self.assertRaises(ValueError):
                check_samples(first, lost, dict(last, status=dict(last["status"], **change)),
                              first["settings_sha256"])
        with self.assertRaises(ValueError):
            check_samples(first, lost, dict(last, instance="e"*32), first["settings_sha256"])

    def test_nearest_rank_and_overflow(self):
        bins = [0] * 10
        self.assertIsNone(trials.p95(bins))
        bins[0], bins[-1] = 19, 1
        self.assertEqual(trials.p95(bins), 10)
        bins[0] = 18
        self.assertIsNone(trials.p95(bins))
        last = self.rows[-1]
        last["success_bins"][2] -= 3
        last["success_bins"][-1] += 3
        last["status"]["duration_ms"] += 15_000
        win = self.window()
        self.assertIsNone(win["totals"]["p95_upper_ms"])
        self.assertIn("latency-budget", win["holds"])

    def test_latency_bins_require_compatible_elapsed_counts(self):
        for elapsed in [0, 499, 1001]:
            self.rows[1]["status"]["duration_ms"] = elapsed
            self.assertIn("counter-discontinuity", self.window()["holds"])
        self.rows[1]["status"]["duration_ms"] = 800
        self.assertFalse(self.window()["holds"])

    def test_restart_clock_gap_and_coverage_never_produce_deltas(self):
        for mutate, reason in [
            (lambda r: r[1].update(instance="f"*32), "process-changed"),
            (lambda r: r[1].update(code_sha256="e"*64), "identity-mismatch"),
            (lambda r: r[1].update(settings_sha256="f"*64), "identity-mismatch"),
            (lambda r: r[1].update(observed_ms=r[0]["observed_ms"]), "clock-discontinuity"),
            (lambda r: r[1].update(uptime_ms=11_001), "clock-discontinuity"),
            (lambda r: r[-1].update(uptime_ms=41000, observed_ms=r[0]["observed_ms"] + 41000),
             "sample-gap"),
            (lambda r: r[-1]["status"].update(duration_ms=10), "counter-discontinuity"),
            (lambda r: r[-1]["success_bins"].__setitem__(slice(1, 3), [30, 10]),
             "counter-discontinuity"),
        ]:
            with self.subTest(reason=reason):
                self.rows = deepcopy(self.run["samples"])
                mutate(self.rows)
                win = self.window()
                self.assertIn(reason, win["holds"])
                self.assertIsNone(win["totals"])

    def test_stale_future_sparse_and_short_observations(self):
        last = self.rows[-1]["observed_ms"]
        for stamp, code in ((last-1, "future-sample"), (last + trials.MAX_AGE_MS + 1, "expired-window")):
            self.record["as_of_ms"] = stamp
            self.assertIn(code, self.window()["holds"])
        self.record["as_of_ms"] = last + trials.MAX_AGE_MS
        self.assertFalse(self.window()["holds"])
        self.rows.pop()
        self.record["as_of_ms"] = last
        self.assertFalse(self.window()["holds"])
        self.rows[-1]["uptime_ms"] -= 1
        self.assertIn("window-length", self.window()["holds"])
        self.rows.pop()
        self.assertEqual(self.window()["holds"], ["missing-window"])
        self.rows *= trials.MAX_SAMPLES + 1
        with self.assertRaises(ValueError):
            self.window()

    def test_hold_storage_drain_and_busy_boundary(self):
        status = self.rows[1]["status"]
        status["storage"]["standby_required"] = False
        self.assertIn("durability-mismatch", self.window()["holds"])
        status.update(draining=True, ready=False, hold="draining", check_age_s=server.MAX_AGE)
        self.rows[0]["status"]["active"] = 1
        self.assertTrue({"draining", "stale-check", "busy-boundary"} <= set(self.window()["holds"]))
        self.run["profile"].update(backend="sqlite", target="compose")
        status["storage"] = dict(backend="sqlite", workspace_bytes=2**30, free_bytes=1)
        self.assertTrue({"volume-low", "workspace-full", "storage-unconfirmed"}
                        <= set(self.window()["holds"]))

    def test_transient_errors_and_nonzero_prior_counters(self):
        status = self.rows[-1]["status"]
        status.update(requests=42, server_errors=1, client_errors=1,
                      delivery_errors=1, storage_failures=1, overloaded=1)
        self.assertEqual(set(self.window()["holds"]),
                         {"capacity-refused", "delivery-errors", "client-errors",
                          "server-errors", "storage-failed"})
        self.record["policy"]["min_successes"] = 41
        self.assertIn("insufficient-successes", self.window()["holds"])

    def test_closed_format_and_counter_invariants(self):
        bad = [dict(hold="private-text", ready=False), dict(client_errors=1), dict(overloaded=1),
               dict(active=http.MAX_ACTIVE + 1), dict(active=True), dict(duration_ms=0.1),
               dict(storage={"tenant": "secret"}), dict(ready=1), dict(draining=True),
               dict(requests=2**53), dict(revision="other"), dict(live=False), dict(unknown="x")]
        row = self.rows[-1]
        for patch in bad:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                trials.validate(dict(row, status=dict(row["status"], **patch)))
        for patch in [dict(success_bins=[0]), dict(success_bins=[False]*10), dict(instance="private"),
                      dict(revision="unknown"), dict(code_sha256="0"*64), dict(extra=1)]:
            with self.assertRaises(ValueError):
                trials.validate(dict(row, **patch))
