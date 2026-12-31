"""Operator-side configuration generation. Never launch a shell, client or model."""
import re
from uuid import UUID

from lfe.catalog import HEX, require
from . import decision, mcp
from .context import PROFILES

SCRIPT = "/opt/mog/agents/entry.py"
INTERPRETER = "/usr/local/bin/python3"


def absolute(value):
    return (type(value) is str and len(value) <= 256
            and re.fullmatch(r"(?:/\.?[A-Za-z0-9_][A-Za-z0-9._-]*)+", value))


def configuration(host, *, role="planner", profile="shared", python=INTERPRETER, script=SCRIPT,
                  inventory=None, alternate=False, age_s=0, event_file=None, event_id=None, trial=None):
    require(host in decision.HOSTS and role in decision.ROLES and profile in PROFILES,
            "unknown-host-setting")
    require(absolute(python) and absolute(script) and type(alternate) is bool, "invalid-path")
    args = ["-I", "-B", "-S", script, "mcp", "--host", host, "--role", role]
    require(type(age_s) is int and 0 <= age_s <= 86400, "invalid-age")
    if trial is None:
        args.extend(["--profile", profile])
    else:
        from .evaluate import CASES

        require(not alternate and age_s == 0 and profile == "shared" and event_id is None
                and event_file is None and type(trial) is int and 1 <= trial <= len(CASES), "trial-is-fixed")
        args.extend(["--trial", str(trial)])
    if age_s:
        args.extend(["--age-s", str(age_s)])
    if event_file is not None or event_id is not None:
        require(not alternate and absolute(event_file) and type(event_id) is str
                and HEX.fullmatch(event_id), "event-and-key-required")
        args.extend(["--event-file", event_file, "--event-id", event_id])
    if inventory is not None:
        require(decision.inventory_key(inventory), "invalid-inventory")
        args.extend(["--inventory", inventory])
    if alternate:
        args.append("--alternate")
    allow = {"include": [tool["name"] for tool in mcp.tools(role)]}
    if host == "openclaw":
        server = dict(command=python, args=args, toolFilter=allow,
                      connectionTimeoutMs=5000, requestTimeoutMs=10000, supportsParallelToolCalls=False)
        return {"mcp": {"servers": {"mog": server}}}
    if host == "hermes":
        return {"mcp_servers": {"mog": dict(command=python, args=args, tools=allow)}}
    server = dict(transport="stdio", url=python, args=args, exposure="harness_native")
    return {"mcp": {"servers": {"mog": server}}}


def sandbox(host, *, image, uid, endpoint, model, cluster_context=None, **options):
    """Emit a NemoClaw Agent Configs v1 document for a disposable test environment."""
    from lfe.kubernetes import prefix

    require(host in ("nemoclaw-openclaw", "nemoclaw-hermes"), "nemoclaw-harness-required")
    require(type(uid) is str and str(UUID(uid)) == uid and UUID(uid).version == 4, "deployment-uid")
    path, _, digest = image.partition("@sha256:")
    require(prefix(path) and HEX.fullmatch(digest) and digest != "0" * 64, "immutable-agent-image")
    # Only an operator-designated HTTPS base URL, with no query, userinfo or key.
    require(re.fullmatch(r"https://[a-z0-9.-]+(?::[1-9][0-9]{0,4})?/v1", endpoint)
            and prefix(endpoint[8:]), "inference-base")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,126}", model) and ".." not in model, "model-id")
    agent = configuration(host, **options)
    agent.update(name="study", inferenceRef="research")
    target = {"docker": {}}
    ref = {"ref": image}
    name = "mog-study-" + uid[:8]
    if cluster_context is not None:
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,126}", cluster_context), "kube-context")
        target = dict(kubernetes=dict(namespace=name, context=cluster_context,
                                      kubeconfig={"env": "MOG_LAB_KUBECONFIG"},
                                      authentication={"profile": "development"}))
        ref.update(metadata={"env": "MOG_FABRIC_IMAGE_METADATA"})
    harness = "nvidia.fabric." + host.removeprefix("nemoclaw-")
    sandbox = dict(image=ref, harness=dict(kind=harness), agent=agent, network={"tier": "isolated"})
    spec = dict(gateway=dict(management="managed", target=target),
                inferenceProviders={"lab": dict(provider="openai", endpoint=endpoint,
                                                credential={"env": "MOG_LAB_INFERENCE_KEY"})},
                inferences={"research": {"routes": [dict(name="primary", providerRef="lab",
                                                        overrides=dict(model=model))]}},
                sandboxes={"study": sandbox})
    return dict(apiVersion="nemoclaw.nvidia.com/v1alpha1", kind="NemoClawConfig",
                metadata=dict(name=name, uid=uid), spec=spec)
