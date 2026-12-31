"""Verify signed result exports without requiring a copy of private cluster captures."""
from . import approval, evidence, kubernetes
from .catalog import HEX, PYTHON, decode, encode, require, select, sha

CAPTURES = ("guards_sha256", "access_sha256", "configmaps_sha256", "snapshot_sha256")


def policy(path):
    value = approval.load_policy(path)
    require(type(value) is dict and value.get("revision") in approval.COLLECTORS, "collector-policy-required")
    return value


def verify(names, registry, folder, trust, signatures, statement, signed, receipts, *, arch, parallelism, study):
    """Rebuild all fields except the capture digests attested by the trusted collector."""
    names = select(names)
    require(signatures is not None, "approvals-required")
    decision = approval.review_policy(names, registry, folder, trust, arch, parallelism, study, signatures)
    require(trust["revision"] in approval.COLLECTORS, "collector-policy-required")
    raw = approval.read_small(statement)
    claim = decode(raw, approval.MAX_FILE)
    captures = (*CAPTURES, "nodes_sha256") if trust["revision"] == approval.NODE_POLICY else CAPTURES
    require(type(claim) is dict and all(type(claim.get(key)) is str and HEX.fullmatch(claim[key])
                                       for key in captures), "collection-digests")
    rows = list(receipts)
    require(all(type(row) is dict and row.get("architecture") == arch for row in rows), "receipt-platform")
    checked = evidence.compose(names, rows, study=study)
    plan = kubernetes.render(names, registry, arch=arch, parallelism=parallelism, study=study)
    run = dict(jobs=len(names), snapshot_sha256=claim["snapshot_sha256"], plan_sha256=sha(encode(plan)),
               comparison_sha256=checked["comparison_sha256"])
    expected = approval.collection_statement(trust, decision, claim, run)
    require(raw == encode(expected) + b"\n", "collection-statement-mismatch")
    approval.signature("collect", trust["collect"], raw, approval.read_small(signed))
    start, end = approval.validate(trust, registry, arch)
    require(start <= approval.current() < end, "outside-trust-window")
    return dict(revision="mog.lfe-export-review/v1", verification="signatures-and-receipts-match",
                mode="synthetic", operational_authority=False, raw_cluster_captures_checked=False,
                verified_roles=list(approval.COLLECTION_ROLES), statement_sha256=sha(raw),
                approval_sha256=decision["statement_sha256"], comparison_sha256=run["comparison_sha256"],
                projects=names, architecture=arch)


def _export(names, doc, receipts, bundle, trust, directory):
    registry, arch = trust.get("registry"), trust.get("architecture")
    require(type(registry) is str and type(arch) is str, "trust-scope")
    window = approval.validate(trust, registry, arch)
    signatures = {role: directory / (role + ".sig") for role in approval.ROLES}
    # Treat this value only as a hint. Both release signatures and the
    # collection signature must verify against the exact reconstructed plan.
    statement = directory / "collection.json"
    claim = decode(approval.read_small(statement), approval.MAX_FILE)
    require(type(claim) is dict, "collection-digests")
    limit = claim.get("parallelism", 1)
    require(type(limit) is int and 1 <= limit <= len(names), "invalid-concurrency")
    report = verify(names, registry, bundle, trust, signatures, statement, directory / "collect.sig",
                    receipts, arch=arch, parallelism=limit, study=doc)
    return report, window


def _check_windows(windows):
    # Checking a second bundle can take long enough for the first approval to expire.
    now = approval.current()
    require(all(start <= now < end for start, end in windows), "outside-trust-window")


def sources(parts, proofs):
    """For a split study, verify all the supplied inputs against independent trust files."""
    require(len(parts) == len(proofs), "one-proof-per-study")
    windows, reports = [], {}
    for (doc, receipts), (bundle, trusted, directory) in zip(parts, proofs, strict=True):
        report, window = _export(doc["projects"], doc, receipts, bundle, policy(trusted), directory)
        reports[sha(encode(doc))] = report
        windows.append(window)
    _check_windows(windows)
    return reports


def platforms(names, doc, datasets, proofs):
    """One complete signed collection for each architecture, including identical study inputs."""
    require(len(proofs) == len(PYTHON), "one-proof-per-platform")
    windows, reports = [], {}
    for bundle, trusted, directory in proofs:
        trust = policy(trusted)
        arch = trust.get("architecture")
        require(type(arch) is str and arch in PYTHON and arch not in reports, "one-proof-per-platform")
        report, window = _export(names, doc, datasets[arch], bundle, trust, directory)
        reports[arch] = report
        windows.append(window)
    _check_windows(windows)
    return reports
