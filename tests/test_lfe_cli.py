"""Exercise the shell interface from a fresh interpreter. No downloads, images or cluster required."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from lfe import study, worker
from lfe.catalog import ROOT, decode, encode, identity
from tests.lfe_fixtures import observations


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.path = self.folder / "study.json"
        self.doc = study.template(["geisa", "everest", "citrineos"], alternate=True)
        self.path.write_bytes(encode(self.doc))
        self.selection = ("--study", self.path)

    def cli(self, *argv, data=b"", failure=False):
        result = subprocess.run([sys.executable, "-BS", "-m", "lfe", *argv], cwd=ROOT, input=data,
                                capture_output=True, timeout=45)
        if failure:
            self.assertEqual(result.returncode, 2, result)
            self.assertEqual(result.stdout, b"")
            error = decode(result.stderr)
            self.assertEqual(error["status"], "withheld")
            return error
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(len(result.stdout.splitlines()), 1)
        return decode(result.stdout)

    def test_command_guide_covers_the_cli_once_and_shows_valid_examples(self):
        from lfe.__main__ import arguments, COMMAND_GROUPS

        parser = arguments()
        guide = parser.format_help()
        self.assertIn("Choose projects", guide)
        self.assertNotIn("{trust-init,", guide)
        names = [key for group in COMMAND_GROUPS.values() for key in group.split()]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(sorted(names), sorted(parser._subparsers._group_actions[0].choices))
        examples = [line.split()[3:] for line in guide.splitlines() if line.startswith("  python3 -m lfe ")]
        self.assertEqual([parser.parse_args(argv).action for argv in examples], ["list", "template", "connections"])

    def test_catalog_to_template_to_plan(self):
        projects = self.cli("list", "--json")
        labs = self.cli("list", "--json", "--labs")
        self.assertEqual(len(projects), 42)
        self.assertEqual({x["id"] for x in labs} - {x["id"] for x in projects},
                         {"data-services", "hyphae-apis"})
        self.assertEqual(self.cli("template", "everest", "geisa", "citrineos", "--alternate"), self.doc)
        self.assertEqual(set(self.cli("parameters", *self.selection)), {"charge_ma"})
        links = self.cli("connections", *self.selection)
        self.assertEqual(links["routes"]["citrineos"], {"meter_w": "everest"})
        self.assertEqual(self.cli("task", "citrineos", *self.selection)["parameters"], {"meter_w": 1500})
        plan = self.cli("plan", "--arch", "amd64", *self.selection)
        self.assertEqual(plan["order"], links["order"])
        self.assertTrue(all(c["image"]["architecture"] == "amd64" for c in plan["components"]))
        self.assertEqual(self.cli("inventory", *self.selection)["specVersion"], "1.6")
        self.cli("plan", "everest", *self.selection, failure=True)
        self.cli("template", "data-services", failure=True)
        self.cli("template", "all", "arras", failure=True)

    def test_plan_and_independent_verification(self):
        args = (*self.selection, "--registry", "registry.invalid/mog", "--parallelism", "2")
        plan = self.cli("kubernetes", *args)
        self.assertEqual(self.cli("verify-plan", *args, data=encode(plan))["jobs"], 3)
        job = next(x for x in plan["items"] if x["kind"] == "Job")
        job["spec"]["suspend"] = False
        self.cli("verify-plan", *args, data=encode(plan), failure=True)
        self.cli("kubernetes", *args, "--arch", "amd64", "--parallelism", "0", failure=True)

    def test_verify_before_writing_and_restart(self):
        db = self.folder / "new.sqlite3"
        args = (*self.selection, "--database", db)
        records = observations(self.doc)
        data = b"".join(encode(r) + b"\n" for r in reversed(records))
        self.cli("enqueue", *args, data=data + b"{}\n", failure=True)
        self.assertFalse(db.exists())
        report = self.cli("compare", *self.selection, data=data)
        enqueued = self.cli("enqueue", *args, data=data)
        self.assertTrue(enqueued["inserted"])
        self.assertEqual(self.cli("enqueue", *args, data=data), dict(enqueued, inserted=False))
        pending = self.cli("pending", "--database", db)
        self.assertEqual(pending, [dict(event_id=enqueued["event_id"], comparison=report)])
        self.cli("compare", *self.selection, data=data + data, failure=True)
        self.cli("compare", *self.selection, data=b"\n" + data, failure=True)

    def test_two_platform_files_and_scenario(self):
        doc = study.template(["flexmeasures", "rtc-tools", "citylearn"])
        self.path.write_bytes(encode(doc))
        rows = observations(doc)
        for arch in ("arm64", "amd64"):
            wire = [worker.receipt(identity(r["project"], arch), r["result"],
                                   study.task(doc, r["project"])) for r in rows]
            (self.folder / arch).write_bytes(b"".join(encode(r) + b"\n" for r in wire))
        left, right = self.folder / "arm64", self.folder / "amd64"
        report = self.cli("parity", *self.selection, "--arm64", left, "--amd64", right)
        self.assertEqual(report["verification"], "reported-values-match")
        self.cli("parity", *self.selection, "--arm64", left, "--amd64", left, failure=True)
        review = self.cli("harbor", *self.selection, data=right.read_bytes())
        case = next(row for row in review["scenarios"] if row["scenario"] == "headroom")
        self.assertEqual((case["hours_with_gap"], case["maximum_gap_kw"]), (1, 3000))

    def test_failure_does_not_echo_bad_input_or_write_an_archive(self):
        self.path.write_bytes(b'{"projects":"PRIVATE","projects":[]}')
        error = self.cli("task", "everest", *self.selection, failure=True)
        self.assertNotIn(b"PRIVATE", encode(error))
        cache, output = self.folder / "empty", self.folder / "bundle"
        cache.mkdir()
        self.cli("audit", "cds-registration", "--cache", cache, failure=True)
        self.cli("build", "cds-registration", "--cache", cache, "--output", output, failure=True)
        self.assertFalse(output.exists())
        self.assertEqual(list(cache.iterdir()), [])
