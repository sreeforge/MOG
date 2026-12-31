"""No host runtime or daemon is needed to test the execution boundary."""
from contextlib import nullcontext
from copy import deepcopy
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import call, patch

from lfe import apple, oci, runtime, study
from lfe.catalog import encode
from tests.lfe_fixtures import fixed, observations


class LocalRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.key = "arras"
        self.pin = dict(project=self.key, index="sha256:" + "1" * 64, manifest="sha256:" + "2" * 64)
        self.tag = "localhost/mog-lfe-arras:lab-" + "1" * 16
        self.runtime = oci.config(self.key)
        self.args = self.runtime["Cmd"]
        self.process = dict(user=dict(id=dict(uid=65532, gid=65532)), supplementalGroups=[], terminal=False,
                            workingDirectory=self.runtime["WorkingDir"], environment=self.runtime["Env"][:],
                            executable=self.runtime["Entrypoint"][0],
                            arguments=self.runtime["Entrypoint"][1:] + self.args)
        self.configuration = dict(
            id="one", labels={apple.OWNER: "test"}, image=dict(reference=self.tag, descriptor=dict(index=0,
                digest=self.pin["index"])), platform=dict(architecture="arm64", os="linux"),
            initProcess=self.process, mounts=deepcopy(apple.SCRATCH), capDrop=["ALL"], readOnly=True,
            networks=[], publishedPorts=[], publishedSockets=[], capAdd=[], ssh=False, virtualization=False,
            rosetta=False, useInit=False, resources=dict(cpus=1, memoryInBytes=1024**3))
        self.guest = dict(id="one", configuration=self.configuration, status=dict(state="stopped", networks=[]))

    def inspect(self, guest):
        apple.inspect(guest, self.tag, self.pin, self.args, 1024, self.runtime)

    def test_reject_wrong_runtime_before_create(self):
        with patch.object(apple.sys, "platform", "linux"), patch.object(apple, "command") as command:
            with self.assertRaises(ValueError):
                apple.execute(self.key, Path("unused"))
            command.assert_not_called()
        with patch.object(apple, "available"), patch.object(apple, "verify_image", return_value=self.pin), \
                patch.object(apple, "transient") as load:
            with self.assertRaises(ValueError):
                apple.execute("data-services", Path("unused"), {})
            with self.assertRaises(ValueError):
                apple.execute(self.key, Path("unused"), {"study": "wrong"})
            load.assert_not_called()

    def test_inspection_refuses_changed_execution_context(self):
        self.inspect(self.guest)
        changes = [
            ("status.state", "running"), ("status.startedDate", 1), ("status.networks", [{}]),
            ("configuration.networks", ["net"]), ("configuration.ssh", True),
            ("configuration.virtualization", True), ("configuration.dns", {}), ("configuration.mounts", []),
            ("configuration.resources", None), ("configuration.platform.architecture", "x86_64"),
            ("configuration.image.descriptor.digest", "wrong"), ("configuration.image.reference", "other"),
            ("configuration.platform.os", "darwin"), ("configuration.readOnly", False),
            ("configuration.publishedPorts", [1]), ("configuration.publishedSockets", ["test"]),
            ("configuration.capAdd", ["ALL"]), ("configuration.capDrop", []),
            ("configuration.rosetta", True), ("configuration.useInit", True),
            ("configuration.resources.cpus", 2), ("configuration.resources.memoryInBytes", 0),
            ("configuration.initProcess.environment", ["test"]), ("configuration.initProcess.arguments", []),
            ("configuration.initProcess.executable", "test"), ("configuration.initProcess.workingDirectory", "/"),
            ("configuration.initProcess.user.id.uid", 0), ("configuration.initProcess.user.id.gid", 0),
            ("configuration.initProcess.supplementalGroups", [1]), ("configuration.initProcess.terminal", True),
        ]
        for path, value in changes:
            guest = deepcopy(self.guest)
            row = guest
            *parents, field = path.split(".")
            for key in parents:
                row = row[key]
            if field == "resources":
                del row["resources"]
            else:
                row[field] = value
            with self.subTest(path=path), self.assertRaises((ValueError, KeyError)):
                self.inspect(guest)

    def test_preexisting_tags_and_unrelated_guests_are_preserved(self):
        with patch.object(apple, "tags", return_value={self.tag}), patch.object(apple, "command") as command:
            with self.assertRaises(ValueError):
                with apple.transient(Path("never"), self.pin):
                    self.fail()
            command.assert_not_called()
        with patch.object(apple, "present", return_value=True), patch.object(apple.time, "sleep"), \
                patch.object(apple, "command", return_value=encode([self.guest])) as command:
            with self.assertRaisesRegex(ValueError, "wrong-owner"):
                apple.cleanup("one", "not-the-owner")
            command.assert_called_once_with("inspect", "one")

    def test_cleanup_after_execution_failure_and_changed_tag(self):
        with patch.object(apple, "tags", side_effect=[set(), {self.tag}, set()]), \
                patch.object(apple, "command", side_effect=[self.tag.encode(), b"[]", b""]) as cmd, \
                patch.object(apple, "loaded") as loaded:
            with self.assertRaisesRegex(ValueError, "worker-failed"):
                with apple.transient(Path("one.tar"), self.pin):
                    raise ValueError("worker-failed")
            self.assertEqual(loaded.call_args_list, [call(self.tag, self.pin)] * 2)
            self.assertEqual(cmd.call_args_list[-1], call("image", "delete", self.tag, timeout=120))
        with patch.object(apple, "tags", side_effect=[set(), {self.tag}]), \
                patch.object(apple, "command", return_value=self.tag.encode()) as cmd, \
                patch.object(apple, "loaded", side_effect=[None, ValueError("changed-image")]):
            with self.assertRaisesRegex(ValueError, "changed-image"):
                with apple.transient(Path("one.tar"), self.pin):
                    pass
            self.assertEqual(cmd.call_count, 1)

    def test_subprocess_environment_and_timeout(self):
        with patch.dict(os.environ, MOG_TEST_OTHER="other"), patch.object(subprocess, "run") as command:
            command.return_value = subprocess.CompletedProcess([], 0, stdout=b"ok")
            self.assertEqual(apple.command("version"), b"ok")
            self.assertNotIn("MOG_TEST_OTHER", command.call_args.kwargs["env"])
            self.assertEqual(command.call_args.kwargs["stdin"], subprocess.DEVNULL)
            command.side_effect = subprocess.TimeoutExpired(["version"], 5)
            with self.assertRaisesRegex(ValueError, "runtime-timeout"):
                apple.command("version", timeout=5)

    def test_failed_preflight_never_starts_guest(self):
        with patch.object(apple, "available"), patch.object(apple, "verify_image", return_value=self.pin), \
                patch.object(apple, "transient", return_value=nullcontext(self.tag)), \
                patch.object(apple, "present", return_value=False), \
                patch.object(apple.secrets, "token_hex", side_effect=["one", "owner"]), \
                patch.object(apple, "command", return_value=b"mog-study-one\n") as cmd, \
                patch.object(apple, "owned", return_value=self.guest), \
                patch.object(apple, "cleanup") as cleanup:
            self.guest["status"]["networks"].append({})
            with self.assertRaises(ValueError):
                apple.execute("arras", Path("test"))
            self.assertEqual(cmd.call_count, 1)
            self.assertEqual(cmd.call_args.args[0], "create")
            cleanup.assert_called_once_with("mog-study-one", "owner")


