"""Replay one verified journal event inside the disposable data-services image."""
import os
import sys

if __name__ == "__main__":
    sys.path.append("/opt/mog")

from lfe import events, evidence, worker
from lfe.catalog import decode, encode, identity, require, select, sha

LAB = "data-services"


def case(key, payload):
    """Accept directory workers only. A lab cannot recursively replay its own result."""
    event = events.unpack(key, payload)
    rows = event["receipts"]
    select([r["project"] for r in rows])
    return rows, event.get("study")


def record(definition, key, payload, checks):
    summary = dict(revision="mog.lfe-replay/v1", **definition, event_id=key,
                   mode="synthetic", operational_authority=False, event_sha256=sha(payload),
                   journal=checks, source_acknowledged=False)
    return dict(summary, record_sha256=sha(encode(summary)))


def verify(arch, key, payload, result):
    case(key, payload)
    checks = dict(evidence.expected(LAB)["journal"], events=1, deliveries=2, replayed_deliveries=2)
    expected = record(identity(LAB, arch), key, payload, checks)
    require(encode(result) == encode(expected), "replay-mismatch")
    return result


def replay(key, stream):
    worker.preflight()
    definition = decode((worker.ROOT / "component.json").read_bytes())
    require(definition["project"] == LAB and definition["architecture"] == worker.architecture(),
            "wrong-service-image")
    payload = stream.read(events.MAX_EVENT + 1)
    data = case(key, payload)
    sys.path.append(str(worker.ASSETS / "python"))
    from lfe.checks.data_services import compare_outboxes
    from postgres import qualification

    def check(connect, restart):
        return compare_outboxes(connect, restart, [data])

    result = qualification.disposable(check, qualification.DRIVER)
    return record(definition, key, payload, result)


def main():
    if sys.argv[1:2] != ["replay"]:
        return worker.main()
    # Keep library output and diagnostics inside the private service lab.
    with os.fdopen(os.dup(1), "wb") as output, open(os.devnull, "wb") as quiet:
        os.dup2(quiet.fileno(), 1)
        os.dup2(quiet.fileno(), 2)
        try:
            require(len(sys.argv) == 3, "replay-arguments")
            response = replay(sys.argv[2], sys.stdin.buffer)
        except Exception as exc:
            output.write(encode(dict(status="withheld", error=type(exc).__name__)) + b"\n")
            return 2
        output.write(encode(response) + b"\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
