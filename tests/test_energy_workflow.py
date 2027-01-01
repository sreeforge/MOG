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

    def test_linked_export_can_be_replayed_and_challenged_without_forking_original_notes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from energy import evidence, records
        base = study.plan(examples.example("compute"))
        package = records.capture(base, "first", "local")
        numeric = feeder.verify(base, solver=lambda grid, plan: ac.reference(grid))
        at = examples.RECORDED + 10
        original = package["case"]
        package["case"] = core.annotate(original, original["head"], "first", at,
                                         "propose", "request-evidence")
        head = package["case"]["head"]
        args = ["--head", head, "--at", str(at), "--actor", "one"]
        with TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "observations.json"
            path.write_bytes(encode(numeric) + b"\n")
            parts = ["--ac", str(path), "--ac-receipt", core.digest(numeric)]
            file, receipt = self.invoke(evidence.main, args + parts, encode(package))
            self.assertEqual(self.invoke(evidence.main, args + parts, encode(package)), (file, receipt))
            alias = path.with_name("alias")
            alias.symlink_to(path)
            for options in ([], parts[:2], parts[2:], parts + parts,
                            [*parts[:-1], "0"*64], ["--ac", str(alias), *parts[2:]]):
                self.invoke(evidence.main, args + options, encode(package), 2)
            self.invoke(evidence.main, args + parts, file, 2)
            self.invoke(evidence.main, ["--head", original["head"], *args[2:], *parts],
                        encode(package), 2)
            path.write_bytes(b" " * (evidence.MAX_FILE + 1))
            self.invoke(evidence.main, args + parts, encode(package), 2)
        root = readers.recover(file, receipt)
        self.assertEqual(root["artifact"]["original"], package)
        self.assertEqual(root["case"]["notes"], [])
        self.assertTrue(root["artifact"]["findings"]["original_response_pending"])
        view = decode(self.invoke(review_cli.main, ["read", "--head", receipt, "--at", str(at)], file)[0])
        self.assertIn(["ac", "checked-against", "original"], view["graph"]["edges"])
        self.assertNotIn("economic", [n["id"] for n in view["graph"]["vertices"]])
        self.assertFalse(view["engineering_signoff"] or view["operational_authority"])
        for fact in view["facts"]:
            value = root["artifact"]
            for key in fact["path"]:
                value = value[key]
            self.assertEqual(fact["value"], value)
        proposal, h1 = self.invoke(review_cli.main, ["append", "propose", "retain-for-study",
            "--head", receipt, "--at", str(at), "--actor", "one"], file)
        changed, h2 = self.invoke(review_cli.main, ["append", "respond", "challenge",
            "--head", h1, "--at", str(at), "--actor", "two"], proposal)
        self.assertEqual(readers.recover(changed, h2)["artifact"], root["artifact"])
        self.invoke(review_cli.main, ["read", "--head", receipt, "--at", str(at)], changed, 2)
        brief = decode(self.invoke(review_cli.main, ["brief", "--at", str(examples.EXPIRES),
            "--head", h2], changed)[0])
        self.assertEqual(brief["status"], "needs-evidence")
        self.assertEqual(len(brief["current_holds"]), 5)
        events = decode(self.invoke(review_cli.main, ["lineage", "--head", h2], changed)[0])
        self.assertEqual(len(events), 6)
        origin = decode(self.invoke(review_cli.main, ["lineage", "--head", head], encode(package))[0])
        self.assertIn(origin[-1]["outputs"][0], events[0]["inputs"])
        self.assertEqual(events[0]["inputs"], events[1]["inputs"])
        self.assertIn("ac-report/" + core.digest(numeric), [a["name"] for a in events[0]["inputs"]])
        self.assertEqual(events[1]["outputs"], events[2]["inputs"])

    def test_packet_replay_rejects_false_facts_and_reissued_origins(self):
        from copy import deepcopy
        from energy import evidence, records
        base = study.plan(examples.example("compute"))
        package = records.capture(base, "analyst", "local")
        numeric = feeder.verify(base, solver=lambda grid, plan: ac.reference(grid))
        checks = dict(ac=dict(report=numeric, receipt=core.digest(numeric)))
        with self.assertRaisesRegex(ValueError, "evidence-held"):
            evidence.assemble(package, checks, "reviewer", examples.EXPIRES)
        with self.assertRaisesRegex(ValueError, "clock-regressed"):
            evidence.assemble(package, checks, "reviewer", examples.RECORDED - 1)
        packet = evidence.assemble(package, checks, "reviewer", examples.RECORDED + 1)
        # A newly computed outer digest cannot legitimize incompatible evidence.
        for action in ("source", "scope", "stamp", "units", "receipt", "terminal", "summary",
                       "original", "nested", "authority"):
            value = deepcopy(packet)
            case = value["case"]
            artifact = value["artifact"]
            report = artifact["checks"]["ac"]
            if action == "source":
                case["base"]["sources"][0]["expires"] += 1
            elif action == "scope":
                case["base"]["scope"] = "different"
            elif action == "stamp":
                case["base"]["captured"] += 1
            elif action == "units":
                report["report"]["units"]["p"] = "MW"
                report["receipt"] = core.digest(report["report"])
            elif action == "receipt":
                report["receipt"] = "0" * 64
            elif action == "terminal":
                report["report"]["measurements"][0]["values"]["31"]["q_to"] += 1
                report["receipt"] = core.digest(report["report"])
            elif action == "summary":
                artifact["findings"]["original_ac_flagged"] = 0
            elif action == "original":
                artifact["original"]["artifact"]["selected"]["summary"]["cost_micro"]["net"] = 0
            elif action == "nested":
                artifact["original"] = packet
            else:
                artifact["operational_authority"] = True
            case["head"] = core.digest(case["base"])
            with self.subTest(action=action), self.assertRaises(ValueError):
                readers.recover(encode(value), case["head"])

    def test_packet_checks_are_independent_of_attachment_order(self):
        from energy import evidence, records
        base = study.plan(examples.example("compute"))
        package = records.capture(base, "local", "lab")
        steps = base["selected"]["intervals"]
        choices = [dict(charge_w=[b["charge_w"] for b in s["storage"]],
                        discharge_w=[b["discharge_w"] for b in s["storage"]],
                        solar_sale_w=sum(a["export_w"] for a in s["solar"])) for s in steps]
        feasible = optimization.assessment(base, choices)
        numeric = feeder.verify(base, solver=lambda grid, plan: ac.reference(grid))
        files = {k:dict(report=v, receipt=core.digest(v))
                 for k, v in (("economic", feasible), ("ac", numeric))}
        case = evidence.assemble(package, files, "observer", base["as_of"])
        other = evidence.assemble(package, dict(reversed(files.items())), "observer", base["as_of"])
        self.assertEqual(encode(case), encode(other))
        from review import lineage
        inputs = [item["name"] for item in next(lineage.events(case["case"]))["inputs"]]
        self.assertIn("economic-report/" + core.digest(feasible), inputs)
        self.assertIn("ac-report/" + core.digest(numeric), inputs)
        self.assertEqual(readers.recover(encode(case), case["case"]["head"]), case)
        bad = dict(feasible, original_sha256="d"*64)
        with self.assertRaisesRegex(ValueError, "different-baseline"):
            evidence.assemble(package, dict(files, economic=dict(report=bad, receipt=core.digest(bad))),
                              "observer", base["as_of"])
