"""Local synthetic studies. Only the trusted operator supplies paths and policy."""
import argparse
from pathlib import Path
import sys

from lfe import evidence, study
from lfe.catalog import decode, encode, require
from . import context, decision, hosts, mcp


def arguments():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, help_text):
        return commands.add_parser(name, help=help_text, allow_abbrev=False)

    def site(cmd):
        cmd.add_argument("--role", choices=decision.ROLES, default="planner")
        cmd.add_argument("--inventory", help="optional digest of a separately reviewed model inventory")

    def scenario(cmd):
        which = cmd.add_mutually_exclusive_group()
        which.add_argument("--profile", choices=context.PROFILES, default="shared")
        which.add_argument("--trial", type=int, help="use one numbered case from the offline evaluation")
        cmd.add_argument("--alternate", action="store_true", help="use the stressed example")

    def source(cmd):
        scenario(cmd)
        cmd.add_argument("--age-s", type=int, default=0, help="simulated age in seconds")
        cmd.add_argument("--study", type=Path)
        cmd.add_argument("--records", type=Path, help="LF Energy JSON Lines observations")
        cmd.add_argument("--event-file", type=Path, help="canonical LF Energy event bytes")
        cmd.add_argument("--event-id", help="independently known comparison digest")

    source(command("context", "inspect the exact decision inputs and source"))
    event = command("event", "emit exact, canonical LF Energy event bytes without a trailing newline")
    event.add_argument("--study", type=Path, required=True)
    event.add_argument("--records", type=Path, required=True)
    batch = command("batch", "check a mounted, content-addressed offline plan")
    batch.add_argument("--plan-sha256", required=True)
    command("evaluate", "compare advisors on held-out synthetic cases")
    score = command("score", "evaluate external planner nominations on stdin as JSON Lines")
    compare = command("compare", "compare two sets of planner nominations on the same trials")
    for cmd in (score, compare):
        cmd.add_argument("--host", choices=decision.HOSTS, required=True)
        cmd.add_argument("--inventory", required=True, help="digest from an independent inventory")
    compare.add_argument("--other-host", choices=decision.HOSTS, required=True)
    compare.add_argument("--other-inventory", required=True)
    compare.add_argument("--other-file", type=Path, required=True, help="second planner's JSON Lines")
    run = command("run", "propose and review locally")
    source(run)
    run.add_argument("--advisor", choices=decision.ADVISORS, default="neighbor")
    run.add_argument("--table", action="store_true")
    nominate = command("nominate", "emit a manual single-site or joint nomination")
    source(nominate)
    for key in context.SITES:
        nominate.add_argument("--" + key, type=int, choices=context.QUARTERS)
    review = command("review", "independently check a nomination on stdin")
    source(review)
    review.add_argument("--west-file", type=Path, help="combine east on stdin with west from this file")
    review.add_argument("--table", action="store_true")
    for key, help_text in (("replay", "recompute a review on stdin"),
                           ("report", "replay and display a review as offline HTML"),
                           ("note", "record a study response")):
        cmd = command(key, help_text)
        source(cmd)
        cmd.add_argument("--expect", required=key == "note", help="independently retained review digest")
        if key == "note":
            cmd.add_argument("--outcome", choices=decision.OUTCOMES, required=True)
    server = command("mcp", "serve one finite, read-only MCP stdio session")
    source(server)
    site(server)
    server.add_argument("--host", choices=decision.HOSTS, required=True)
    for key, label in (("config", "print an MCP registration"), ("sandbox", "print a NemoClaw lab config")):
        cmd = command(key, label)
        cmd.add_argument("--host", choices=decision.HOSTS if key == "config" else decision.HOSTS[2:],
                         required=True)
        cmd.add_argument("--python", default=hosts.INTERPRETER)
        cmd.add_argument("--script", default=hosts.SCRIPT)
        scenario(cmd)
        cmd.add_argument("--age-s", type=int, default=0)
        cmd.add_argument("--event-file", help="fixed path inside the reviewed host")
        cmd.add_argument("--event-id", help="independently known comparison digest")
        site(cmd)
        if key == "sandbox":
            cmd.add_argument("--image", required=True, help="derived Fabric agent image pinned by digest")
            cmd.add_argument("--uid", required=True, help="fresh UUIDv4 for an isolated lab")
            cmd.add_argument("--endpoint", required=True, help="approved HTTPS inference base ending in /v1")
            cmd.add_argument("--model", required=True)
            cmd.add_argument("--cluster-context", help="exact lab kubeconfig context, default is Docker")
    return parser


