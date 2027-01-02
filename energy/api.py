"""Opt-in extension of the existing SQLite study workspace. No listener on import."""
from contextlib import closing
from importlib.resources import files
import re
import time
from urllib.parse import urlsplit

from capacity import api, store
from capacity.store import Deny, need
from hardware import service as hardware
from hardware.twin import renderer, service as twin
from lfe.catalog import decode, encode
from markets import clock
from review import core, lineage
from . import alternatives, evidence, examples, model, records, report, schema, storage, study

STATIC = {"/energy": ("index.html", "text/html"), "/energy.js": ("app.js", "text/javascript"),
          "/energy.css": ("style.css", "text/css"),
          "/energy-ui.js": ("ui.js", "text/javascript"),
          "/energy-editor.js": ("editor.js", "text/javascript"),
          "/energy-results.js": ("results.js", "text/javascript"),
          "/hardware": ("hardware.html", "text/html"),
          "/hardware.css": ("hardware.css", "text/css"),
          "/hardware.js": ("hardware.js", "text/javascript"),
          "/hardware-forms.js": ("hardware-forms.js", "text/javascript"),
          "/hardware-trace.js": ("hardware-trace.js", "text/javascript"),
          "/hardware-view.js": ("hardware-view.js", "text/javascript"), **renderer.STATIC}
PREFIX = "/v1/energy/"
CASES = PREFIX + "cases"
CHECK = re.compile(CASES + r"/([a-f0-9]{32})/(economic|ac)-check")
PACKET = re.compile(CASES + r"/([a-f0-9]{32})/packet")
MAX_CHECK = evidence.MAX_FILE


def view(uid, package, now):
    case = package["case"]
    return dict(id=uid, package=package, brief=core.briefing(case, now), graph=core.graph(case))


def setup():
    return dict(revision=model.REVISION, mode="synthetic", operational_authority=False,
                examples={k: examples.example(k) for k in examples.EXAMPLES},
                clock=clock.directory(), support=study.SUPPORT, actions=core.ACTIONS,
                max_intervals=model.MAX_INTERVALS, max_input=model.MAX_INPUT,
                max_check=MAX_CHECK)


def download(name):
    return [("Content-Disposition", 'attachment; filename="' + name + '"')]