class ExecutionTests(unittest.TestCase):
    def test_refuse_unknown_engine_or_ambiguous_image_source(self):
        for options in (dict(engine="other"), dict(engine="apple"),
                        dict(engine="apple", images="a", cache="b")):
            with self.assertRaises(ValueError):
                runtime.run(["arras"], **options)

    def test_bad_archive_blocks_entire_selection_before_any_run(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(apple, "available"), \
                patch.object(apple, "execute") as launch, \
                patch.object(runtime.release, "verify_image", side_effect=[{}, ValueError("archive")]):
            with self.assertRaisesRegex(ValueError, "archive"):
                runtime.run(["arras", "rtdip"], images=Path(folder).resolve(), engine="apple")
            launch.assert_not_called()

    def test_apple_runner_routes_verified_data_and_withholds_bad_steps(self):
        names = ["arras", "rtdip", "cds-customer-data"]
        doc = study.template(names, alternate=True)
        rows = {r["project"]: r for r in observations(doc)}
        with tempfile.TemporaryDirectory() as folder, patch.object(apple, "available"), \
                patch.object(runtime.release, "verify_image"), patch.object(apple, "execute") as launch:
            def execute():
                return runtime.run(names, images=Path(folder).resolve(), engine="apple", study=doc)
            launch.side_effect = lambda key, archive, task: rows[key]
            result = execute()
            self.assertEqual([r["project"] for r in result], names[::-1])
            self.assertEqual(launch.call_args.args[2]["parameters"]["energy_kwh"], 2300)
            launch.reset_mock()
            rows["rtdip"]["result"]["energy_kwh"] += 1
            with self.assertRaises(ValueError):
                execute()
            self.assertEqual(launch.call_count, 2)

    def test_cache_runner_discards_temporary_archives(self):
        names = ["arras", "rtdip"]
        with tempfile.TemporaryDirectory() as folder, patch.object(apple, "available"), \
                patch.object(runtime.release, "release"), patch.object(runtime.release, "package"), \
                patch.object(runtime.supply, "prepare") as audit, \
                patch.object(apple, "execute", side_effect=fixed(names)):
            cache = Path(folder).resolve()
            self.assertEqual(runtime.run(names, engine="apple", cache=cache), fixed(names))
            audit.assert_called_once_with(names, cache, arch="arm64")
            self.assertEqual(list(cache.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
