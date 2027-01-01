"""Finite stdio MCP tool server. No networking, resource reads, sampling or writes."""
from lfe.catalog import decode, encode, require
from . import decision, model, screen
from .context import QUARTERS, SITES

VERSION = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
PREFIX = "io.modelcontextprotocol/"
INFO = {"name": "mog-synthetic-study", "version": "1.0.0"}
MAX_LINE = 16384
MAX_MESSAGES = 128
MAX_CALLS = 32


def tools(role):
    require(role in decision.ROLES, "invalid-role")
    digest = {"context_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}
    slots = {site: {"type": "integer", "enum": list(QUARTERS),
                    "description": "Quarter of the original hour. Slot 3 keeps the block in place."}
             for site in (SITES if role == "planner" else (role,))}
    options = {**digest, **slots}
    suggestion = {**digest, "classifier": {"type": "string", "enum": list(model.CLASSIFIERS),
                                           "default": "neighbor"}}
    methods = [
        ("mog_context", "Read one simulated feeder, study limits, role and context digest.", {}),
        ("mog_suggest", "Get an unverified local classifier proposal or abstention.", suggestion),
        ("mog_nominate", "Return a synthetic nomination for separate review. Nothing is sent.", options),
    ]
    if role == "planner":
        methods.append(("mog_compare", "Inspect joint margins and vetoes for a hypothetical pair.", options))
    return [dict(name=name, description=description,
                 annotations=dict(readOnlyHint=True, destructiveHint=False, idempotentHint=True,
                                  openWorldHint=False),
                 inputSchema=dict(type="object", properties=props,
                                  required=[key for key in props if key != "classifier"],
                                  additionalProperties=False))
            for name, description, props in methods]


def error(identifier, code, message, **extra):
    return dict(jsonrpc="2.0", id=identifier, error=dict(code=code, message=message, **extra))


def client_info(data):
    return type(data) is dict and all(type(data.get(k)) is str and data[k] for k in ("name", "version"))


class ToolSession:
    """Bounded JSON-RPC framing for a fixed, read-only list of tools."""

    def __init__(self, definitions, info, invalid_arguments):
        self.definitions = {item["name"]: item for item in definitions}
        self.info = info
        self.invalid_arguments = invalid_arguments
        self.legacy = "new"
        self.calls = 0

    def invoke(self, name, args):
        raise NotImplementedError

    def handle(self, message):
        if (type(message) is not dict or message.get("jsonrpc") != "2.0"
                or type(message.get("method")) is not str
                or set(message) - {"jsonrpc", "method", "params", "id"}):
            return error(None, -32600, "Invalid request")
        method, params = message["method"], message.get("params", {})
        if "id" not in message:
            if (method == "notifications/initialized" and self.legacy == "waiting"
                    and type(params) is dict and not set(params) - {"_meta"}
                    and type(params.get("_meta", {})) is dict):
                self.legacy = "ready"
            return None
        identifier = message["id"]
        if not ((type(identifier) is int and abs(identifier) < 2**53)
                or (type(identifier) is str and len(identifier) <= 128)):
            return error(None, -32600, "Invalid request ID")
        invalid = error(identifier, -32602, "Invalid parameters")
        if type(params) is not dict or type(params.get("_meta", {})) is not dict:
            return invalid
        meta = params.get("_meta", {})
        fields = set(params) - {"_meta"}
        modern = any(PREFIX + key in meta for key in ("protocolVersion", "clientCapabilities", "clientInfo"))
        if modern:
            version = meta.get(PREFIX + "protocolVersion")
            if (type(version) is not str or len(version) > 32
                    or type(meta.get(PREFIX + "clientCapabilities")) is not dict
                    or (PREFIX + "clientInfo" in meta and not client_info(meta[PREFIX + "clientInfo"]))):
                return invalid
            if version != VERSION:
                return error(identifier, -32022, "Unsupported protocol version",
                             data={"requested": version, "supported": [VERSION]})
        elif method == "initialize":
            if (self.legacy != "new" or fields != {"protocolVersion", "capabilities", "clientInfo"}
                    or type(params["protocolVersion"]) is not str
                    or not client_info(params["clientInfo"]) or type(params["capabilities"]) is not dict):
                return invalid
            self.legacy = "waiting"
            version = params["protocolVersion"]
            result = dict(protocolVersion=version if version in LEGACY else LEGACY[0],
                          capabilities={"tools": {}}, serverInfo=self.info.copy())
            return dict(jsonrpc="2.0", id=identifier, result=result)
        elif self.legacy != "ready" and method != "ping":
            return invalid

        if modern and method == "server/discover":
            if fields:
                return invalid
            result = dict(supportedVersions=[VERSION], capabilities={"tools": {}})
        elif method == "ping" and not modern and not fields:
            result = {}
        elif method == "tools/list":
            if fields:
                return invalid
            result = {"tools": list(self.definitions.values())}
        elif method == "tools/call":
            if (not fields <= {"name", "arguments"} or type(params.get("name")) is not str
                    or params["name"] not in self.definitions):
                return invalid
            self.calls += 1
            try:
                require(self.calls <= MAX_CALLS, "budget-exhausted")
                obj = self.invoke(params["name"], params.get("arguments", {}))
                result = dict(isError=False, structuredContent=obj,
                              content=[dict(type="text", text=encode(obj).decode("ascii"))])
            except ValueError:
                reason = "Call budget exhausted" if self.calls > MAX_CALLS else self.invalid_arguments
                result = dict(isError=True, content=[dict(type="text", text=reason)])
        else:
            return error(identifier, -32601, "Method not found")
        if modern:
            if method in ("server/discover", "tools/list"):
                result.update(cacheScope="private", ttlMs=0)
            result.update(resultType="complete", _meta={PREFIX + "serverInfo": self.info.copy()})
        return dict(jsonrpc="2.0", id=identifier, result=result)


class Session(ToolSession):
    def __init__(self, frame, host, role="planner", provenance=None):
        require(host in decision.HOSTS, "invalid-host")
        require(provenance is None or decision.inventory_key(provenance), "invalid-inventory")
        self.frame, self.host, self.role = frame, host, role
        self.provenance = provenance
        super().__init__(tools(role), INFO, "Check the context and slots")

    def invoke(self, name, args):
        require(type(name) is str and name in self.definitions, "unknown-tool")
        schema = self.definitions[name]["inputSchema"]
        require(type(args) is dict and set(schema["required"]) <= set(args) <= set(schema["properties"]),
                "invalid-tool-arguments")
        frame = self.frame
        context = frame.context()
        holds = frame.holds
        if not holds and self.role in SITES and self.role not in frame.participants:
            holds.append(self.role + "-opt-out")
        if name == "mog_context":
            if holds:
                return dict(holds=holds, role=self.role, **decision.MODES)
            return dict(context=context, role=self.role)
        require(not holds and args["context_sha256"] == context["context_sha256"],
                "context-mismatch")
        if name == "mog_suggest":
            classifier = args.get("classifier", "neighbor")
            pair, trace = model.infer(frame, classifier)
            slots = None if pair is None else {s: n for s, n in zip(SITES, pair, strict=True)
                                               if self.role in (s, "planner")}
            return dict(slots=slots, trace=trace, model=model.manifest(classifier), **decision.MODES)
        slots = {k: v for k, v in args.items() if k != "context_sha256"}
        request = decision.nomination(frame, self.role, slots, via=self.host, provenance=self.provenance)
        if name == "mog_nominate":
            return request
        pair = screen.choices(**slots)
        return dict(comparison=screen.compare(frame)[screen.PAIRS.index(pair)], **decision.MODES)


def serve(session, source, output):
    """One bounded JSON-RPC message per line. Stop rather than drain unbounded input."""
    for _ in range(MAX_MESSAGES):
        raw = source.readline(MAX_LINE + 1)
        if not raw:
            return 0
        if len(raw) > MAX_LINE or not raw.endswith(b"\n"):
            return 2
        try:
            request = decode(raw, MAX_LINE)
        except ValueError:
            reply = error(None, -32700, "Parse error")
        else:
            reply = session.handle(request)
        if reply is not None:
            output.write(encode(reply) + b"\n")
            output.flush()
    return 0
