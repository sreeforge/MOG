"""Exercise the command boundaries in memory, retaining stdout and stderr separately."""
import io
import unittest
from unittest.mock import patch

from contingency import study as ac
from energy import __main__ as energy_cli, examples, feeder, optimization, study
from lfe.catalog import decode, encode
from review import __main__ as review_cli, core, readers


class Workflow(unittest.TestCase):
    def invoke(self, fn, args, data=b"", expected=0):
        incoming = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8")
        outgoing = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        errors = io.StringIO()
        with incoming, outgoing, patch("sys.stdin", incoming), patch("sys.stdout", outgoing), \
                patch("sys.stderr", errors):
            rc = fn(args)
            self.assertEqual(rc, expected, errors.getvalue())
            outgoing.flush()
            value = outgoing.buffer.getvalue()
            if expected:
                self.assertEqual(value, b"")
                self.assertIn("Withheld", errors.getvalue())
            return value, errors.getvalue().strip()

    def test_cli_round_trip_and_independent_handoff(self):
        request, key = self.invoke(energy_cli.main, ["example", "--example", "compute"])
        self.assertEqual(decode(request), examples.example("compute"))
        run, receipt = self.invoke(energy_cli.main, ["run", "--input", "--expect", key,
                                   "--as-of", str(examples.RECORDED), "--output", "json"], request)
        verify = ["replay", "--receipt", receipt, "--output", "json"]
        self.assertEqual(self.invoke(energy_cli.main, verify, run), (run, receipt))
        pkg, head = self.invoke(review_cli.main, ["open", "energy", "--actor", "first",
                               "--expected", receipt], run)
        at = str(examples.RECORDED + 1)
        proposal, one = self.invoke(review_cli.main, ["append", "propose", "retain-for-study",
                                    "--at", at, "--actor", "first", "--head", head], pkg)
        answer, two = self.invoke(review_cli.main, ["append", "respond", "challenge",
                                  "--at", at, "--actor", "other", "--head", one], proposal)
        brief = decode(self.invoke(review_cli.main, ["brief", "--at", at, "--head", two], answer)[0])
        self.assertFalse(brief["response_pending"] or brief["operational_authority"])
        self.assertEqual(brief["notes"], 2)
        for cmd, count in (("events", 3), ("lineage", 6)):
            batch = decode(self.invoke(review_cli.main, [cmd, "--head", two], answer)[0])
            self.assertEqual(len(batch), count)
            self.invoke(review_cli.main, [cmd, "--head", one], answer, 2)
        self.assertEqual(decode(answer)["artifact"], decode(run))

    def test_failures_withhold_entire_output(self):
        body = encode(examples.example())
        for cmd in (["run", "--expect", "0"*64, "--input"], ["optimize", "--input"],
                    ["check-ac", "--input"], ["run", "--input", "--input"],
                    ["run", "--input", "--as-of", "-10"]):
            self.invoke(energy_cli.main, cmd, body, 2)
        for raw in (body[:-2], b"[]", b'{"mode":"live"}', b" " * 61500, b"[["*80):
            self.invoke(energy_cli.main, ["run", "--input"], raw, 2)
        result = study.plan(examples.example())
        self.invoke(review_cli.main, ["open", "energy", "--expected", core.digest(result),
                    "--at", "1", "--expires", "100", "--actor", "x"], encode(result), 2)

    def test_separate_case_for_feasible_decisions_and_ac_observations(self):
        base = study.plan(examples.example("compute"))
        steps = base["selected"]["intervals"]
        decisions = [dict(charge_w=[b["charge_w"] for b in row["storage"]],
                          discharge_w=[b["discharge_w"] for b in row["storage"]],
                          solar_sale_w=sum(p["export_w"] for p in row["solar"])) for row in steps]
        economic = optimization.assessment(base, decisions)
        numeric = feeder.verify(base, solver=lambda grid, plan: ac.reference(grid))
        for record, kind in ((economic, "energy-economic"), (numeric, "energy-ac")):
            raw = encode(record)
            stamp = core.digest(record)
            package = readers.capture("energy", raw, stamp, None, None, "one")
            checked = readers.recover(encode(package), package["case"]["head"])
            binding = checked["case"]["base"]["binding"]
            self.assertEqual(binding["kind"], kind)
            self.assertEqual(binding["vertices"][-1]["sha256"], core.digest(base))
            self.assertEqual(checked["case"]["base"]["sources"], base["request"]["sources"])
            self.assertFalse(checked["artifact"]["execution_attested"])
            self.invoke(energy_cli.main, ["replay", "--receipt", stamp], raw)
            with self.assertRaises(ValueError):
                readers.capture("energy", raw, "0"*64, None, None, "one")

    def test_compare_two_exports_reproducibly_or_withhold(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from energy import alternatives, records

        a = examples.example("compute")
        b = examples.example("compute")
        b["assets"][-1]["maintenance"] = [True] * 8
        now = examples.RECORDED + 10
        left = records.capture(study.plan(a), "one", "ref")
        right = records.capture(study.plan(b), "two", "alt")
        with TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "case.json"
            path.write_bytes(encode(left))
            command = ["--reference", str(path), "--reference-head", left["case"]["head"],
                       "--head", right["case"]["head"], "--at", str(now)]
            raw = encode(right)
            output, key = self.invoke(alternatives.main, command, raw)
            result = decode(output)
            self.assertEqual(key, core.digest(result))
            self.assertFalse(result["operational_authority"] or result["engineering_signoff"])
            self.assertFalse(result["same_load_service"])
            self.assertEqual(result["delta"]["thermal_wh"], -left["artifact"]["selected"]["summary"]["thermal_wh"])
            self.assertEqual(result["delta"]["energy_w_min"]["unserved"],
                             sum(s["delta_w"]["unserved"] * 60 for s in result["intervals"]))
            self.assertEqual(self.invoke(alternatives.main, command + ["--receipt", key], raw), (output, key))
            self.invoke(alternatives.main, command + ["--receipt", "0"*64], raw, 2)
            self.invoke(alternatives.main, command, encode(left), 2)
            path.write_bytes(encode(right))
            self.invoke(alternatives.main, command, raw, 2)

    def test_compare_service_by_load_and_reject_incompatible_cases(self):
        from energy import alternatives, records

        def package(request):
            return records.capture(study.plan(request), "one", "scope")

        request = examples.example()
        a = package(request)
        at = examples.RECORDED
        self.assertTrue(alternatives.compare(a, a, at)["same_load_service"])
        request["assets"][0]["priority"] = 2
        result = alternatives.compare(a, package(request), at)
        self.assertFalse(result["same_load_service"])
        self.assertEqual(result["delta"]["energy_w_min"]["served"], 0)
        with self.assertRaisesRegex(ValueError, "different-calendar"):
            alternatives.compare(a, package(examples.example(interval=30)), at)
        request["policy"]["currency"] = "EUR"
        with self.assertRaisesRegex(ValueError, "different-currency"):
            alternatives.compare(a, package(request), at)
        with self.assertRaisesRegex(ValueError, "evidence-held"):
            alternatives.compare(a, a, examples.EXPIRES)