class Application(api.Application):
    def __init__(self, path, origin, grants, clock=time.time, *, case_limit=256):
        model.integer(case_limit, 1, 2048, "case-limit")
        self.case_limit = case_limit
        path = storage.workspace(path)
        super().__init__(path, origin, grants, clock)
        with closing(store.connect(path)) as db:
            storage.initialize(db)

    def handle(self, tx, env, path, method, payload):
        """Extend the transfer login response only. Keep its session and grant handling."""
        code, reply, headers = super().handle(tx, env, path, method, payload)
        if path == "/v1/session" and method == "POST":
            reply["energy"] = tx.role in ("analyst", "reader")
        return code, reply, headers

    @staticmethod
    def body_limit(path):
        if path in twin.WRITES:
            return twin.MAX_BYTES
        if path == hardware.COMPARISON:
            return hardware.MAX_PAIR
        if path in hardware.WRITES:
            return hardware.MAX_INPUT
        if path in (CASES, PREFIX + "validate"):
            return model.MAX_INPUT
        if CHECK.fullmatch(path):
            return MAX_CHECK
        if PACKET.fullmatch(path):
            return evidence.MAX_BODY
        return 2048

    def payload(self, env, path):
        limit = self.body_limit(path)
        if limit == 2048:
            return api.read_body(env)
        need(env.get("CONTENT_TYPE") == api.JSON and not env.get("HTTP_TRANSFER_ENCODING"),
             415, "json-required")
        length = env.get("CONTENT_LENGTH", "")
        size = "[0-9]{1,6}" if limit >= 100000 else "[0-9]{1,5}"
        need(re.fullmatch(size, length) and 0 < int(length) <= limit, 413, "body-size")
        raw = env["wsgi.input"].read(int(length))
        need(len(raw) == int(length), 400, "truncated")
        return raw

    def dispatch(self, env):
        """Mount planning without changing code included in released LF Energy workers."""
        path, method = env.get("PATH_INFO", ""), env.get("REQUEST_METHOD", "")
        if path not in STATIC and not path.startswith(PREFIX):
            return super().dispatch(env)
        expected = urlsplit(self.origin)
        need(env.get("HTTP_HOST") == expected.netloc and env.get("wsgi.url_scheme") == expected.scheme
             and not env.get("QUERY_STRING") and env.get("HTTP_ORIGIN", self.origin) == self.origin,
             403, "origin")
        need(method in ("GET", "POST"), 405, "method")
        if path in STATIC:
            need(method == "GET", 405, "method")
            filename, mime = STATIC[path]
            if path in renderer.PUBLIC or path in renderer.ILLUSTRATIONS:
                load = renderer.module if path in renderer.PUBLIC else renderer.illustration
                try:
                    return 200, load(path), mime, []
                except (OSError, ValueError):
                    return 503, b"", mime, []
            return 200, files("energy").joinpath(filename).read_bytes(), mime, []
        post = method == "POST"
        # Never wait for client input under the host's shared writer lock.
        payload = self.payload(env, path) if post else b""
        with self.transaction(env) as tx:
            tx.permit()
            tx.db.execute("SAVEPOINT planning")
            try:
                if post:
                    need(env.get("HTTP_ORIGIN") == self.origin, 403, "origin")
                raw = api.session_cookie(env.get("HTTP_COOKIE", ""), self.cookie)
                tx.authenticate(raw, env.get("HTTP_X_CSRF_TOKEN", ""), post)
                status, value, headers = self.route(tx, env, path, method, payload)
                if isinstance(value, bytes):
                    return status, value, "text/csv", headers
                return status, encode(value), api.JSON, headers
            except Deny as exc:
                tx.db.execute("ROLLBACK TO planning")
                tx.audit("denied." + exc.reason)
                return exc.code, encode({"error": exc.reason}), api.JSON, []

    def route(self, tx, env, path, method, payload):
        need(tx.role in ("analyst", "reader"), 403, "human-only")
        try:
            return self.planning(tx, env, path, method, payload)
        except ValueError as exc:
            reason = str(exc)
            if not re.fullmatch("[a-z][a-z0-9_-]{1,48}", reason):
                reason = "invalid-energy-input"
            raise Deny(422, reason) from None

    def planning(self, tx, env, path, method, payload):
        post = method == "POST"
        analyst = tx.role == "analyst"
        if path.startswith(twin.ROOT):
            return twin.route(tx, env, path, method, payload)
        if path.startswith(hardware.ROOT):
            return hardware.route(tx, env, path, method, payload)
        history = re.fullmatch(CASES + r"(?:/before/([a-f0-9]{32}))?", path)
        if history and not post:
            page = storage.recent(tx, history[1])
            tx.audit("energy-history")
            return 200, dict(**page, usage=storage.usage(tx, self.case_limit) if analyst else None), []
        if path == PREFIX + "schema" and not post:
            need(analyst, 403, "analyst-required")
            tx.audit("energy-schema")
            return 200, schema.request(), []
        if path == PREFIX + "examples" and not post:
            need(analyst, 403, "analyst-required")
            tx.audit("energy-examples")
            return 200, dict(setup(), now=tx.now), []
        if path in (PREFIX + "calendar", PREFIX + "validate") and post:
            need(analyst, 403, "analyst-required")
            data = decode(payload, self.body_limit(path))
            if path.endswith("/calendar"):
                model.fields(data, "time count", "calendar")
                slots = model.timeline(data["time"], data["count"])
                tx.audit("energy-calendar")
                return 200, dict(periods=slots), []
            _, missing = model.validate(data)
            tx.audit("energy-validated")
            return 200, dict(request=data, missing=missing,
                             holds=core.holds(data["sources"], tx.now)), []

        pair = re.fullmatch(CASES + r"/([a-f0-9]{32})/compare", path)
        if pair and post:
            need(analyst, 403, "analyst-required")
            data = decode(payload, self.body_limit(path))
            model.fields(data, "head reference_id reference_head", "comparison")
            uid, other = pair[1], data["reference_id"]
            need(type(other) is str and re.fullmatch("[a-f0-9]{32}", other) and uid != other,
                 422, "distinct-cases-required")
            candidate = storage.read(tx, uid)
            need(candidate["case"]["head"] == data["head"], 409, "stale-head")
            reference = storage.read(tx, other)
            need(reference["case"]["head"] == data["reference_head"], 409, "stale-reference")
            comparison = alternatives.compare(reference, candidate, tx.now)
            receipt = core.digest(comparison)
            tx.audit("energy-reference." + receipt, other)
            tx.audit("energy-candidate." + receipt, uid)
            return 200, dict(comparison=comparison, receipt=receipt), []

        packet = PACKET.fullmatch(path)
        if packet and post:
            need(analyst, 403, "analyst-required")
            uid = packet[1]
            original = storage.read(tx, uid)
            need(env.get("HTTP_X_MOG_HEAD") == original["case"]["head"], 409, "stale-head")
            checks = evidence.attachments(decode(payload, evidence.MAX_BODY))
            result = evidence.assemble(original, checks, storage.person(tx.tenant, tx.actor), tx.now)
            tx.audit("energy-packet." + result["case"]["head"], uid)
            return 200, result, download(uid + "-packet.json")

        detached = CHECK.fullmatch(path)
        if detached and post:
            need(analyst, 403, "analyst-required")
            uid, kind = detached.groups()
            package = storage.read(tx, uid)
            need(env.get("HTTP_X_MOG_HEAD") == package["case"]["head"], 409, "stale-head")
            receipt = env.get("HTTP_X_MOG_RECEIPT")
            verify = records.check_ac if kind == "ac" else records.compare
            checked = verify(package, decode(payload, MAX_CHECK), receipt, tx.now)
            tx.audit("energy-" + kind + "." + receipt, uid)
            return 200, checked, []

        match = re.fullmatch(CASES + r"/([0-9a-f]{32})(?:/(reviews|brief|export|events|lineage|intervals\.csv))?",
                             path)
        if post:
            need(analyst, 403, "analyst-required")
            need(path == CASES or match and match[2] == "reviews", 404, "unknown-route")
            status, uid, package, receipt = storage.write(
                tx, match[1] if match else None, decode(payload, self.body_limit(path)),
                env.get("HTTP_IDEMPOTENCY_KEY", ""), self.case_limit)
            return status, dict(view(uid, package, tx.now), acknowledged_head=receipt), []
        need(match and match[2] != "reviews", 404, "unknown-route")
        uid, action = match.groups()
        need(analyst or action == "brief", 403, "projection-only")
        package = storage.read(tx, uid)
        case = package["case"]
        need(env.get("HTTP_X_MOG_HEAD", case["head"]) == case["head"], 409, "stale-head")
        if action == "brief":
            tx.audit("energy-brief", uid)
            return 200, core.briefing(case, tx.now), []
        if action == "export":
            tx.audit("energy-export", uid)
            return 200, package, download(uid + ".json")
        if action == "lineage":
            tx.audit("energy-lineage", uid)
            return 200, list(lineage.events(case)), download(uid + "-lineage.json")
        if action == "events":
            tx.audit("energy-notifications", uid)
            return 200, list(core.events(case)), download(uid + "-events.json")
        if action == "intervals.csv":
            stream = report.intervals(package["artifact"])
            tx.audit("energy-intervals", uid)
            return 200, stream.encode(), download(uid + "-intervals.csv")
        tx.audit("energy-read", uid)
        return 200, view(uid, package, tx.now), []
