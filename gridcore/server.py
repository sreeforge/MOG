"""Local supervisor hooks for a single MOG service. No listener until explicitly started."""
import asyncio
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import random
import secrets
import signal
import socket
import stat
import time

from lfe.catalog import decode, encode, require, sha
from . import http, inventory, local, metrics, settings, workspace

PORT = 8443
SOCKET = "status.sock"
MAX_AGE = 30


def log(event, **values):
    print(encode(dict(event=event, **values)).decode(), flush=True)


class State:
    """All state changes occur on the event loop. Only aggregate counts are exposed."""

    def __init__(self, clock=time.monotonic, emit=log, *, identity=None):
        self.clock = clock
        self.emit = emit
        self.active = self.delivery_errors = self.check_failures = self.requests = 0
        self.duration_ms = self.client_errors = self.server_errors = self.overloaded = 0
        self.healthy = self.draining = False
        self.last_check = None
        self.hold = "starting"
        self.details = {}
        self.started = self.last_report = clock()
        self.instance = secrets.token_hex(16)
        self.identity = identity
        self.success = [0] * (len(metrics.BOUNDS_MS) + 1)

    def ready(self):
        return self._ready(self.clock())

    def _ready(self, now):
        return (self.healthy and not self.draining and self.last_check is not None
                and 0 <= now - self.last_check < MAX_AGE)

    def storage(self, success, reason="storage", details=None):
        hold = None if success else reason
        self.details = {k: v for k, v in (details or {}).items()
                        if k in ("backend", "standby_required", "workspace_bytes", "free_bytes")}
        if not success:
            self.check_failures += 1
        if hold != self.hold:
            self.emit("storage", available=success, hold=hold)
        self.hold = hold
        self.last_check = self.clock()
        self.healthy = success

    def drain(self):
        if not self.draining:
            self.emit("drain", active=self.active)
            self.draining = True

    def record(self, status, duration, *, overloaded=False):
        # Count a capacity refusal in the same event-loop turn as its 503.
        self.requests += 1
        self.overloaded += int(overloaded)
        if 200 <= status < 400:
            self.success[bisect_left(metrics.BOUNDS_MS, duration * 1000)] += 1
        self.client_errors += int(400 <= status < 500)
        self.server_errors += int(500 <= status < 600)
        self.duration_ms += int(duration * 1000)

    def sample(self):
        """One process only. No request labels or management capability leave this socket."""
        require(self.identity is not None, "unbound-process")
        settings_pin, code_pin = self.identity
        now = self.clock()
        return dict(revision=metrics.SAMPLE, instance=self.instance,
                    settings_sha256=settings_pin, code_sha256=code_pin,
                    observed_ms=time.time_ns() // 1_000_000,
                    uptime_ms=int((now - self.started) * 1000),
                    success_bins=self.success.copy(), status=self._snapshot(now))

    def snapshot(self):
        return self._snapshot(self.clock())

    def _snapshot(self, now):
        # A single clock read keeps the readiness bit and the check age coherent
        # even if a sample lands exactly at the admission deadline.
        ready = self._ready(now)
        hold = "draining" if self.draining else self.hold
        return dict(revision="mog.service-status/v1", live=True, ready=ready,
                    draining=self.draining, active=self.active, requests=self.requests,
                    overloaded=self.overloaded,
                    storage=self.details.copy(),
                    duration_ms=self.duration_ms, client_errors=self.client_errors,
                    server_errors=self.server_errors, delivery_errors=self.delivery_errors,
                    storage_failures=self.check_failures, hold=None if ready else hold or "stale-check",
                    check_age_s=None if self.last_check is None else int(now - self.last_check))


async def monitor(app, state, stop):
    failures = 0
    while not stop.is_set():
        # Use a separate executor from the request queue. A database failure never
        # turns a responsive service into a liveness failure.
        try:
            details = await asyncio.get_running_loop().run_in_executor(None, app.ready)
        except Exception as exc:
            state.storage(False, exc.args[0] if isinstance(exc, local.Unready) else "storage",
                          app.metrics if isinstance(exc, local.Unready) else None)
            failures = min(4, failures + 1)
        else:
            state.storage(True, details=details)
            failures = 0
        if state.clock() - state.last_report >= 60:
            state.emit("summary", **state.snapshot())
            state.last_report = state.clock()
        delay = (2 ** (failures - 1) if failures else 6) + random.uniform(0, 1)
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass


