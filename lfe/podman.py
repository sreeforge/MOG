"""Offline local execution via a trusted, rootless Linux Podman installation."""
from pathlib import Path
import os
import platform
import re
import secrets
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from .catalog import decode, recipe, require, sha
from .invocation import invocation
from .kubernetes import scratch
from .oci import config
from .release import verify_image

TOOL = Path("/usr/bin/podman")
GROUPS = Path("/sys/fs/cgroup")
OWNER = "io.mog.synthetic.owner"
CONTROLLERS = {"pids", "memory", "cpu"}
IDENTIFIER = re.compile(r"[0-9a-f]{64}")


def delegated():
    """Find existing CPU, memory and PID delegation. Never change the host hierarchy."""
    line, = Path("/proc/self/cgroup").read_text().splitlines()
    require(line.startswith("0::/"), "unified-cgroup-required")
    current = GROUPS / line[4:]
    require(current.resolve() == current and current.is_relative_to(GROUPS), "invalid-cgroup")
    for parent in current.parents:
        if parent == GROUPS or not parent.is_relative_to(GROUPS):
            break
        control = parent / "cgroup.subtree_control"
        if (parent.stat().st_uid == os.getuid() and os.access(parent, os.W_OK)
                and CONTROLLERS <= set(control.read_text().split())):
            return "/" + str(parent.relative_to(GROUPS))
    raise ValueError("delegated-cgroup-required")


def available():
    require(sys.platform == "linux" and os.getuid() == os.geteuid() != 0, "linux-user-required")
    arch = {"aarch64": "arm64", "x86_64": "amd64"}.get(platform.machine())
    require(arch is not None, "unsupported-platform")
    info = TOOL.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            "system-podman-required")
    run = Path("/run/user") / str(os.getuid())
    require(run.resolve() == run and run.is_dir() and run.stat().st_uid == os.getuid()
            and not run.stat().st_mode & 0o077, "user-runtime-directory-required")
    delegated()
    return arch


def image_id(archive, pin):
    """Podman addresses local images with the configuration digest."""
    with tarfile.open(archive, "r:") as layout:
        with layout.extractfile("blobs/sha256/" + pin["manifest"][7:]) as stream:
            data = stream.read(16385)
    require("sha256:" + sha(data) == pin["manifest"], "local-manifest")
    digest = decode(data, 16384)["config"]["digest"]
    require(digest.startswith("sha256:") and IDENTIFIER.fullmatch(digest[7:]), "image-configuration")
    return digest[7:]


