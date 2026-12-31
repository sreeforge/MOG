"""Offline fixture verification. Equality checks do not authenticate the sender."""
from .catalog import HERE, decode, encode, identity, require, select, sha
from .compose import compare

MAX_RECEIPT = 32768


def expected(project):
    """Product test vectors, with no dependency on downloaded binaries or runtime logs."""
    values = decode((HERE / "expected.json").read_bytes())
    require(project in values, "unknown-fixture")
    return values[project]


def verify(record):
    require(type(record) is dict and type(record.get("project")) is str, "invalid-receipt")
    key = record["project"]
    spec = identity(key, record.get("architecture"))
    target = dict(spec, revision="mog.lfe-result/v1", mode="synthetic", operational_authority=False,
                  result=expected(key))
    require(type(record.get("record_sha256")) is str, "missing-record-digest")
    clean = {k: v for k, v in record.items() if k != "record_sha256"}
    require(record["record_sha256"] == sha(encode(clean)), "record-digest")
    # Re-encoding distinguishes e.g. true from 1 and 1 from 1.0 at the wire boundary.
    require(encode(clean) == encode(target), "fixture-mismatch")
    return key


def read_records(stream):
    """Bound both the worker output and the complete request. Reject noise on stdout."""
    for _ in range(128):
        row = stream.readline(MAX_RECEIPT + 1)
        if not row:
            return
        yield decode(row, MAX_RECEIPT)
    require(not stream.read(1), "too-many-receipts")


def compose(names, records, *, study=None):
    if study is not None:
        from .routing import collect
        return collect(names, study, records)
    selected = select(names, labs=True)
    values = {}
    hashes = {}
    for record in records:
        project = verify(record)
        require(project in selected, "unrequested-result")
        require(project not in values, "duplicate-result")
        values[project] = record["result"]
        hashes[project] = record["record_sha256"]
    require(sorted(values) == selected, "missing-result")
    proof = dict(revision="mog.lfe-comparison/v1", mode="synthetic", operational_authority=False,
                 verification="fixture-match", records=hashes, **compare(values))
    return dict(proof, comparison_sha256=sha(encode(proof)))
