from copy import deepcopy
from html.parser import HTMLParser
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agents import __main__ as cli
from agents import context, decision, deploy, evaluate, mcp, plan
from lfe import catalog, events, study
from lfe.catalog import decode, encode, sha
from tests.lfe_fixtures import observations

IMAGE = "registry.example.org/lab/agent@sha256:" + "1" * 64
BASE = "registry.example.org/lab/host@sha256:" + "2" * 64


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.study = study.template(["rtdip", "power-grid-model", "trolie"])
        self.records = observations(self.study)
        self.key, data = events.pack(self.study["projects"], self.records, study=self.study)
        self.doc = self.base / "doc.json"
        self.doc.write_bytes(encode(self.study))
        self.receipts = self.base / "records.jsonl"
        self.receipts.write_bytes(b"".join(encode(x) + b"\n" for x in self.records))
        self.event = self.base / "event"
        self.event.write_bytes(data)
        self.use_event = ["--event-file", str(self.event), "--event-id", self.key]
        self.use_records = ["--study", str(self.doc), "--records", str(self.receipts)]

    def invoke(self, *args, data=b"", code=0, entry=cli, text=False):
        output, err = StringIO(), StringIO()
        with (patch("sys.argv", ["mog", *args]), patch("sys.stdin") as src,
              patch("sys.stdout", output), patch("sys.stderr", err)):
            src.buffer = BytesIO(data)
            status = entry.main()
        self.assertEqual((status, bool(err.getvalue())), (code, bool(code)), repr(args)[:180])
        if code:
            self.assertEqual(output.getvalue(), "")
            self.assertNotIn(str(self.base), err.getvalue())
            return
        return output.getvalue() if text else decode(output.getvalue().encode())

    def test_checked_event_and_manual_review(self):
        local = self.invoke("context", *self.use_records)
        self.assertEqual(local, self.invoke("context", *self.use_event))
        self.assertEqual(local["inputs"]["comparison_sha256"], self.key)
        self.assertNotIn("receipts", local)
        east = self.invoke("nominate", "--east", "2", *self.use_event)
        west = self.invoke("nominate", "--west", "2", *self.use_records)
        file = self.base / "west.json"
        file.write_bytes(encode(west))
        report = self.invoke("review", *self.use_records, "--west-file", str(file), data=encode(east))
        self.assertEqual(report["outcome"], "rejected")
        digest = report["review_sha256"]
        self.assertEqual(report, self.invoke("replay", *self.use_event, "--expect", digest, data=encode(report)))
        note = self.invoke("note", "--outcome", "dismiss", "--expect", digest, *self.use_event, data=encode(report))
        self.assertEqual(note["review"], report)
        self.assertEqual(note.pop("note_sha256"), sha(encode(note)))
        self.invoke("replay", "--expect", digest, *self.use_event, data=encode(note), code=2)
        self.invoke("replay", "--expect", digest, data=encode(report), code=2)
        self.invoke("review", *self.use_event, data=encode(east), code=2)

    def test_planner_workflow_and_bad_input(self):
        joint = self.invoke("nominate", "--east", "1", "--west", "3")
        self.assertEqual(self.invoke("review", data=encode(joint))["outcome"], "review")
        self.assertIn("reference", self.invoke("review", "--table", data=encode(joint), text=True))
        self.assertIn("13 of 16", self.invoke("run", "--table", text=True))
        self.assertEqual(self.invoke("run", "--advisor", "tree")["proposal"]["advisor"], "tree")
        self.assertEqual(self.invoke("run", "--profile", "manual")["outcome"], "hold")
        for raw in (b"", b"true", b"a" * 4097, b'{"grant":1,"grant":2}', encode(dict(joint, role="admin"))):
            self.invoke("review", data=raw, code=2)
        self.invoke("nominate", code=2)
        for invalid in (self.use_event[:2], self.use_event[2:], self.use_records[:2],
                        [*self.use_event, *self.use_records], [*self.use_event, "--alternate"],
                        [*self.use_records, "--alternate"], ["--age-s", "-1"]):
            self.invoke("run", *invalid, code=2)
        self.event.write_bytes(self.event.read_bytes() + b"\n")
        self.invoke("run", *self.use_event, code=2)

    def test_report_checks_source_and_pair_links(self):
        class Check(HTMLParser):
            def __init__(self):
                super().__init__()
                self.links = []
                self.anchors = []
                self.initial = []
                self.unexpected = []

            def handle_starttag(self, tag, attrs):
                values = dict(attrs)
                if tag in {"script", "form", "iframe", "object", "img", "link", "base"}:
                    self.unexpected.append(tag)
                if any(k.startswith("on") for k in values):
                    self.unexpected.append("event")
                if tag == "a" and values["href"] != "#pairs":
                    self.links.append(values["href"])
                if tag == "section":
                    self.anchors.append("#" + values["id"])
                    if "first" in values["class"]:
                        self.initial.append(values["id"])

        for name in decision.ADVISORS:
            result = self.invoke("run", "--advisor", name, *self.use_records)
            page = self.invoke("report", "--expect", result["review_sha256"],
                               *self.use_event, data=encode(result), text=True)
            check = Check()
            check.feed(page)
            check.close()
            self.assertEqual(check.unexpected, [])
            self.assertEqual(set(check.anchors), set(check.links))
            self.assertEqual(len(set(check.anchors)), 16)
            self.assertEqual(len(check.initial), 1)
            choice = result["proposed"] or result["unchanged"]
            self.assertEqual(check.initial, [f"e{choice['east']}w{choice['west']}"])
            self.assertIn(result["review_sha256"], page)
            self.assertIn("-3.089", page)
            self.assertIn("Q2 current limit", page)
            self.assertIn("default-src 'none'", page)
            result["outcome"] = "<script>"
            self.invoke("report", *self.use_event, data=encode(result), code=2)
        for args in (["--profile", "revoked"], ["--age-s", "305"]):
            held = self.invoke("run", *args)
            page = self.invoke("report", *args, data=encode(held), text=True)
            self.assertIn("Study on hold", page)
            self.assertNotIn("<table", page)
        for args in (["--alternate"], ["--profile", "east-only"]):
            obj = self.invoke("run", "--advisor", "coincident", *args)
            page = self.invoke("report", *args, data=encode(obj), text=True)
            self.assertIn("Veto", page)

    def test_external_planner_evaluation(self):
        inventory = "3" * 64
        args = ["--host", "hermes", "--inventory", inventory]
        rows = []
        for index in (1, 177, 384):
            frame = evaluate.trial(index)
            self.assertEqual(self.invoke("context", "--trial", str(index)), frame.context())
            config = self.invoke("config", *args, "--trial", str(index))
            values = config["mcp_servers"]["mog"]["args"]
            launch = cli.arguments().parse_args(values[4:])
            self.assertEqual(cli.frame_for(launch), frame)
            item = decision.nomination(frame, "planner", {"east": 2, "west": 2},
                                       via="hermes", provenance=inventory)
            rows.append(encode(item) + b"\n")
            raw = plan.prepare(trial=index, requests=[item])
            self.assertEqual(plan.execute(raw, sha(raw)), decision.review(frame, requests=[item]))
        score = self.invoke("score", *args, data=b"".join(rows))
        self.assertEqual(score, self.invoke("score", *args, data=b"".join(reversed(rows))))
        self.assertEqual(score.pop("score_sha256"), sha(encode(score)))
        self.assertEqual(score["answered"], 3)
        self.assertEqual(score["outcomes"]["unanswered"], 381)
        self.assertEqual(sum(score["feasible_cases"].values()), 181)
        self.assertEqual(len(score["results"]), 384)
        bad = decode(rows[0])
        for changes in (dict(role="east"), dict(context_sha256="d" * 64),
                        dict(inventory_sha256="4" * 64), dict(via="openclaw"),
                        dict(slots={"east": 2, "west": 5}), dict(other=True)):
            self.invoke("score", *args, data=encode(dict(bad, **changes)), code=2)
        for raw in (b"", b"xx", rows[0] * 2, b"a" * 4097):
            self.invoke("score", *args, data=raw, code=2)
        for mix in (["--alternate"], ["--age-s", "1"], self.use_event):
            for command in ("context", "run"):
                self.invoke(command, "--trial", "2", *mix, code=2)
            self.invoke("config", *args, "--trial", "2", *mix, code=2)
        for trial in (0, -1, 385, True):
            with self.assertRaises(ValueError):
                plan.prepare(trial=trial)
        with self.assertRaises(ValueError):
            plan.prepare(trial=1, profile="revoked")

    def test_pair_two_hosts_preserves_common_failures_and_missing_answers(self):
        def submission(host, pin, trials):
            return b"".join(encode(decision.nomination(
                evaluate.trial(t), "planner", {"east": 2, "west": 2}, via=host, provenance=pin
            )) + b"\n" for t in trials)

        left = submission("hermes", "1" * 64, [64, 321, 129])
        other = self.base / "second.jsonl"
        other.write_bytes(submission("openclaw", "2" * 64, [130, 321, 64]))
        config = ["--host", "hermes", "--inventory", "1" * 64]
        args = ["compare", *config, "--other-host", "openclaw", "--other-inventory", "2" * 64,
                "--other-file", str(other)]
        report = self.invoke(*args, data=left)
        self.assertEqual(report.pop("comparison_sha256"), sha(encode(report)))
        self.assertEqual(report["left"]["score_sha256"],
                         self.invoke("score", *config, data=left)["score_sha256"])
        all_cases, viable = report["overall"], report["feasible_cases"]
        self.assertEqual((all_cases["cases"], viable["cases"]), (384, 181))
        self.assertEqual(all_cases["outcomes"]["unanswered"]["unanswered"], 380)
        for group, expected in ((all_cases, 2), (viable, 1)):
            self.assertEqual(group["both_answered"], expected)
            self.assertEqual(group["same_pair"], expected)
            self.assertEqual(group["same_veto"], expected)
            self.assertEqual(group["outcomes"]["vetoed"]["vetoed"], expected)
            self.assertEqual(sum(sum(row.values()) for row in group["outcomes"].values()), group["cases"])
        self.assertEqual(report["avoidable_veto_trials"], [321])
        self.assertFalse(report["operational_authority"])
        other.write_bytes(left)
        self.invoke(*args, data=left, code=2)

    def test_event_bytes_for_offline_clients(self):
        with (patch("sys.argv", ["mog", "event", *self.use_records]), patch("sys.stdout") as dst):
            dst.buffer = BytesIO()
            self.assertEqual(cli.main(), 0)
            self.assertEqual(dst.buffer.getvalue(), self.event.read_bytes())
            self.assertFalse(dst.write.called)

    def test_generated_launch_keeps_fixed_event(self):
        for host in decision.HOSTS:
            config = self.invoke("config", "--host", host, "--role", "east", *self.use_event)
            item = config["mcp_servers"]["mog"] if host == "hermes" else config["mcp"]["servers"]["mog"]
            args = cli.arguments().parse_args(item["args"][4:])
            self.assertEqual(cli.frame_for(args).comparison_sha256, self.key)
            self.assertEqual((args.command, args.host, args.role), ("mcp", host, "east"))
        self.assertEqual(self.invoke("sandbox", "--host", "nemoclaw-openclaw", "--image", BASE,
                                     "--endpoint", "https://example.org/v1", "--model", "trial",
                                     "--uid", "6de87f97-e6ee-43b0-a932-05ebf5009394")["kind"], "NemoClawConfig")

    def test_cli_stdio_entry_uses_no_other_output(self):
        req = dict(jsonrpc="2.0", id=1, method="tools/list", params={"_meta": {
            mcp.PREFIX + "protocolVersion": mcp.VERSION, mcp.PREFIX + "clientCapabilities": {}}})
        with (patch("sys.argv", ["mog", "mcp", "--host", "hermes", *self.use_event]),
              patch("sys.stdin") as src, patch("sys.stdout") as dst):
            src.buffer, dst.buffer = BytesIO(encode(req) + b"\n"), BytesIO()
            self.assertEqual(cli.main(), 0)
            reply = decode(dst.buffer.getvalue())
            self.assertFalse(dst.write.called)
        self.assertEqual(reply["id"], 1)
        self.assertEqual(reply["result"]["tools"], mcp.tools("planner"))

    def test_kubernetes_and_local_review_match(self):
        args = ["--image", IMAGE, "--arch", "arm64"]
        nominated = self.invoke("nominate", "--east", "2", "--west", "2", *self.use_records)
        file = self.base / "request.json"
        file.write_bytes(encode(nominated))
        args.extend(["--nomination", str(file)])
        expected = self.invoke("review", *self.use_event, data=encode(nominated))
        job = self.invoke("job", *args, *self.use_event, entry=deploy)
        self.assertEqual(job, self.invoke("job", *args, *self.use_records, entry=deploy))
        config, worker = job["items"][-2:]
        data = config["data"][plan.FILENAME].encode()
        fingerprint = worker["spec"]["template"]["spec"]["containers"][0]["args"][-1]
        self.assertEqual(fingerprint, sha(data))
        (self.base / plan.FILENAME).write_bytes(data)
        with patch.object(plan, "FOLDER", str(self.base)):
            self.assertEqual(self.invoke("batch", "--plan-sha256", fingerprint), expected)
            self.invoke("batch", "--plan-sha256", "0" * 64, code=2)
        checked = self.invoke("check-job", *args, *self.use_records, data=encode(job), entry=deploy)
        self.assertEqual(checked["bundle_sha256"], sha(encode(job)))
        self.assertTrue(checked["suspended"])
        for key in ("schedule", "image", "override", "plan", "token"):
            changed = deepcopy(job)
            spec = changed["items"][-1]["spec"]
            pod = spec["template"]["spec"]
            if key == "schedule":
                spec["suspend"] = False
            elif key == "image":
                pod["containers"][0]["image"] = BASE
            elif key == "override":
                pod["containers"][0]["args"] = ["run"]
            elif key == "plan":
                changed["items"][-2]["immutable"] = False
            else:
                pod["automountServiceAccountToken"] = True
            self.invoke("check-job", *args, *self.use_records, entry=deploy, data=encode(changed), code=2)
        self.invoke("job", *args, *self.use_event, *self.use_records, entry=deploy, code=2)
        self.invoke("job", *args, entry=deploy, code=2)


