"""Test bridge for detached browser contexts. All network connections stay on guest loopback."""
import asyncio
import base64
from contextlib import ExitStack, redirect_stdout
from http.client import HTTPSConnection
import os
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory

from energy import examples
from lfe.catalog import decode, encode, require, sha
from . import local, server, settings, transport_lab, workspace

ORIGIN = "https://workspace.example.invalid"
SLOTS = (
    ("test", "author", "demo", "analyst"),
    ("test", "unbound", "peer", "analyst"),
    ("test", "viewer", "observer", "reader"),
    ("separate", "author", "other", "analyst"),
)
HEADERS = ("origin", "cookie", "content-type", "x-csrf-token", "idempotency-key",
           "x-mog-head", "x-mog-receipt")
MAX_FRAME = 768 * 1024


def forward(frame, clients):
    slot, request = decode(frame, MAX_FRAME)
    require(type(slot) is int and 0 <= slot < len(SLOTS)
            and request.keys() == {"method", "path", "headers", "body"}
            and request["method"] in ("GET", "POST"), "request-frame")
    body = base64.b64decode(request["body"], validate=True)
    headers = {k: request["headers"][k] for k in HEADERS if k in request["headers"]}
    headers["host"] = ORIGIN[8:]
    context, port = clients[slot]
    conn = HTTPSConnection("127.0.0.1", port, timeout=8, context=context)
    try:
        conn.connect()
        require(conn.sock.version() == "TLSv1.3", "client-tls")
        conn.request(request["method"], request["path"], body=body or None, headers=headers)
        response = conn.getresponse()
        data = response.read(4 * 1024 * 1024 + 1)
        require(len(data) == int(response.getheader("Content-Length")) <= 4 * 1024 * 1024, "response")
        return dict(status=response.status, headers=dict(response.getheaders()),
                    body=base64.b64encode(data).decode())
    finally:
        conn.close()


def exchange(ports, root, output):
    clients = []
    for tenant, key, _, _ in SLOTS:
        path = root / tenant
        context = ssl.create_default_context(cafile=str(path / "clients.pem"))
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(path / (key + ".pem"), path / (key + ".key"))
        clients.append((context, ports[tenant]))
    count = 0
    while True:
        raw = sys.stdin.buffer.readline(MAX_FRAME + 1)
        if raw == b'{"finish":true}\n':
            break
        count += 1
        require(count <= 512 and raw.endswith(b"\n"), "frame-limit")
        output.write(encode(forward(raw, clients)) + b"\n")
        output.flush()
    require(count > 0, "no-requests")
    return count


def endpoint(root, index, tenant, stack, connect):
    path = root / tenant
    path.mkdir(mode=0o700)
    transport_lab.certificates(path)
    doc = settings.read(path)
    doc.update(tenant=tenant, generation=f"{index:032x}", origin=ORIGIN, case_limit=256, clients=[])
    for t, key, who, role in SLOTS:
        if t == tenant:
            cert = ssl.PEM_cert_to_DER_cert((path / (key + ".pem")).read_text())
            doc["clients"].append(dict(sha256=sha(cert), subject=who, role=role))

    def clock():
        return examples.RECORDED

    if connect:
        with connect("mog_owner") as db:
            db.execute("INSERT INTO mog_planning.workspaces VALUES (%s,%s,%s,%s)",
                       (tenant, ORIGIN, doc["generation"], doc["case_limit"]))
            for actor in doc["clients"]:
                db.execute("INSERT INTO mog.members VALUES (%s,%s,%s)",
                           (tenant, actor["subject"], actor.pop("role")))
        app = workspace.PostgresWorkspace(connect=lambda: connect("mog_api"), clock=clock,
                                           origin=ORIGIN, tenant=tenant, generation=doc["generation"])
    else:
        directory = path / "data"
        local.provision(directory, doc)
        leased = stack.enter_context(local.lease(directory, doc))
        app = local.Local(leased, doc, clock)
    pins = {row["sha256"]: row["subject"] for row in doc["clients"]}
    return app, pins, settings.transport(path), path / "runtime"


async def bridge(root, output, connect):
    loop = asyncio.get_running_loop()
    ports, stops, tasks = {}, [], []
    with ExitStack() as stack:
        try:
            for i, tenant in enumerate(("test", "separate"), 1):
                args = endpoint(root, i, tenant, stack, connect)
                started = loop.create_future()

                def bind(port, terminate, ready=started):
                    ready.set_result((port, terminate))

                task = asyncio.create_task(server.listen(*args, port=0, started=bind))
                tasks.append(task)
                ports[tenant], stop = await asyncio.wait_for(started, 8)
                stops.append(stop)
                for _ in range(100):
                    status = await asyncio.to_thread(server.probe, args[-1], "live")
                    if status["ready"]:
                        break
                    await asyncio.sleep(0.05)
                else:
                    raise ValueError("storage")
            return await asyncio.to_thread(exchange, ports, root, output)
        finally:
            for stop in stops:
                stop()
            for task in tasks[len(stops):]:
                task.cancel()
            await asyncio.gather(*tasks)


def exercise(backend):
    """Only the isolated lab entrypoint calls this test. The host never receives a key."""
    require(backend in ("sqlite", "postgres") and sys.platform == "linux"
            and os.geteuid() == 65532 and os.listdir("/sys/class/net") == ["lo"], "isolated-guest")
    output = sys.stdout.buffer

    def serve(connect=None, restart=None):
        if connect:
            from . import qualification
            qualification.prepare(connect)
        with TemporaryDirectory(dir="/tmp") as temp, open(os.devnull, "w") as quiet, redirect_stdout(quiet):
            count = asyncio.run(bridge(Path(temp), output, connect))
        return dict(status="matched", requests=count, tenants=2, backend=backend, mutual_tls=True,
                    fixed_clock=True, browser_tls=False, operational_authority=False)

    if backend == "postgres":
        from postgres import qualification
        return qualification.disposable(serve, qualification.DRIVER)
    return serve()
