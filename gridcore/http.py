"""Bounded HTTP/1.1 adapter for MOG only, using h11 and one request per TLS connection."""
import asyncio
from http import HTTPStatus
import io
import re
import time

from capacity.api import SECURITY
from energy.api import Application
from lfe.catalog import encode, sha

HEADERS = {
    b"host": "HTTP_HOST", b"origin": "HTTP_ORIGIN", b"cookie": "HTTP_COOKIE",
    b"content-type": "CONTENT_TYPE", b"content-length": "CONTENT_LENGTH",
    b"x-csrf-token": "HTTP_X_CSRF_TOKEN", b"idempotency-key": "HTTP_IDEMPOTENCY_KEY",
    b"x-mog-head": "HTTP_X_MOG_HEAD", b"x-mog-receipt": "HTTP_X_MOG_RECEIPT",
}
FORBIDDEN = {b"upgrade", b"transfer-encoding", b"expect", b"content-encoding", b"trailer"}
MAX_HEADERS = 16 * 1024
MAX_ACTIVE = 4


class Refused(Exception):
    def __init__(self, status):
        self.status = status


def environment(method, target, version, headers, actor):
    if version != b"1.1" or method not in (b"GET", b"POST"):
        raise Refused(405)
    if not re.fullmatch(rb"/[A-Za-z0-9_./-]{0,192}", target) or b".." in target or b"//" in target:
        raise Refused(400)
    path = target.decode("ascii")
    env = {"REQUEST_METHOD": method.decode("ascii"), "PATH_INFO": path,
           "wsgi.url_scheme": "https", "REMOTE_USER": actor}
    if len(headers) > 64 or sum(len(k) + len(v) + 4 for k, v in headers) > MAX_HEADERS:
        raise Refused(431)
    for name, value in headers:
        if name in FORBIDDEN:
            raise Refused(400)
        if name in HEADERS:
            key = HEADERS[name]
            if key in env or not value.isascii():
                raise Refused(400)
            env[key] = value.decode("ascii")
    raw = env.get("CONTENT_LENGTH", "0")
    if not re.fullmatch(r"0|[1-9][0-9]{0,5}", raw):
        raise Refused(413)
    if method == b"POST" and int(raw) == 0:
        raise Refused(411)
    if int(raw) > (Application.body_limit(path) if method == b"POST" else 0):
        raise Refused(413)
    return env


async def request(h11, conn, reader, actor):
    body = bytearray()
    env = None
    while True:
        event = conn.next_event()
        if event is h11.NEED_DATA:
            data = await reader.read(4096)
            if not data:
                raise Refused(400)
            conn.receive_data(data)
        elif isinstance(event, h11.Request):
            env = environment(event.method, event.target, event.http_version, event.headers, actor)
        elif isinstance(event, h11.Data):
            body.extend(event.data)
            if env is None or len(body) > int(env.get("CONTENT_LENGTH", "0")):
                raise Refused(413)
        elif isinstance(event, h11.EndOfMessage) and env is not None:
            if len(body) != int(env.get("CONTENT_LENGTH", "0")) or event.headers or conn.trailing_data[0]:
                raise Refused(400)
            env["wsgi.input"] = io.BytesIO(body)
            return env
        else:
            raise Refused(400)


def call(app, env):
    reply = []
    body, = app(env, lambda status, headers: reply.extend([int(status[:3]), headers]))
    return reply[0], reply[1], body


def error(status):
    body = encode({"error": "temporarily-unavailable" if status == 503 else "request-refused"})
    headers = [("Content-Type", "application/json"), ("Content-Length", str(len(body)))]
    if status == 503:
        headers.append(("Retry-After", "5"))
    return status, SECURITY + headers, body


async def respond(h11, conn, writer, status, headers, body):
    reply = h11.Response(status_code=status, reason=HTTPStatus(status).phrase.encode("ascii"),
                         headers=[(k.encode("ascii"), v.encode("ascii"))
                                  for k, v in headers + [("Connection", "close")]])
    for event in (reply, h11.Data(data=body), h11.EndOfMessage()):
        writer.write(conn.send(event))
    await writer.drain()


class Handler:
    def __init__(self, app, bindings, state, executor):
        import h11

        self.h11 = h11
        self.app = app
        self.bindings = bindings
        self.state = state
        self.executor = executor

    async def handle(self, reader, writer):
        start = time.monotonic()
        state = self.state
        h11 = self.h11
        conn = h11.Connection(h11.SERVER, max_incomplete_event_size=MAX_HEADERS)
        admitted = overloaded = False
        status = 503
        try:
            try:
                # The listener has already verified the certificate against the operator CA.
                tls = writer.get_extra_info("ssl_object")
                cert = tls.getpeercert(binary_form=True) if tls else None
                actor = self.bindings.get(sha(cert)) if cert else None
                if actor is None:
                    raise Refused(403)
                if not state.ready():
                    raise Refused(503)
                if state.active >= MAX_ACTIVE:
                    overloaded = True
                    raise Refused(503)
                state.active += 1
                admitted = True
                env = await asyncio.wait_for(request(h11, conn, reader, actor), timeout=8)
                if not state.ready():
                    raise Refused(503)
                if env["PATH_INFO"] == "/v1/energy/twin/platform" and getattr(state, "identity", None):
                    # Internal WSGI fields only. No request header maps to these names.
                    snapshot = state.snapshot()
                    env["mog.startup"] = state.identity[1]
                    env["mog.service"] = {k: snapshot[k] for k in ("ready", "draining", "check_age_s")}
                loop = asyncio.get_running_loop()
                status, headers, body = await loop.run_in_executor(self.executor, call, self.app, env)
                if status == 503:
                    state.storage(False)
            except (h11.RemoteProtocolError, Refused) as exc:
                status, headers, body = error(exc.status if isinstance(exc, Refused) else 400)
            except asyncio.TimeoutError:
                status, headers, body = error(408)
            except OSError:
                status = 499
                return
            except Exception:
                # Never log raw exception text, peer identity, headers or study values.
                status, headers, body = error(500)
            try:
                await asyncio.wait_for(respond(h11, conn, writer, status, headers, body), timeout=5)
            except (OSError, h11.LocalProtocolError, asyncio.TimeoutError):
                state.delivery_errors += 1
        finally:
            if admitted:
                state.active -= 1
            state.record(status, time.monotonic() - start, overloaded=overloaded)
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=2)
            except (OSError, asyncio.TimeoutError):
                pass
