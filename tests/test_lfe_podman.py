"""Linux launcher checks with synthetic inspection data and no host runtime."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lfe import oci, podman, reference, runtime, study, worker
from lfe.catalog import encode, identity


class PodmanTests(unittest.TestCase):
    def setUp(self):
        self.find_parent = podman.delegated
        patcher = patch.object(podman, "delegated", return_value="/group")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.key = "cds-customer-data"
        self.identifier = "1" * 64
        self.pin = dict(architecture="amd64", index="sha256:" + "2" * 64, manifest="sha256:" + "3" * 64)
        self.runtime = cfg = oci.config(self.key)
        host = dict(NetworkMode="none", PublishAllPorts=False, PortBindings={}, Privileged=False,
                    ReadonlyRootfs=True, SecurityOpt=["no-new-privileges"], CapAdd=[], Binds=[],
                    Devices=[], VolumesFrom=None, GroupAdd=[], PidMode="private", UTSMode="private",
                    IpcMode="private", DeviceRequests=None, CgroupManager="cgroupfs", CgroupParent="/group",
                    Tmpfs={"/tmp": "rw,nosuid,nodev,exec,mode=1777,size=512m,rprivate,tmpcopyup"},
                    Memory=1024**3, MemorySwap=1024**3, PidsLimit=1024, CpuPeriod=100000, CpuQuota=100000)
        current = dict(User="65532:65532", Tty=False, WorkingDir=cfg["WorkingDir"], Volumes=None,
                       Hostname="mog-worker", Labels={podman.OWNER: "owner"},
                       Env=[*cfg["Env"], "container=podman", "HOSTNAME=mog-worker", "TERM=xterm"])
        self.info = dict(Id="4" * 64, Image=self.identifier, ImageDigest=self.pin["index"], Name="guest",
                         State=dict(Status="created", Running=False), Path=cfg["Entrypoint"][0],
                         Args=cfg["Entrypoint"][1:] + cfg["Cmd"], Mounts=[], EffectiveCaps=None,
                         BoundingCaps=None, Config=current, HostConfig=host)

    def inspect(self, data):
        podman.inspect(data, self.identifier, self.pin, self.runtime, self.runtime["Cmd"], 1024)

    def test_offline_launch_flags_and_resolved_settings(self):
        flags = podman.options("guest", "owner", 1024, False)
        for flag in ("--network=none", "--pull=never", "--cap-drop=all", "--read-only",
                     "--security-opt=no-new-privileges", "--http-proxy=false"):
            self.assertIn(flag, flags)
        self.assertNotIn("--interactive", flags)
        self.assertIn("--interactive", podman.options("guest", "owner", 1024, True))
        self.inspect(self.info)
        older = deepcopy(self.info)
        del older["HostConfig"]["DeviceRequests"]
        self.inspect(older)
        changes = {"HostConfig.DeviceRequests": [{"Count": 1}], "Image": "other", "ImageDigest": "other", "Mounts": [{}], "EffectiveCaps": ["extra"],
                   "BoundingCaps": ["extra"], "State.Running": True, "Config.User": "0", "Config.Tty": True,
                   "Config.Env": self.info["Config"]["Env"] + ["EXTRA=1"], "Path": "other", "Args": [],
                   "HostConfig.PidMode": "host", "HostConfig.NetworkMode": "bridge",
                   "HostConfig.IpcMode": "host", "HostConfig.CpuQuota": 0, "HostConfig.MemorySwap": -1,
                   "HostConfig.CgroupParent": "/other", "HostConfig.SecurityOpt": [], "HostConfig.Devices": [{}],
                   "HostConfig.Tmpfs": {}, "HostConfig.PidsLimit": 0, "HostConfig.ReadonlyRootfs": False}
        for field, value in changes.items():
            data = deepcopy(self.info)
            cursor = data
            *path, key = field.split(".")
            for part in path:
                cursor = cursor[part]
            cursor[key] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.inspect(data)

    def test_check_rootless_and_empty_store_before_loading(self):
        with TemporaryDirectory() as temp:
            work = Path(temp).resolve()
            store = podman.Store(work, work / "runtime")
            self.assertNotIn("HTTP_PROXY", store.env)
            state = dict(host=dict(security=dict(rootless=True, seccompEnabled=True),
                                   cgroupVersion="v2", cgroupManager="cgroupfs"),
                         store=dict(graphRoot=str(store.graph), runRoot=str(store.run), graphDriverName="vfs",
                                    imageStore=dict(number=0), containerStore=dict(number=0)))
            with patch.object(store, "command") as cmd:
                cmd.return_value = encode(state)
                store.check()
                for obj, key, value in [(state["host"]["security"], "rootless", False),
                                        (state["host"]["security"], "seccompEnabled", False),
                                        (state["store"]["imageStore"], "number", 1),
                                        (state["store"], "graphRoot", "other")]:
                    with patch.dict(obj, {key: value}), self.assertRaises(ValueError):
                        cmd.return_value = encode(state)
                        store.check()

    def test_no_cleanup_of_unowned_container(self):
        with TemporaryDirectory() as temp:
            work = Path(temp).resolve()
            store = podman.Store(work, work / "runtime")
            with patch.object(store, "command", side_effect=[b"guest\n", encode([self.info])]) as cmd:
                with self.assertRaisesRegex(ValueError, "wrong-owner"):
                    store.cleanup("guest", "another-owner", self.identifier)
                self.assertEqual([c.args[0] for c in cmd.call_args_list], ["ps", "container"])

    def test_root_or_unsupported_platform_never_reaches_the_runtime(self):
        with patch.object(podman.sys, "platform", "linux"), patch.object(podman.os, "getuid", return_value=0), \
                patch.object(podman.os, "geteuid", return_value=0), patch.object(podman.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "linux-user-required"):
                podman.available()
            run.assert_not_called()
        with patch.object(podman.sys, "platform", "linux"), patch.object(podman.os, "getuid", return_value=1000), \
                patch.object(podman.os, "geteuid", return_value=1000), \
                patch.object(podman.platform, "machine", return_value="other"):
            with self.assertRaisesRegex(ValueError, "unsupported-platform"):
                podman.available()

    def test_delegation_requires_all_controllers_and_a_writable_ancestor(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            groups = root / "groups"
            parent = groups / "runner"
            (parent / "leaf").mkdir(parents=True)
            proc = root / "membership"
            proc.write_text("0::/runner/leaf\n")
            controls = parent / "cgroup.subtree_control"
            controls.write_text("cpu memory pids\n")
            with patch.object(podman, "GROUPS", groups), patch.object(podman, "Path", return_value=proc):
                self.assertEqual(self.find_parent(), "/runner")
                with patch.object(podman.os, "access", return_value=False):
                    with self.assertRaisesRegex(ValueError, "delegated-cgroup-required"):
                        self.find_parent()
                controls.write_text("memory pids\n")
                with self.assertRaisesRegex(ValueError, "delegated-cgroup-required"):
                    self.find_parent()
                proc.write_text("0::/\n")
                with self.assertRaisesRegex(ValueError, "delegated-cgroup-required"):
                    self.find_parent()
                proc.write_text("0::/../leaf\n")
                with self.assertRaisesRegex(ValueError, "invalid-cgroup"):
                    self.find_parent()

    def test_cleanup_failure_withholds_a_successful_worker_result(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            store = podman.Store(folder, folder / "runtime")
            for replies, reason in [([b"", b"still here"], "guest-remains"),
                                    ([b"", b"", b"image", b"", b"still here"], "image-remains")]:
                with patch.object(store, "command", side_effect=replies), self.assertRaisesRegex(ValueError, reason):
                    store.cleanup("guest", "owner", self.identifier)

    def test_linux_uses_the_local_architecture_for_every_image(self):
        names = [self.key, "rtdip"]
        doc = study.template(names)
        rows = []
        for key in names:
            task = study.task(doc, key)
            rows.append(worker.receipt(identity(key, "amd64"), reference.answer(task), task))
        with TemporaryDirectory() as temp, patch.object(podman, "available", return_value="amd64"), \
                patch.object(runtime.release, "verify_image") as verify, \
                patch.object(podman, "execute", side_effect=rows) as execute:
            images = Path(temp).resolve()
            actual = runtime.run(names, study=doc, images=images, engine="podman")
            self.assertEqual(actual, rows)
            self.assertEqual([call.args for call in verify.call_args_list],
                             [(k, images / (k + ".tar"), "amd64") for k in names])
            self.assertEqual(execute.call_count, len(names))


if __name__ == "__main__":
    unittest.main()
