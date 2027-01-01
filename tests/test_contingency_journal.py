"""Replay boundaries, crash histories and manual review. All observations here are fixtures."""
from contextlib import redirect_stderr
from io import BytesIO, StringIO
import sys
import unittest
from unittest.mock import patch

from contingency import journal, model, native, report, study
from contingency.__main__ import main
from electrical.radial import Withheld
from lfe.catalog import decode, encode


def completed(method="reference"):
    job = journal.Journal(model.parameters(method=method))
    with patch.object(native, "solve", side_effect=lambda grid, _: study.reference(grid)) as solver:
        raw = b"".join(job.execute(solver=solver))
    return job, raw, solver.call_count


def rewrite(lines):
    """Recompute every link after altering a saved record to exercise semantic checks."""
    previous = None
    output = []
    for index, line in enumerate(lines):
        event = decode(line)
        del event["sha256"]
        event.update(previous_sha256=previous, sequence=index)
        previous = model.digest(event)
        output.append(encode(dict(event, sha256=previous)) + b"\n")
    return b"".join(output)


class Transcript(unittest.TestCase):
    def test_repeatability_and_identity(self):
        job, raw, count = completed()
        self.assertEqual(count, 0)
        self.assertEqual(raw, completed()[1])
        self.assertEqual(len(job.events), model.SAMPLES + 4)
        self.assertEqual(job.state, "completed")
        self.assertEqual(journal.restore(raw, job.head).result, job.result)
        self.assertFalse(job.status()["authenticated"])
        self.assertEqual(job.status()["result_sha256"], model.digest(job.result))
        self.assertTrue(job.result["requires_human_review"])

    def test_check_every_prefix_and_retry_after_lost_writer(self):
        good, raw, _ = completed()
        for length in range(1, len(good.events)):
            job = journal.restore(b"".join(good.events[:length]))
            self.assertIsNone(job.result)
            self.assertFalse(job.status()["report_available"])
            with self.assertRaises(ValueError):
                job.review("acknowledge", "limitations-read", "0" * 64)
            if length == 1:
                self.assertEqual(raw, b"".join(job.execute()))
            else:
                retry = b"".join(job.execute(retry=True))
                self.assertTrue(retry.startswith(b"".join(good.events[:length])))
                self.assertEqual(job.attempt, 2)
                self.assertEqual(job.result, good.result)
                self.assertEqual(journal.restore(retry, job.head).result, good.result)

    def test_no_implicit_restart_or_retry_after_completion(self):
        job = journal.Journal(model.parameters())
        with self.assertRaises(ValueError):
            list(job.execute(retry=True))
        list(job.execute())
        for retry in (True, False):
            with self.assertRaises(ValueError):
                list(job.execute(retry=retry))

    def test_omission_tamper_reorder_duplication_and_wrong_expected_digest(self):
        job, raw, _ = completed()
        lines = list(job.events)
        for edit in (lines[:4] + lines[5:], lines[:4] + [lines[4]] + lines[4:],
                     lines[:3] + [lines[4], lines[3]] + lines[5:], lines[:-2] + [lines[-1]]):
            for transcript in (b"".join(edit), rewrite(edit)):
                with self.assertRaises(ValueError):
                    journal.restore(transcript)
        with self.assertRaises(ValueError):
            journal.restore(raw, "0" * 64)
        with self.assertRaises(ValueError):
            journal.restore(raw[: -len(lines[-1])], job.head)
        with self.assertRaises(ValueError):
            journal.restore(raw.replace(b'"attempt":0', b'"attempt":false'))
        with self.assertRaises(ValueError):
            journal.restore(raw.replace(b'"compute_kw":1200', b'"compute_kw":800'))
        with self.assertRaises(ValueError):
            journal.restore(raw.replace(b'"measured":null', b'"measured":{}'))

    def test_reject_noncanonical_and_unbounded_input(self):
        job, raw, _ = completed()
        first = job.events[0]
        for altered in (b"", raw[:-1], raw + b"\n", raw.replace(b"\n", b"\r\n"),
                        b"[" * 33 + b"]" * 33 + b"\n",
                        b" " * (journal.MAX_BYTES + 1) + b"\n",
                        b" " * journal.MAX_LINE + first, first * (journal.MAX_EVENTS + 1),
                        b" " + first, first.replace(b'"method"', b'"method":1,"method"'),
                        first.replace(b"1200", b"1e1000"), first.replace(b"1200", b"NaN"),
                        first.replace(b"1200", b"9" * 40), b"\xff\n"):
            with self.assertRaises(ValueError):
                journal.restore(altered)

    def test_recorded_projection_replayed_offline(self):
        job, raw, calls = completed("pgm")
        self.assertEqual(calls, 27)
        self.assertTrue(all(row["ac"]["numerical_match"] for row in job.result["rows"] if row["ac"]))
        with patch.object(native, "solve", side_effect=AssertionError) as runner:
            self.assertEqual(journal.restore(raw).result, job.result)
            runner.assert_not_called()
        lines = list(job.events)
        sample = decode(lines[3])
        sample["data"]["measured"]["32"]["p_to"] += 1
        lines[3] = encode(sample)
        with self.assertRaisesRegex(ValueError, "native-disagreement"):
            journal.restore(rewrite(lines))

    def test_failure_withholding_recovery_and_attempt_bound(self):
        for exc, reason in ((ImportError("sensitive"), "dependency"),
                            (Withheld("unsupported-power-grid-model"), "dependency"),
                            (Withheld("native-disagreement"), "numerical-check"),
                            (RuntimeError("sensitive"), "calculation")):
            job = journal.Journal(model.parameters(method="pgm"))
            with patch.object(native, "solve", side_effect=exc) as solver:
                first = b"".join(job.execute(solver=solver))
                self.assertEqual(job.state, "withheld")
                self.assertEqual(job.status()["reason"], reason)
                self.assertNotIn(b"sensitive", first)
                self.assertIsNone(journal.restore(first).result)
                second = b"".join(job.execute(retry=True, solver=solver))
                self.assertIsNone(journal.restore(second).result)
                with self.assertRaises(ValueError):
                    list(job.execute(retry=True))
            resumed = journal.restore(first)
            last = b"".join(resumed.execute(retry=True, solver=lambda grid, _: study.reference(grid)))
            self.assertTrue(last.startswith(first))
            self.assertEqual(journal.restore(last).state, "completed")

    def test_mid_study_failure_preserves_prefix_and_withholds_results(self):
        job = journal.Journal(model.parameters())
        with patch.object(study, "screen", side_effect=ArithmeticError):
            raw = b"".join(job.execute())
        self.assertIsNone(journal.restore(raw).result)
        self.assertEqual(job.status()["reason"], "screen")
        job = journal.Journal(model.parameters(method="pgm"))

        def varying(grid, plan):
            if len(job.rows) >= 10:
                raise RuntimeError("private")
            return study.reference(grid)

        raw = b"".join(job.execute(solver=varying))
        self.assertEqual(job.status()["samples_seen"], 10)
        self.assertNotIn(b"private", raw)
        self.assertIsNone(journal.restore(raw).result)
        with self.assertRaises(ValueError):
            job.review("acknowledge", "limitations-read", "0" * 64)

    def test_review_is_bound_once_and_grants_nothing(self):
        original, raw, _ = completed()
        for choice, reasons in journal.RESPONSES.items():
            job = journal.restore(raw, original.head)
            job.review(choice, reasons[0], model.digest(original.result))
            reviewed = journal.restore(b"".join(job.events), job.head)
            self.assertEqual(reviewed.status()["decision"], choice)
            self.assertEqual(reviewed.result, original.result)
            self.assertFalse(reviewed.result["operational_authority"])
            self.assertFalse(reviewed.result["engineering_signoff"])
            with self.assertRaises(ValueError):
                job.review(choice, reasons[0], model.digest(original.result))
        for pair in (("approve", "operate"), ("defer", "assumptions"), ("challenge", "secret")):
            with self.assertRaises(ValueError):
                original.review(*pair, model.digest(original.result))
        with self.assertRaises(ValueError):
            original.review("defer", "independent-check", "0" * 64)


