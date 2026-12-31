"""Verify two detached signatures on a specific offline handoff. No private key operations."""
import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory

from . import bundle
from .catalog import ARCH, HEX, PYTHON, decode, encode, require, select, sha
from .kubernetes import prefix

TOOL = Path("/usr/bin/ssh-keygen")
ROLES = ("build", "review")
COLLECTION_ROLES = (*ROLES, "collect")
NODE_POLICY = "mog.lfe-trust/v3"
COLLECTORS = ("mog.lfe-trust/v2", NODE_POLICY)
MAX_FILE = 4096
OPENSSH = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"


def namespace(role):
    require(role in COLLECTION_ROLES, "unknown-role")
    return "mog-lfe-" + role + "-v1@mog.sreeforge.org"


def read_small(path):
    """Only regular, small, local files. Do not open a pipe or follow an external link."""
    path = Path(path).absolute()
    require(path.resolve() == path and path.is_file(), "regular-file-required")
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE + 1)
    require(0 < len(data) <= MAX_FILE, "approval-input-size")
    return data


def instant(value):
    require(type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value),
            "utc-time-required")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError("utc-time-required") from None


def public_key(text):
    """Single canonical OpenSSH public key per role. No options, comments or principal patterns."""
    require(type(text) is str and re.fullmatch("ssh-ed25519 [A-Za-z0-9+/]{68}", text), "public-key-format")
    data = base64.b64decode(text.split(" ")[1], validate=True)
    require(data.startswith(OPENSSH) and len(data) == len(OPENSSH) + 32, "public-key-format")
    return data


def validate(policy, registry, arch):
    """Trust comes from independent provision of this file, outside the transferred package."""
    require(type(policy) is dict and policy.get("revision") in ("mog.lfe-trust/v1", *COLLECTORS),
            "trust-revision")
    roles = COLLECTION_ROLES if policy["revision"] in COLLECTORS else ROLES
    bound = policy["revision"] == NODE_POLICY
    extra = {"node_set_sha256"} if bound else set()
    require(set(policy) == {
        "revision", "target", "generation", "registry", "architecture", "valid_from", "valid_until", *roles, *extra},
        "trust-fields")
    if bound:
        digest = policy["node_set_sha256"]
        require(type(digest) is str and HEX.fullmatch(digest), "invalid-node-set")
    require(arch in PYTHON and policy["architecture"] == arch
            and policy["registry"] == prefix(registry), "trust-scope")
    require(type(policy["target"]) is str and re.fullmatch(r"[a-z][a-z0-9-]{0,62}", policy["target"])
            and type(policy["generation"]) is int and 1 <= policy["generation"] <= 2147483647, "trust-target")
    start, end = instant(policy["valid_from"]), instant(policy["valid_until"])
    require(timedelta(0) < end - start <= timedelta(days=7), "trust-window")
    require(len({public_key(policy[r]) for r in roles}) == len(roles), "distinct-keys-required")
    return start, end


def statement(policy, handoff, names, parallelism, study):
    """The signing file is the canonical CLI output including one final LF."""
    placement = {"node_set_sha256": policy["node_set_sha256"]} if policy["revision"] == NODE_POLICY else {}
    return dict(revision="mog.lfe-approval/v1", mode="synthetic", operational_authority=False, **placement,
                target=policy["target"], generation=policy["generation"], registry=policy["registry"],
                architecture=policy["architecture"], valid_from=policy["valid_from"], valid_until=policy["valid_until"],
                trust_sha256=sha(encode(policy)), release_sha256=handoff["release_sha256"],
                projects=names, parallelism=parallelism, study_sha256=sha(encode(study)) if study else None)


def signature(role, key, message, signed):
    """Use the system verifier, with an exact local principal and a role-specific namespace."""
    public_key(key)
    require(signed.startswith(b"-----BEGIN SSH SIGNATURE-----\n")
            and signed.endswith(b"-----END SSH SIGNATURE-----\n")
            and signed.count(b"-----BEGIN") == signed.count(b"-----END") == 1,
            "expected-detached-signature")
    state = TOOL.stat()
    require(stat.S_ISREG(state.st_mode) and state.st_uid == 0 and not state.st_mode & 0o022,
            "system-openssh-required")
    with TemporaryDirectory(prefix="mog-review-") as tmp:
        folder = Path(tmp)
        trust = folder / "allowed"
        file = folder / "signature"
        trust.write_bytes(f"{role} {key}\n".encode("ascii"))
        file.write_bytes(signed)
        try:
            result = subprocess.run(
                [TOOL, "-Y", "verify", "-f", trust, "-I", role, "-n", namespace(role), "-s", file],
                input=message, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                cwd=folder, env={"PATH": "/usr/bin:/bin", "HOME": str(folder), "LC_ALL": "C"})
        except subprocess.TimeoutExpired:
            raise ValueError("verification-timeout") from None
    require(result.returncode == 0, "signature-refused-" + role)


