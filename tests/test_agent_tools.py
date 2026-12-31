from io import BytesIO
import unittest

from agents import context, decision, hosts, mcp, model
from lfe.catalog import decode, encode


def rpc(method, **args):
    return dict(jsonrpc="2.0", id=1, method=method, params=args)


def request(method, **args):
    meta = {mcp.PREFIX + "protocolVersion": mcp.VERSION, mcp.PREFIX + "clientCapabilities": {}}
    return rpc(method, _meta=meta, **args)


def call(session, name, **args):
    return session.handle(request("tools/call", name=name, arguments=args))


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.frame = context.fixture()
        self.service = mcp.Session(self.frame, "hermes")
        self.key = {"context_sha256": self.frame.context()["context_sha256"]}

    def output(self, session, name, **args):
        reply = call(session, name, **args)["result"]
        self.assertEqual(reply["resultType"], "complete")
        self.assertFalse(reply["isError"])
        self.assertEqual(reply["structuredContent"], decode(reply["content"][0]["text"].encode()))
        return reply["structuredContent"]

    def test_complete_workflow_for_every_host(self):
        for host in decision.HOSTS:
            for role in decision.ROLES:
                session = mcp.Session(self.frame, host, role, "a" * 64)
                discover = session.handle(request("server/discover"))["result"]
                self.assertEqual(discover["supportedVersions"], [mcp.VERSION])
                self.assertEqual(discover["capabilities"], {"tools": {}})
                self.assertEqual(discover["_meta"][mcp.PREFIX + "serverInfo"], mcp.INFO)
                self.assertEqual(discover["ttlMs"], 0)
                tools = session.handle(request("tools/list"))["result"]["tools"]
                expected = ["mog_context", "mog_suggest", "mog_nominate"]
                if role == "planner":
                    expected.append("mog_compare")
                self.assertEqual([tool["name"] for tool in tools], expected)
                for tool in tools:
                    self.assertFalse(tool["inputSchema"]["additionalProperties"])
                    self.assertTrue(tool["annotations"]["readOnlyHint"])
                    self.assertFalse(tool["annotations"]["openWorldHint"])
                frame = self.output(session, "mog_context")
                self.assertEqual(frame, dict(context=self.frame.context(), role=role))
                for name in model.CLASSIFIERS:
                    guess = self.output(session, "mog_suggest", classifier=name, **self.key)
                    self.assertEqual(guess["model"], model.manifest(name))
                    slots = guess["slots"]
                    self.assertEqual(set(slots), set(context.SITES if role == "planner" else [role]))
                    item = self.output(session, "mog_nominate", **slots, **self.key)
                    self.assertEqual(item, decision.nomination(self.frame, role, slots, via=host,
                                                               provenance="a" * 64))
                    if role == "planner":
                        row = self.output(session, "mog_compare", **slots, **self.key)["comparison"]
                        self.assertEqual(row, decision.review(self.frame, requests=[item])["proposed"])
                    else:
                        self.assertEqual(call(session, "mog_compare", **slots, **self.key)["error"]["code"],
                                         -32602)

    def test_concurrent_preferences_do_not_compose_by_default(self):
        east = mcp.Session(self.frame, "openclaw", "east")
        west = mcp.Session(self.frame, "nemoclaw-hermes", "west")
        a = self.output(east, "mog_nominate", east=2, **self.key)
        b = self.output(west, "mog_nominate", west=2, **self.key)
        result = decision.review(self.frame, requests=[a, b])
        self.assertEqual(result["outcome"], "rejected")
        self.assertEqual(result["reasons"], ["q2-current_ma"])
        self.assertEqual(result["proposal"]["requests"], [a, b])
        self.assertTrue(call(east, "mog_nominate", west=2, **self.key)["result"]["isError"])
        self.assertTrue(call(west, "mog_nominate", east=2, west=2, **self.key)["result"]["isError"])

    def test_consent_manual_hold_and_age(self):
        for frame in (context.fixture(age_s=301), context.fixture(profile="revoked"),
                      context.fixture(profile="manual"), context.fixture(profile="east-only")):
            service = mcp.Session(frame, "openclaw", "west")
            small = self.output(service, "mog_context")
            self.assertTrue(small["holds"])
            self.assertNotIn("context", small)
            self.assertNotIn("inputs", small)
            key = frame.context()["context_sha256"]
            self.assertTrue(call(service, "mog_suggest", context_sha256=key)["result"]["isError"])
            self.assertTrue(call(service, "mog_nominate", context_sha256=key, west=3)["result"]["isError"])
        frame = context.fixture(alternate=True)
        result = self.output(mcp.Session(frame, "hermes"), "mog_suggest",
                             context_sha256=frame.context()["context_sha256"])
        self.assertIsNone(result["slots"])
        self.assertEqual(result["trace"]["reason"], "outside-training-neighborhood")

    def test_tool_input_and_message_limits(self):
        for options in (dict(east=2), dict(east=2, west=3, file="z"), dict(east=False, west=4),
                        dict(east=1, west=3.0), dict(east=0, west=1), dict(east=[], west={}),
                        dict(east=2, west=4, operational_authority=True)):
            reply = call(self.service, "mog_nominate", **options, **self.key)["result"]
            self.assertTrue(reply["isError"])
            self.assertNotIn("structuredContent", reply)
        for key in ({}, {"context_sha256": "x"}, dict(self.key, classifier="other")):
            self.assertTrue(call(self.service, "mog_suggest", **key)["result"]["isError"])
        self.assertEqual(call(self.service, "other")["error"]["code"], -32602)
        service = mcp.Session(self.frame, "hermes")
        for _ in range(mcp.MAX_CALLS):
            self.output(service, "mog_context")
        self.assertTrue(call(service, "mog_context")["result"]["isError"])
        for stream in (b"{}", b" " * mcp.MAX_LINE + b"\n"):
            self.assertEqual(mcp.serve(service, BytesIO(stream), BytesIO()), 2)
        output = BytesIO()
        many = (encode(request("tools/list")) + b"\n") * (mcp.MAX_MESSAGES + 1)
        source = BytesIO(many)
        self.assertEqual(mcp.serve(service, source, output), 0)
        self.assertEqual(len(output.getvalue().splitlines()), mcp.MAX_MESSAGES)
        self.assertTrue(source.read())

    def test_legacy_lifecycle(self):
        for version in (*mcp.LEGACY, "future"):
            session = mcp.Session(self.frame, "openclaw")
            self.assertIn("error", session.handle(rpc("tools/list")))
            self.assertEqual(session.handle(rpc("ping"))["result"], {})
            msg = rpc("initialize", capabilities={}, clientInfo={"name": "test", "version": "1"},
                      protocolVersion=version)
            result = session.handle(msg)["result"]
            self.assertEqual(result["protocolVersion"], version if version in mcp.LEGACY else mcp.LEGACY[0])
            self.assertIn("error", session.handle(msg))
            notification = dict(jsonrpc="2.0", method="notifications/initialized")
            self.assertIsNone(session.handle(dict(notification, params={"_meta": False})))
            self.assertIn("error", session.handle(rpc("tools/list")))
            self.assertIsNone(session.handle(notification))
            self.assertEqual(session.handle(rpc("tools/list"))["result"], {"tools": mcp.tools("planner")})
            reply = session.handle(rpc("tools/call", name="mog_context"))["result"]
            self.assertNotIn("resultType", reply)
            self.assertEqual(reply["structuredContent"]["context"], self.frame.context())

    def test_metadata_errors_and_byte_framing(self):
        session = self.service
        for msg in ([], None, {}, dict(request("tools/list"), id=True), dict(request("tools/list"), id=None),
                    dict(request("tools/list"), id=2**53), dict(request("tools/list"), extra=True)):
            self.assertEqual(session.handle(msg)["error"]["code"], -32600)
        for msg in (rpc("tools/list", _meta=False), rpc("tools/list", _meta={mcp.PREFIX + "clientInfo": {}}),
                    request("tools/list", cursor="skip"), request("tools/call", name=[])):
            self.assertEqual(session.handle(msg)["error"]["code"], -32602)
        unknown = request("server/discover")
        unknown["params"]["_meta"][mcp.PREFIX + "protocolVersion"] = "none"
        self.assertEqual(session.handle(unknown)["error"]["code"], -32022)
        for method in ("tools/write", "resources/read", "sampling/createMessage"):
            self.assertEqual(session.handle(request(method))["error"]["code"], -32601)
        output = BytesIO()
        raw = b'{\x00}\n{"id":1,"id":2}\n' + encode(request("tools/list")) + b"\n"
        self.assertEqual(mcp.serve(session, BytesIO(raw), output), 0)
        a, b, c = map(decode, output.getvalue().splitlines())
        self.assertEqual([r["error"]["code"] for r in (a, b)], [-32700, -32700])
        self.assertEqual(c["result"]["tools"], mcp.tools("planner"))