@contextmanager
def control_directory(directory):
    root = Path(directory).absolute()
    require(root == root.resolve() and not root.is_relative_to(local.ROOT), "runtime-directory")
    root.mkdir(mode=0o700, exist_ok=True)
    local.private(root)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = root / SOCKET
        if path.exists() or path.is_symlink():
            attrs = path.lstat()
            require(stat.S_ISSOCK(attrs.st_mode) and attrs.st_uid == os.geteuid(), "runtime-busy")
            path.unlink()  # A previous process exited without closing its private socket.
        yield path
    finally:
        os.close(fd)


async def observe(state, reader, writer):
    try:
        command = await asyncio.wait_for(reader.readexactly(1), timeout=1)
        if command == b"D":
            state.drain()
        if command in (b"D", b"S") or (command == b"T" and state.identity is not None):
            writer.write(encode(state.sample() if command == b"T" else state.snapshot()) + b"\n")
            await writer.drain()
    except (asyncio.TimeoutError, OSError, asyncio.IncompleteReadError):
        pass
    finally:
        writer.close()


def probe(directory, kind):
    """Only accessible through an owner-only local socket, independent of mesh HTTP probes."""
    require(kind in ("live", "ready", "metrics", "sample", "drain"), "invalid-probe")
    path = local.private(directory) / SOCKET
    require(stat.S_ISSOCK(path.lstat().st_mode), "missing-status")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(2)
        sock.connect(str(path))
        sock.sendall({"drain": b"D", "sample": b"T"}.get(kind, b"S"))
        with sock.makefile("rb") as stream:
            value = decode(stream.readline(2049), 2048)
    if kind == "sample":
        require(value["revision"] == metrics.SAMPLE and value["status"]["live"] is True,
                "missing-sample")
        return value
    require(value["revision"] == "mog.service-status/v1" and value["live"] is True,
            "unhealthy")
    if kind == "ready":
        require(value["ready"] is True, "not-ready")
    if kind == "drain":
        require(value["draining"] is True, "not-draining")
    return value


async def listen(app, bindings, context, directory, *, inside=False, port=PORT, started=None,
                 identity=None):
    """SIGTERM stops admission. Let accepted transactions finish under the supervisor's deadline."""
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    state = State(identity=identity)
    tasks = set()

    def terminate():
        state.drain()
        stop.set()

    def quiet_error(loop, context):
        log("transport-failure")

    prior = loop.get_exception_handler()
    loop.set_exception_handler(quiet_error)
    loop.add_signal_handler(signal.SIGTERM, terminate)
    loop.add_signal_handler(signal.SIGINT, terminate)
    try:
        with control_directory(directory) as path, ThreadPoolExecutor(max_workers=2) as executor:
            handler = http.Handler(app, bindings, state, executor)

            def accept(reader, writer):
                task = loop.create_task(handler.handle(reader, writer))
                tasks.add(task)
                task.add_done_callback(tasks.discard)

            control = await asyncio.start_unix_server(
                lambda r, w: observe(state, r, w), path=str(path), limit=64, backlog=8)
            async with control:
                service = await asyncio.start_server(
                    accept, host="0.0.0.0" if inside else "127.0.0.1", port=port, ssl=context,
                    ssl_handshake_timeout=5, limit=http.MAX_HEADERS, backlog=16)
                async with service:
                    watch = loop.create_task(monitor(app, state, stop))
                    if started is not None:
                        started(service.sockets[0].getsockname()[1], terminate)
                    log("listening")
                    await stop.wait()
                    service.close()
                    await watch
                    if tasks:
                        await asyncio.gather(*list(tasks), return_exceptions=True)
                log("stopped", **state.snapshot())
    finally:
        loop.remove_signal_handler(signal.SIGTERM)
        loop.remove_signal_handler(signal.SIGINT)
        loop.set_exception_handler(prior)


def serve(bundle, directory, data, expected, inside):
    require(os.geteuid() != 0, "non-root-required")
    doc = settings.read(bundle, expected)
    tls = settings.transport(bundle)
    bindings = {c["sha256"]: c["subject"] for c in doc["clients"]}

    identity = sha(encode(doc)), inventory.fingerprint()

    def run(app):
        asyncio.run(listen(app, bindings, tls, directory, inside=inside, identity=identity))

    if doc["backend"] == "postgres":
        require(data is None, "no-local-volume")
        run(workspace.PostgresWorkspace(connect=settings.connections(bundle, doc),
                                        **settings.identity(doc)))
    else:
        require(data is not None, "data-volume-required")
        with local.lease(data, doc) as path:
            run(local.Local(path, doc))