class PackagingTests(unittest.TestCase):
    def test_plan_canonical_bytes_recompute(self):
        for name in decision.ADVISORS:
            raw = plan.prepare(advisor=name)
            self.assertEqual(plan.execute(raw, sha(raw)), decision.review(context.fixture(), advisor=name))
            doc = decode(raw)
            doc["inputs"]["age_s"] += 1
            for data in (encode(doc), raw + b"\n", encode(dict(doc, extra=1))):
                with self.assertRaises(ValueError):
                    plan.execute(data, sha(data))
        for opts in (dict(age_s=True), dict(profile="other"), dict(event={}),
                     dict(advisor="neighbor", requests=[]), dict(alternate=1), dict(requests=[])):
            with self.assertRaises(ValueError):
                plan.prepare(**opts)

    def test_render_suspended_isolated_jobs(self):
        jobs = set()
        for arch in catalog.PYTHON:
            for name in decision.ADVISORS:
                raw = plan.prepare(advisor=name)
                objects = deploy.render(IMAGE, arch, raw)
                self.assertEqual(objects, deploy.render(IMAGE, arch, raw))
                resources = {r["kind"]: r for r in objects["items"]}
                self.assertEqual(set(resources), {"Namespace", "ResourceQuota", "LimitRange", "NetworkPolicy",
                                                  "ServiceAccount", "Role", "ConfigMap", "Job"})
                ns = resources["Namespace"]["metadata"]
                jobs.add(ns["name"])
                for kind, resource in resources.items():
                    if kind != "Namespace":
                        self.assertEqual(resource["metadata"]["namespace"], ns["name"])
                self.assertEqual(ns["labels"]["pod-security.kubernetes.io/enforce"], "restricted")
                self.assertTrue(resources["ConfigMap"]["immutable"])
                self.assertFalse(resources["ServiceAccount"]["automountServiceAccountToken"])
                self.assertEqual(resources["NetworkPolicy"]["spec"], {
                    "podSelector": {}, "ingress": [], "egress": [], "policyTypes": ["Ingress", "Egress"]})
                job = resources["Job"]["spec"]
                self.assertTrue(job["suspend"])
                self.assertEqual((job["parallelism"], job["backoffLimit"]), (1, 0))
                pod = job["template"]["spec"]
                self.assertEqual(pod["nodeSelector"]["kubernetes.io/arch"], arch)
                self.assertFalse(pod["automountServiceAccountToken"])
                self.assertEqual(pod["volumes"], [dict(name="plan", configMap=dict(name="study", defaultMode=0o444))])
                worker, = pod["containers"]
                self.assertEqual(worker["imagePullPolicy"], "Never")
                self.assertEqual(worker["command"], deploy.ENTRY)
                self.assertEqual(worker["args"], ["batch", "--plan-sha256", sha(raw)])
                self.assertTrue(worker["volumeMounts"][0]["readOnly"])
                self.assertTrue(worker["securityContext"]["readOnlyRootFilesystem"])
                self.assertFalse(worker["securityContext"]["allowPrivilegeEscalation"])
                self.assertEqual(worker["securityContext"]["capabilities"], {"drop": ["ALL"]})
                self.assertEqual(worker["resources"]["limits"], worker["resources"]["requests"])
        self.assertEqual(len(jobs), 2 * len(decision.ADVISORS))

    def test_image_names_and_inventory(self):
        for image in (None, "latest", "reg.io/demo:latest", BASE + " ", BASE.replace("2", "0"),
                      IMAGE.replace("1" * 64, "0" * 64), IMAGE + "\nFROM other"):
            with self.assertRaises(ValueError):
                deploy.render(image, "arm64", plan.prepare())
        self.assertEqual(deploy.host_recipe(IMAGE, BASE).splitlines(), [
            f"FROM {IMAGE} AS mog", f"FROM {BASE}", "COPY --from=mog --chown=0:0 /opt/mog/ /opt/mog/"])
        with self.assertRaises(ValueError):
            deploy.host_recipe(IMAGE, IMAGE)
        files = dict(deploy.application())
        self.assertIn("agents/entry.py", files)
        self.assertIn("agents/mcp.py", files)
        self.assertNotIn("agents/deploy.py", files)
        self.assertIn("lfe/amd64/inputs.json", files)
        self.assertIn("LICENSE", files)
        self.assertTrue(all(not p.startswith(("tests/", ".git/", "docs/")) for p in files))
        for name, content in files.items():
            self.assertEqual(content, (catalog.ROOT / name).read_bytes())