def cli(args, raw=b""):
    stream = BytesIO()
    with patch.object(sys, "stdout") as out, patch.object(sys, "stdin") as src, \
            redirect_stderr(StringIO()) as errors:
        out.buffer, src.buffer = stream, BytesIO(raw)
        code = main(args)
    return code, stream.getvalue(), errors.getvalue()


class Command(unittest.TestCase):
    def test_inspect_exact_inputs_without_solving(self):
        with patch.object(native, "solve", side_effect=AssertionError) as solve:
            code, raw, _ = cli(["plan", "--method", "pgm"])
            solve.assert_not_called()
        self.assertEqual(code, 0)
        plan = decode(raw)
        self.assertEqual(model.digest(plan["snapshot"]), plan["study_sha256"])
        job, _, _ = completed("pgm")
        self.assertEqual(job.study_id, plan["study_sha256"])
        for case, row in zip(plan["cases"], job.result["rows"], strict=True):
            self.assertEqual(model.digest(case), row["case_sha256"])
            self.assertEqual(model.digest(case["grid"]), row["grid_sha256"])

    def test_submit_execute_review_replay(self):
        code, submission, _ = cli(["submit"])
        self.assertEqual(code, 0)
        head = decode(submission)["sha256"]
        code, raw, _ = cli(["execute", "--head", head], submission)
        self.assertEqual(code, 0)
        self.assertEqual(raw, cli(["run", "--format", "events"])[1])
        status = decode(cli(["status"], raw)[1])
        self.assertEqual(status["observed"], "completed")
        code, reviewed, _ = cli(["review", "--head", status["head_sha256"],
                                  "--result", status["result_sha256"], "--decision", "defer", "--reason", "independent-check"], raw)
        self.assertEqual(code, 0)
        self.assertTrue(reviewed.startswith(raw))
        head = decode(cli(["status"], reviewed)[1])["head_sha256"]
        self.assertEqual(cli(["replay", "--head", head], reviewed), cli([]))
        code, replayed, _ = cli(["replay", "--head", head, "--format", "json"], reviewed)
        self.assertEqual(code, 0)
        self.assertEqual(model.digest(decode(replayed)), status["result_sha256"])

    def test_failures_do_not_leak_or_render_partial_reports(self):
        job, raw, _ = completed()
        for args in (["live"], ["run", "--method", "secret"], ["run", "--compute-kw", "801"],
                     ["run", "--method=pgm", "--method", "reference"],
                     ["status", "--expect-study", "0" * 64],
                     ["run", "--expect-study", "0" * 64], ["run", "--format", "shell"],
                     ["review", "--head", job.head, "--decision", "approve", "--reason", "secret"],
                     ["execute", "--head", job.head], ["replay"], ["retry", "--head", job.head]):
            code, out, err = cli(args, raw)
            self.assertEqual((code, out), (2, b""))
            self.assertNotIn("secret", err)
        with patch.object(native, "solve", side_effect=AssertionError) as external:
            for fmt in ("table", "html", "json", "events"):
                code, out, err = cli(["run", "--method", "pgm", "--format", fmt])
                self.assertEqual(code, 2)
                self.assertNotIn("secret", err)
                if fmt == "events":
                    self.assertEqual(journal.restore(out).state, "withheld")
                else:
                    self.assertEqual(out, b"")
            external.assert_not_called()

    def test_readable_offline_reports(self):
        job, _, _ = completed()
        page = report.html(job.result)
        self.assertIn("default-src 'none'", page)
        for term in ("<script", "<form", "<iframe", "http:", "https:", "src=", "href="):
            self.assertNotIn(term, page)
        self.assertEqual(page.count('scope="row"'), 48)
        self.assertIn('aria-labelledby="s-title s-desc"', page)
        self.assertIn("112.430 A", page)
        self.assertNotIn("unsafe-inline", page)
        self.assertEqual(page.count("<circle"), 3)
        for render in (page, report.table(job.result)):
            for term in ("102.2%", "32 above rating", "No source", "650 kvar", "0.95 pu",
                         job.study_id, model.digest(job.result)):
                self.assertIn(term, render)