class ConfigurationTests(unittest.TestCase):
    def test_registrations(self):
        for name in decision.HOSTS:
            for role in decision.ROLES:
                config = hosts.configuration(name, role=role, inventory="a" * 64, age_s=23,
                                             event_file="/evidence/verified.json", event_id="7" * 64)
                item = config["mcp_servers"]["mog"] if name == "hermes" else config["mcp"]["servers"]["mog"]
                names = [obj["name"] for obj in mcp.tools(role)]
                if name.startswith("nemoclaw-"):
                    self.assertEqual(item["exposure"], "harness_native")
                    self.assertEqual(item["transport"], "stdio")
                    self.assertEqual(item["url"], hosts.INTERPRETER)
                else:
                    self.assertEqual(item["command"], hosts.INTERPRETER)
                    self.assertEqual(item.get("toolFilter", item.get("tools")), {"include": names})
                self.assertEqual(item["args"], [
                    "-I", "-B", "-S", hosts.SCRIPT, "mcp", "--host", name, "--role", role, "--profile",
                    "shared", "--age-s", "23", "--event-file", "/evidence/verified.json", "--event-id",
                    "7" * 64, "--inventory", "a" * 64])

    def test_config_validation(self):
        self.assertTrue(hosts.absolute("/opt/repo/.venv/bin/python"))
        for path in ("python", "//a", "/x/..", "/a b", "/a/../b", "/./p", "/a\nb", "/", "/a" * 200):
            with self.assertRaises(ValueError):
                hosts.configuration("hermes", python=path)
        for bad in (dict(age_s=-1), dict(role="owner"), dict(profile="bad"), dict(inventory=""),
                    dict(event_file="/etc/missing"), dict(event_id="0" * 64),
                    dict(alternate=True, event_file="/data/input", event_id="7" * 64)):
            with self.assertRaises(ValueError):
                hosts.configuration("openclaw", **bad)

    def test_inventory_is_optional_but_cannot_be_a_placeholder(self):
        frame = context.fixture()
        for value in ("0" * 64, "1" * 63, True, "A" * 64):
            with self.assertRaises(ValueError):
                hosts.configuration("openclaw", inventory=value)
            with self.assertRaises(ValueError):
                mcp.Session(frame, "hermes", provenance=value)
            with self.assertRaises(ValueError):
                decision.nomination(frame, "east", {"east": 1}, via="hermes", provenance=value)

    def test_nemoclaw_v1_docker_and_kubernetes(self):
        options = dict(uid="53f598ac-b7e4-491f-a77f-25c62b2fcce1",
                       image="registry.example.org/agents/study@sha256:" + "1" * 64,
                       endpoint="https://inference.example.org/v1", model="sim-model")
        for name in decision.HOSTS[2:]:
            for cluster in (None, "lab1"):
                doc = hosts.sandbox(name, cluster_context=cluster, **options)
                self.assertEqual(doc["kind"], "NemoClawConfig")
                self.assertEqual(doc["metadata"]["uid"], options["uid"])
                spec = doc["spec"]
                target = spec["gateway"]["target"]
                if cluster:
                    self.assertEqual(target["kubernetes"]["context"], cluster)
                else:
                    self.assertEqual(target, {"docker": {}})
                box = spec["sandboxes"]["study"]
                self.assertEqual(box["harness"]["kind"], "nvidia.fabric." + name.split("-")[1])
                self.assertEqual(box["network"], {"tier": "isolated"})
                self.assertEqual(box["image"]["ref"], options["image"])
                self.assertEqual(box["agent"]["mcp"], hosts.configuration(name)["mcp"])
                self.assertEqual(spec["inferenceProviders"]["lab"]["credential"], {"env": "MOG_LAB_INFERENCE_KEY"})
        for options_changed in (dict(uid="trial"), dict(image="agent:latest"), dict(endpoint="http://example.org/v1"),
                                dict(endpoint="https://api.example.org:65633/v1"), dict(model="../mock"),
                                dict(endpoint="https://key@example.org/v1"), dict(cluster_context="ctx\n")):
            with self.assertRaises(ValueError):
                hosts.sandbox("nemoclaw-hermes", **{**options, **options_changed})
