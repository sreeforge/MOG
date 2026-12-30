"""Saved-evidence checks use generated records and never start containers."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from capacity import runtime_check as check


class RuntimeEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.manifest = root / "manifest.json"
        self.folder = root / "evidence"
        self.folder.mkdir()
        code = "print('fixture')"
        self.pin = hashlib.sha256(code.encode()).hexdigest()
        image = {"index": "sha256:" + "f"*64, "tag": "localhost/mog-transfer:lab-" + "f"*16,
                 "platform": {"os": "linux", "architecture": "arm64", "variant": "v8"}}
        self.manifest.write_text(json.dumps({"image": image}))
        self.probe = dict(cpus=2, cpu_max="100000 100000", memory_max="536870912",
                          uid=65532, gid=65532, ro=True, interfaces=["lo"], machine="aarch64",
                          caps=dict(CapEff="0"*16, CapPrm="0"*16, CapAmb="0"*16, CapBnd="0"*16,
                                    NoNewPrivs="1", Seccomp="2"))
        for label in ("probe", *check.CASES):
            case = self.folder / label
            case.mkdir()
            name = "fixture-" + label
            (case / "name").write_text(name)
            (case / "cleanup.log").write_text(f"verified absent {name}\n")
            if label == "probe":
                args = check.PREFIX + ["-c", code]
                result = 0, json.dumps(self.probe).encode(), b""
            else:
                args, result = check.arguments(label), check.expected(label)
            self.write_run(case, *result)
            proc = dict(arguments=args, user={"id": {"uid": 65532, "gid": 65532}}, terminal=False,
                        workingDirectory="/opt/mog", executable="/usr/local/bin/python3",
                        environment=["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8"],
                        rlimits=[], supplementalGroups=[])
            desc = dict(digest=image["index"], mediaType="application/vnd.oci.image.index.v1+json")
            config = dict(id=name, platform=image["platform"], initProcess=proc,
                          image=dict(descriptor=desc, reference=image["tag"]), capAdd=[],
                          capDrop=["ALL"], networks=[], mounts=[], sysctls={}, readOnly=True,
                          rosetta=False, ssh=False, virtualization=False, publishedPorts=[],
                          publishedSockets=[], useInit=False, runtimeHandler="container-runtime-linux",
                          resources=dict(cpus=1, memoryInBytes=512 * 1024**2))
            (case / "stopped.json").write_text(json.dumps(dict(
                id=name, configuration=config, status={"state": "stopped", "networks": []})))

    def write_run(self, folder, exit_code, out, err):
        record = dict(test=folder.name, exit=exit_code, stdout_bytes=len(out), stderr_bytes=len(err),
                      stdout_sha256=hashlib.sha256(out).hexdigest())
        (folder / "record.json").write_text(json.dumps(record))
        (folder / "stdout").write_bytes(out)
        (folder / "stderr").write_bytes(err)

    def compare(self):
        return check.compare(self.manifest, self.folder, self.pin)

    def cli(self, code):
        run = subprocess.run([sys.executable, "-B", "-S", "-m", "capacity.runtime_check",
                              self.manifest, self.folder, "--probe-sha256", self.pin],
                             cwd=Path(__file__).resolve().parents[1], capture_output=True)
        self.assertEqual(run.returncode, code, run.stderr)
        reply = json.loads(run.stdout)
        self.assertIs(reply["runtime_qualified"], False)
        self.assertIs(reply["origin_verified"], False)
        return reply

    def test_separate_limits_and_hardening(self):
        result = self.cli(0)
        self.assertEqual((result["affinity_cpus"], result["quota_cpus"]), (2, 1))
        self.assertEqual((result["replays"], result["negative_controls"]), (4, 1))
        self.probe["caps"].update(NoNewPrivs="0", Seccomp="0")
        self.write_run(self.folder / "probe", 0, json.dumps(self.probe).encode(), b"")
        self.assertEqual(self.cli(3)["hardening_gaps"],
                         ["NoNewPrivs-below-target", "Seccomp-below-target"])
        del self.probe["caps"]["Seccomp"]
        self.assertIn("Seccomp-unreported", self.compare_probe()["hardening_gaps"])

    def compare_probe(self):
        return check.probe_fields(json.dumps(self.probe).encode())

    def test_probe_rejection(self):
        with self.assertRaises(ValueError):
            check.compare(self.manifest, self.folder, "unapproved")
        for key, value in [("cpus", True), ("cpu_max", "max 100000"), ("ro", 1), ("uid", 0),
                           ("memory_max", "max"), ("machine", "other"), ("interfaces", ["lo", "eth0"])]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                check.probe_fields(json.dumps({**self.probe, key: value}).encode())
        self.probe["caps"]["CapAmb"] = "1"
        with self.assertRaises(ValueError):
            self.compare_probe()

    def test_swapped_result_even_with_new_hash(self):
        self.write_run(self.folder / "reserve", *check.expected("low"))
        self.assertEqual(self.cli(2)["status"], "withheld")

    def test_negative_control_and_cleanup(self):
        invalid = self.folder / "invalid"
        self.write_run(invalid, 0, b"", b"")
        with self.assertRaises(ValueError):
            self.compare()
        self.write_run(invalid, *check.expected("invalid"))
        (invalid / "cleanup.log").write_text("verified absent unrelated\n")
        with self.assertRaises(ValueError):
            self.compare()

    def test_config_drift(self):
        path = self.folder / "default" / "stopped.json"
        original = path.read_text()
        for field, value in [("mounts", ["data"]), ("publishedPorts", [80]), ("rosetta", True),
                             ("readOnly", False), ("image", {"reference": "another"}),
                             ("unreviewed", True)]:
            obj = json.loads(original)
            obj["configuration"][field] = value
            path.write_text(json.dumps(obj))
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.compare()

    def test_unexpected_or_missing_evidence(self):
        (self.folder / "default" / "stdout").write_bytes(b"x" * 65537)
        with self.assertRaises(ValueError):
            self.compare()
        (self.folder / "probe" / "name").unlink()
        self.assertEqual(self.cli(2)["status"], "withheld")
