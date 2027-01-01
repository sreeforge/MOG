"""Local file tools. Read one document from stdin, return one result on stdout."""
import argparse
import sqlite3
import sys

from lfe.catalog import decode, encode, require
from . import assurance, edge, examples, onboard, site, training, workflow
from .values import MAX_INPUT, code, digest, fields


def parser():
    p = argparse.ArgumentParser(description="Offline hardware inventory and simulated inspections")
    sub = p.add_subparsers(dest="operation", required=True)
    sub.add_parser("catalog", help="list model families and offline codecs")
    example = sub.add_parser("example", help="write a synthetic site for offline replay")
    example.add_argument("--site", choices=("station", *training.LESSONS), default="station")
    sub.add_parser("import", help="convert a sanitized import envelope to a validated site")
    sub.add_parser("replay", help="analyze a site or recompute a rehearsal record")
    sub.add_parser("apply", help="append a keyed decision to a simulated record")
    sub.add_parser("compare", help="compare baseline and candidate configuration records")
    sub.add_parser("verify", help="compare an exported report with deterministic replay")
    frame = sub.add_parser("frame", help="emit one simulated gray8 photograph as a binary PGM")
    frame.add_argument("job")
    demo = sub.add_parser("demo", help="run one explicitly requested inspection of the built-in site")
    demo.add_argument("--robot", choices=("DR-07", "QD-08"), required=True)
    demo.add_argument("--fault", choices=site.FAULTS, default="none")
    demo.add_argument("--confirm", action="store_true", required=True)
    e = sub.add_parser("edge", help="private local evidence FIFO, no automatic transport")
    e.add_argument("action", choices=("create", "restore", "backup", "status", "enqueue", "next",
                                     "receive", "ack", "archive"))
    e.add_argument("database")
    e.add_argument("--sha256", help="independently retained backup digest, for restore or archive")
    return p


def _input(stream, limit=MAX_INPUT):
    return decode(stream.read(limit + 1), limit)


def _queue(args, stream):
    action, path = args.action, args.database
    if action == "create":
        return edge.create(path, _input(stream))
    if action == "restore":
        doc = fields(_input(stream, edge.MAX_BACKUP), "backup sha256", "edge-backup")
        backup = fields(doc["backup"], "revision meta packets", "backup-fields")
        require(args.sha256 == doc["sha256"], "backup-receipt")
        meta = fields(backup["meta"], "base config", "edge-metadata")
        return edge.create(path, meta["config"], backup=backup, expected=args.sha256)
    if action == "archive":
        return edge.operate(path, action, args.sha256)
    body = None if action in ("next", "backup", "status") else _input(stream, edge.LIMIT)
    return edge.operate(path, action, body)


def run(args, stream):
    op = args.operation
    if op == "edge":
        return _queue(args, stream)
    if op == "catalog":
        return training.directory()
    if op == "example":
        return training.load(args.site)
    if op == "demo":
        trial = workflow.Trial(examples.station())
        p = trial.proposal("oil")
        trial.append(trial.head, "Demo", dict(kind="inspect", point="oil", robot=args.robot,
                     proposal=p["sha256"], confirmed=args.confirm, fault=args.fault))
        return trial.view()
    if op == "compare":
        pair = fields(_input(stream, MAX_INPUT*2 + 128), "baseline candidate", "comparison-fields")
        return assurance.compare(workflow.restore(pair["baseline"]), workflow.restore(pair["candidate"]))
    if op == "verify":
        value = fields(_input(stream, edge.MAX_BACKUP), "record report report_sha256", "export")
        replayed = workflow.restore(value["record"]).view()
        require(encode(replayed) == encode(value), "different-report")
        return dict(head=value["record"]["head"], report_sha256=digest(value["report"]),
                    replay_matches=True, source_authenticated=False)
    data = _input(stream)
    if op == "import":
        return workflow.Trial(onboard.convert(data)).record()["site"]
    if op == "apply":
        fields(data, "record before key action", "decision")
        trial = workflow.restore(data["record"])
        trial.append(data["before"], data["key"], data["action"])
        return trial.view()
    trial = workflow.restore(data)
    if op == "frame":
        job = trial.jobs.get(code(args.job))
        require(job and job["photo"], "no-frame")
        return b"P5\n# MOG synthetic relative intensity\n32 20\n255\n" + bytes.fromhex(job["photo"]["data"])
    return trial.view()


def main(argv=None, stream=None, output=None):
    args = parser().parse_args(argv)
    try:
        result = run(args, stream if stream is not None else sys.stdin.buffer)
        target = output if output is not None else sys.stdout.buffer
        target.write(result if isinstance(result, bytes) else encode(result) + b"\n")
        return 0
    except ValueError as err:
        print("Hardware input refused", str(err), file=sys.stderr)
    except (sqlite3.Error, OSError):
        print("Local storage unavailable. Verify the private directory and last durable receipt.",
              file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