def current():
    return datetime.now(timezone.utc)


def load_policy(source):
    """A policy held by the local store or an independently provisioned JSON file."""
    return source if type(source) is dict else decode(read_small(source), MAX_FILE)


def review(names, registry, folder, trust, *, arch=ARCH, parallelism=1, study=None, signatures=None):
    """Rebuild the expected plan and inventory, check the OCI contents and then verify the statement."""
    policy = load_policy(trust)
    return review_policy(names, registry, folder, policy, arch, parallelism, study, signatures)


def review_policy(names, registry, folder, policy, arch, parallelism, study, signatures):
    names = select(names)
    start, end = validate(policy, registry, arch)
    handoff = bundle.verify(names, registry, folder, arch=arch, parallelism=parallelism, study=study)
    request = statement(policy, handoff, names, parallelism, study)
    if signatures is None:
        require(current() < end, "trust-expired")
        return request
    require(type(signatures) is dict and set(signatures) == set(ROLES), "both-signatures-required")
    message = encode(request) + b"\n"
    for role in ROLES:
        signature(role, policy[role], message, read_small(signatures[role]))
    require(start <= current() < end, "outside-trust-window")
    return dict(request=request, verified_roles=list(ROLES), statement_sha256=sha(message),
                operational_authority=False)


def collection(names, registry, folder, trust, signatures, installed, access, snapshot, receipts,
               *, configmaps, arch=ARCH, parallelism=1, study=None, signed=None, nodes=None):
    """Bind the final captures to the previously approved bundle and a separate collector key."""
    from . import guards, observed, preflight

    require(signatures is not None, "approvals-required")
    policy = load_policy(trust)
    decision = review_policy(names, registry, folder, policy, arch, parallelism, study, signatures)
    require(policy["revision"] in COLLECTORS, "collector-policy-required")
    options = dict(study=study, arch=arch, parallelism=parallelism)
    require(configmaps is not None, "configmaps-required")
    controls = guards.verify(names, registry, installed, access, configmaps=configmaps, **options)
    run = observed.verify(names, registry, snapshot, receipts, **options)
    require(controls["plan_sha256"] == run["plan_sha256"] and controls["namespace"] == run["namespace"],
            "different-plans")
    controls.update(preflight.placement(names, registry, snapshot, nodes, policy.get("node_set_sha256"), **options))
    request = collection_statement(policy, decision, controls, run)
    if signed is not None:
        message = encode(request) + b"\n"
        signature("collect", policy["collect"], message, read_small(signed))
    start, end = validate(policy, registry, arch)
    require(start <= current() < end, "outside-trust-window")
    if signed is None:
        return request
    return dict(request=request, verified_roles=list(COLLECTION_ROLES), statement_sha256=sha(message),
                operational_authority=False, verification="signatures-and-saved-run-match")


def collection_statement(policy, decision, controls, run):
    # comparison_sha256 covers the record digest of every selected project.
    # Raw Kubernetes metadata stays with the collector.
    placement = {}
    if policy["revision"] == NODE_POLICY:
        placement = dict(node_set_sha256=policy["node_set_sha256"], nodes_sha256=controls["nodes_sha256"])
    if decision["request"]["parallelism"] > 1:
        placement["parallelism"] = decision["request"]["parallelism"]
    return dict(revision="mog.lfe-collection/v1", mode="synthetic", operational_authority=False, **placement,
                approval_sha256=decision["statement_sha256"], target=policy["target"],
                generation=policy["generation"], architecture=policy["architecture"], jobs=run["jobs"],
                release_sha256=decision["request"]["release_sha256"], plan_sha256=run["plan_sha256"],
                guards_sha256=controls["guards_sha256"], access_sha256=controls["access_sha256"],
                configmaps_sha256=controls["configmaps_sha256"],
                snapshot_sha256=run["snapshot_sha256"], comparison_sha256=run["comparison_sha256"])
