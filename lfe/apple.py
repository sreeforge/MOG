"""One-at-a-time offline execution using Apple container on Apple silicon.

Requires a trusted local runtime with exclusive use of MOG's temporary tags.
No daemon is started here. No registry, saved credentials or host mounts are requested.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import platform
import secrets
import subprocess
import sys
import time

from .catalog import decode, recipe, require
from .invocation import command_output, invocation
from .oci import config
from .release import verify_image

TOOL = Path("/usr/local/bin/container")
OWNER = "io.mog.synthetic.owner"
SCRATCH = [{"destination": "/tmp", "source": "tmpfs", "options": [], "type": {"tmpfs": {}}}]


def available():
    require(sys.platform == "darwin" and platform.machine() == "arm64" and os.geteuid() != 0,
            "apple-silicon-user-required")
    require(TOOL.is_file() and TOOL.stat().st_uid == 0 and not TOOL.stat().st_mode & 0o022,
            "apple-container-required")


def command(*args, timeout=30, data=None):
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TMPDIR") if k in os.environ}
    env["PATH"] = "/usr/bin:/bin:/usr/local/bin"
    try:
        result = subprocess.run([TOOL, *args], env=env, capture_output=True, input=data,
                                stdin=subprocess.DEVNULL if data is None else None, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ValueError("runtime-timeout") from None
    return command_output(result, args, data, "runtime-failed")


def tags():
    entries = decode(command("image", "list", "--format", "json"), 32 * 1024**2)
    return {row["configuration"]["name"] for row in entries}


def present(name):
    return name.encode() in command("list", "--all", "--quiet").splitlines()


def loaded(tag, pin):
    image, = decode(command("image", "inspect", tag))
    cfg = image["configuration"]
    require(cfg["name"] == tag and cfg["descriptor"]["digest"] == pin["index"]
            and len(image["variants"]) == 1 and image["variants"][0]["digest"] == pin["manifest"],
            "unexpected-loaded-image")


@contextmanager
def transient(archive, pin):
    """Pre-existing images belong to their owner, even if their bytes are identical."""
    tag = "localhost/mog-lfe-" + pin["project"] + ":lab-" + pin["index"][7:23]
    require(tag not in tags(), "local-tag-already-exists")
    try:
        result = command("image", "load", "--input", str(archive), timeout=200)
        require(result.decode().strip() == tag, "unexpected-tag")
        loaded(tag, pin)
        yield tag
    finally:
        if tag in tags():
            loaded(tag, pin)
            require(tag.encode() not in command("list", "--all", "--format", "json"), "image-in-use")
            command("image", "delete", tag, timeout=120)
            require(tag not in tags(), "image-remains")


def owned(name, owner):
    row, = decode(command("inspect", name))
    cfg = row["configuration"]
    require(row["id"] == name == cfg["id"] and cfg["labels"].get(OWNER) == owner, "wrong-owner")
    return row


def inspect(row, tag, pin, argv, memory, runtime):
    state = row["status"]
    cfg = row["configuration"]
    proc = cfg["initProcess"]
    require(state["state"] == "stopped" and not state.get("startedDate") and state["networks"] == [],
            "unexpected-guest-state")
    require(cfg["image"]["reference"] == tag and cfg["image"]["descriptor"]["digest"] == pin["index"]
            and cfg["platform"]["architecture"] == "arm64" and cfg["platform"]["os"] == "linux",
            "unexpected-guest-image")
    require(cfg["mounts"] == SCRATCH and cfg["capDrop"] == ["ALL"] and cfg["readOnly"] is True
            and cfg.get("dns") is None and all(cfg[k] == [] for k in
                ("networks", "publishedPorts", "publishedSockets", "capAdd"))
            and all(cfg[k] is False for k in ("ssh", "virtualization", "rosetta", "useInit")),
            "unexpected-runtime-settings")
    require(cfg["resources"]["cpus"] == 1 and cfg["resources"]["memoryInBytes"] == memory * 1024**2,
            "unexpected-runtime-limit")
    require(proc["user"] == {"id": {"uid": 65532, "gid": 65532}} and not proc["terminal"]
            and proc["supplementalGroups"] == [] and proc["workingDirectory"] == runtime["WorkingDir"],
            "unexpected-guest-identity")
    require([proc["executable"], *proc["arguments"]] == runtime["Entrypoint"] + argv
            and sorted(proc["environment"]) == sorted(runtime["Env"]), "unexpected-process")


def cleanup(name, owner):
    for _ in range(10):
        if not present(name):
            return
        time.sleep(.2)
    if owned(name, owner)["status"]["state"] == "running":
        command("stop", "--time", "2", name)
    if present(name) and owned(name, owner)["status"]["state"] == "stopped":
        command("delete", name)
    require(not present(name), "guest-remains")


def execute(key, archive, request=None, *, event=None):
    """Check the stopped configuration and the runtime's resolved digest before each start."""
    available()
    row, lock = recipe(key)
    pin = verify_image(key, archive)
    memory = row["memory_mib"]
    runtime = config(key, "database" in lock)
    argv, data = invocation(key, row, runtime, request, event)
    attach = ["--interactive"] if data is not None else []
    with transient(archive, pin) as tag:
        name, owner = "mog-study-" + secrets.token_hex(10), secrets.token_hex(16)
        require(not present(name), "guest-exists")
        try:
            result = command(
                "create", "--rm", *attach, "--name", name, "--label", OWNER + "=" + owner,
                "--platform", "linux/arm64", "--network", "none", "--no-dns",
                "--read-only", "--cap-drop", "ALL", "--uid", "65532", "--gid", "65532",
                "--cpus", "1", "--memory", f"{memory}M", "--tmpfs", "/tmp", tag, *argv)
            require(result.decode().strip() == name, "unexpected-guest-name")
            inspect(owned(name, owner), tag, pin, argv, memory, runtime)
            response = command("start", "--attach", *attach, name, timeout=row["deadline_seconds"], data=data)
            return decode(response, 32768)
        finally:
            cleanup(name, owner)