class Store:
    """Use a new VFS graph and runtime state for this one worker only."""

    def __init__(self, folder, runtime):
        self.folder = folder
        self.graph = folder / "graph"
        self.run = runtime / "run"
        hooks = folder / "hooks"
        hooks.mkdir(mode=0o700)
        auth = folder / "auth.json"
        auth.write_text('{"auths":{}}')
        self.env = {"HOME": str(folder), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": str(folder),
                    "REGISTRY_AUTH_FILE": str(auth), "XDG_RUNTIME_DIR": str(runtime.parent)}
        self.base = [TOOL, "--root", self.graph, "--storage-driver", "vfs", "--runroot", self.run,
                     "--tmpdir", runtime / "tmp", "--events-backend", "none", "--hooks-dir", hooks,
                     "--cgroup-manager", "cgroupfs"]

    def command(self, *args, timeout=90, data=None):
        try:
            reply = subprocess.run([*self.base, *args], capture_output=True, input=data,
                                   stdin=subprocess.DEVNULL if data is None else None,
                                   cwd=self.folder, env=self.env, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ValueError("podman-timeout") from None
        require(reply.returncode == 0, "podman-failed")
        return reply.stdout

    def check(self):
        result = decode(self.command("info", "--format", "json"))
        host, store = result["host"], result["store"]
        require(host["security"]["rootless"] is True and host["security"]["seccompEnabled"] is True
                and host["cgroupVersion"] == "v2" and host["cgroupManager"] == "cgroupfs",
                "rootless-podman-required")
        require(store["graphRoot"] == str(self.graph) and store["runRoot"] == str(self.run)
                and store["graphDriverName"] == "vfs" and store["imageStore"]["number"] == 0
                and store["containerStore"]["number"] == 0, "private-store-required")

    def load(self, archive, identifier, pin):
        self.command("load", "--input", archive, timeout=720)
        info, = decode(self.command("image", "inspect", identifier))
        require(info["Id"] == identifier and info["Digest"] in (pin["index"], pin["manifest"])
                and any(item.endswith("@" + pin["manifest"]) for item in info["RepoDigests"])
                and info["Architecture"] == pin["architecture"] and info["Os"] == "linux",
                "unexpected-loaded-image")

    def owned(self, name, owner):
        obj, = decode(self.command("container", "inspect", name))
        require(obj["Name"] == name and obj["Config"]["Labels"][OWNER] == owner
                and IDENTIFIER.fullmatch(obj["Id"]), "wrong-owner")
        return obj

    def cleanup(self, name, owner, identifier):
        if name in self.command("ps", "-a", "--format", "{{.Names}}").decode().splitlines():
            obj = self.owned(name, owner)
            self.command("rm", "--force", "--time", "2", obj["Id"], timeout=180)
        require(not self.command("ps", "-aq").strip(), "guest-remains")
        if self.command("images", "-q").strip():
            self.command("rmi", identifier, timeout=360)
        require(not self.command("images", "-aq").strip(), "image-remains")


def options(name, owner, memory, interactive):
    return ["--name", name, "--label", OWNER + "=" + owner, "--hostname", "mog-worker",
            "--pull=never", "--network=none", "--no-hosts", "--http-proxy=false",
            "--cgroup-parent", delegated(), "--cgroups=no-conmon", "--security-opt=no-new-privileges",
            "--cap-drop=all", "--user", "65532:65532", "--read-only", "--read-only-tmpfs=false",
            "--tmpfs", f"/tmp:rw,nosuid,nodev,exec,mode=1777,size={scratch(memory)}m",
            "--pids-limit", "1024", "--cpus=1", "--memory", str(memory) + "m",
            "--memory-swap", str(memory) + "m", *(["--interactive"] if interactive else [])]


def inspect(obj, identifier, pin, runtime, argv, memory):
    """Match what Podman resolved, before allowing the container to start."""
    expected = runtime["Entrypoint"] + argv
    require(obj["Image"] == identifier and obj["ImageDigest"] in (pin["index"], pin["manifest"]), "unexpected-guest-image")
    require(obj["State"]["Status"] in ("configured", "created") and obj["State"]["Running"] is False,
            "unexpected-guest-state")
    require([obj["Path"], *obj["Args"]] == expected, "unexpected-command")
    require(not obj["EffectiveCaps"] and not obj["BoundingCaps"] and not obj["Mounts"],
            "unexpected-isolation")
    current, host = obj["Config"], obj["HostConfig"]
    require(current["User"] == "65532:65532" and current["Tty"] is False
            and current["WorkingDir"] == runtime["WorkingDir"] and not current["Volumes"],
            "unexpected-guest-identity")
    require(current["Hostname"] == "mog-worker"
            and sorted(current["Env"]) in (sorted([*runtime["Env"], "container=podman", "HOSTNAME=mog-worker", *term])
                                            for term in ([], ["TERM=xterm"])),
            "unexpected-environment")
    require(host["NetworkMode"] == "none" and host["PublishAllPorts"] is False and not host["PortBindings"]
            and host["Privileged"] is False and host["ReadonlyRootfs"] is True
            and host["SecurityOpt"] == ["no-new-privileges"] and not host["CapAdd"] and not host["Binds"]
            and not host["Devices"] and not host["VolumesFrom"] and not host["GroupAdd"]
            and host["PidMode"] == host["UTSMode"] == "private"
            and host["IpcMode"] in ("private", "shareable")
            # Podman 4.3 reports Devices and omits the separate DeviceRequests field.
            and host.get("DeviceRequests") in (None, [])
            and host["CgroupManager"] == "cgroupfs" and host["CgroupParent"] == delegated(),
            "unexpected-runtime-settings")
    required = f"rw,nosuid,nodev,exec,mode=1777,size={scratch(memory)}m"
    require(host["Tmpfs"] in ({"/tmp": required}, {"/tmp": required + ",rprivate,tmpcopyup"}),
            "unexpected-scratch")
    require(host["Memory"] == host["MemorySwap"] == memory * 1024**2 and host["PidsLimit"] == 1024
            and host["CpuPeriod"] == host["CpuQuota"] == 100000, "unexpected-runtime-limit")


def execute(key, archive, request=None, *, event=None):
    arch = available()
    row, lock = recipe(key, arch)
    pin = verify_image(key, archive, arch)
    identifier = image_id(archive, pin)
    memory = row["memory_mib"]
    runtime = config(key, "database" in lock)
    argv, data = invocation(key, row, runtime, request, event)
    name, owner = "mog-study-" + secrets.token_hex(10), secrets.token_hex(16)
    flags = options(name, owner, memory, data is not None)
    session = Path("/run/user") / str(os.getuid())
    with TemporaryDirectory(prefix="mog-podman-") as temp, TemporaryDirectory(prefix="mog-", dir=session) as run:
        store = Store(Path(temp), Path(run))
        store.check()
        try:
            store.load(archive, identifier, pin)
            created = store.command("create", *flags, identifier, *argv, timeout=180)
            info = store.owned(name, owner)
            require(created.strip() == info["Id"].encode(), "unexpected-container-id")
            inspect(info, identifier, pin, runtime, argv, memory)
            attach = ["--interactive"] if data is not None else []
            response = store.command("start", "--attach", *attach, info["Id"], data=data,
                                     timeout=row["deadline_seconds"])
            after = store.owned(name, owner)
            state = after["State"]
            require(after["Id"] == info["Id"] and state["Status"] in ("exited", "stopped")
                    and state["ExitCode"] == 0 and not state["OOMKilled"], "unsuccessful-run")
            return decode(response, 32768)
        finally:
            store.cleanup(name, owner, identifier)