def frame_for(args):
    if args.trial is not None:
        from .evaluate import trial

        require(not args.alternate and args.age_s == 0 and args.study is None and args.records is None
                and args.event_file is None and args.event_id is None, "trial-is-fixed")
        return trial(args.trial)
    options = dict(profile=args.profile, age_s=args.age_s)
    if args.study is not None or args.records is not None:
        require(not args.alternate and args.event_file is None and args.event_id is None
                and args.study is not None and args.records is not None, "study-and-records-required")
        with args.records.open("rb") as records:
            return context.freeze(study.read_study(args.study), evidence.read_records(records), **options)
    if args.event_file is not None or args.event_id is not None:
        from lfe.events import MAX_EVENT

        require(not args.alternate and args.event_file is not None and args.event_id is not None,
                "event-and-key-required")
        with args.event_file.open("rb") as data:
            return context.from_event(args.event_id, data.read(MAX_EVENT + 1), **options)
    return context.fixture(alternate=args.alternate, **options)


def read(stream, limit=65536):
    return decode(stream.read(limit + 1), limit)


def run(args, stream):
    kind = args.command
    if kind == "batch":
        from . import plan

        with (Path(plan.FOLDER) / plan.FILENAME).open("rb") as data:
            return plan.execute(data.read(plan.MAX_PLAN + 1), args.plan_sha256)
    if kind == "score":
        from .evaluate import score

        return score(stream, args.host, args.inventory)
    if kind == "compare":
        from .evaluate import paired

        with args.other_file.open("rb") as other:
            return paired(stream, other, left_host=args.host, left_inventory=args.inventory,
                          right_host=args.other_host, right_inventory=args.other_inventory)
    if kind == "evaluate":
        from .evaluate import benchmark

        return benchmark()
    if kind in ("config", "sandbox"):
        options = dict(host=args.host, role=args.role, profile=args.profile, inventory=args.inventory,
                       alternate=args.alternate, python=args.python, script=args.script, age_s=args.age_s,
                       event_file=args.event_file, event_id=args.event_id, trial=args.trial)
        if kind == "config":
            return hosts.configuration(**options)
        return hosts.sandbox(**options, image=args.image, uid=args.uid, endpoint=args.endpoint,
                             model=args.model, cluster_context=args.cluster_context)
    frame = frame_for(args)
    if kind == "context":
        return frame.context()
    if kind == "nominate":
        slots = {key: getattr(args, key) for key in context.SITES if getattr(args, key) is not None}
        require(slots, "choose-a-slot")
        role = "planner" if len(slots) == 2 else next(iter(slots))
        return decision.nomination(frame, role, slots)
    if kind == "replay":
        return decision.replay(frame, read(stream), expected=args.expect)
    if kind == "report":
        from .report import render

        return render(frame, read(stream), expected=args.expect)
    if kind == "note":
        return decision.annotate(frame, read(stream), args.outcome, expected=args.expect)
    if kind == "review":
        requests = [read(stream, 4096)]
        if args.west_file is not None:
            with args.west_file.open("rb") as file:
                requests.append(read(file, 4096))
        result = decision.review(frame, requests=requests)
    else:
        require(kind == "run", "unknown-command")
        result = decision.review(frame, advisor=args.advisor)
    return decision.table(result) if args.table else result


def main():
    args = arguments().parse_args()
    try:
        if args.command == "event":
            from lfe import events

            doc = study.read_study(args.study)
            with args.records.open("rb") as source:
                key, payload = events.pack(doc["projects"], evidence.read_records(source), study=doc)
            context.from_event(key, payload)
            sys.stdout.buffer.write(payload)
            return 0
        if args.command == "mcp":
            session = mcp.Session(frame_for(args), args.host, args.role, args.inventory)
            return mcp.serve(session, sys.stdin.buffer, sys.stdout.buffer)
        value = run(args, sys.stdin.buffer)
        print(value if type(value) is str else encode(value).decode("ascii"))
        return 0
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError, IndexError):
        print("Study withheld. Check the input format, scope, evidence and digests.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
