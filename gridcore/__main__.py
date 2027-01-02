"""Operator command. Explicit initialization, serving, quiescent recovery and offline replay."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from lfe.catalog import encode, require, sha
from . import changes, local, server, settings


def parser():
    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = root.add_subparsers(dest="action", required=True)

    def command(name):
        return actions.add_parser(name, allow_abbrev=False)

    command("version")
    command("inventory")
    check = command("self-check")
    check.add_argument("--expect", required=True)
    check.add_argument("--file-index", action="store_true")
    info = command("settings")
    info.add_argument("--bundle", required=True, type=Path)
    for name in ("baseline", "reconcile"):
        cmd = command(name)
        cmd.add_argument("--bundle", required=True, type=Path)
        cmd.add_argument("--expect", required=True)
        if name == "reconcile":
            cmd.add_argument("--receipt", required=True)
    for name in ("init", "backup", "restore", "serve"):
        cmd = command(name)
        cmd.add_argument("--bundle", required=True, type=Path)
        cmd.add_argument("--expect")
        cmd.add_argument("--data", required=name != "serve", type=Path)
        if name == "backup":
            cmd.add_argument("--new", required=True, type=Path)
        if name == "restore":
            cmd.add_argument("--copy", required=True, type=Path)
            cmd.add_argument("--receipt", required=True)
        if name == "serve":
            cmd.add_argument("--runtime", required=True, type=Path)
            cmd.add_argument("--inside-container", action="store_true")
    probe = command("probe")
    probe.add_argument("kind", choices=("live", "ready", "metrics", "sample", "prometheus", "drain"))
    probe.add_argument("--runtime", required=True, type=Path)
    consume = command("consume")
    consume.add_argument("--stream", required=True)
    consume.add_argument("--inbox", required=True, type=Path)
    consume.add_argument("--new", action="store_true")
    status = command("checkpoint")
    status.add_argument("--stream", required=True)
    status.add_argument("--receipt", help="match an independently retained review checkpoint")
    status.add_argument("--inbox", required=True, type=Path)
    status.add_argument("--purpose", choices=("offline", "publish", "consume"), default="offline")
    return root


def ingest(opts):
    status = opts.action == "checkpoint"
    new = not status and opts.new
    path = opts.inbox.absolute()
    local.private(path.parent)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(path) + suffix)
        require(not sidecar.is_symlink(), "subscriber-link")
        if sidecar.exists():
            require(not new and suffix == "-journal", "subscriber-sidecar")
            local.owned(sidecar)
    if not status:
        raw = sys.stdin.buffer.read(changes.MAX_PAGE + 1)
        page = changes.parse(raw, opts.stream)
    if new:
        require(page["after"] is None, "initial-page-required")
        # A well-formed but out-of-order first page must not strand an empty file.
        with TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / "inbox"
            staged.touch(mode=0o600, exist_ok=False)
            with closing(local.open_existing(staged)) as db:
                db.row_factory = None
                result = changes.project(db, opts.stream, raw)
            local.sync(staged)
            os.link(staged, path)
        local.sync(path.parent)
        return result
    local.owned(path)
    with closing(local.open_existing(path)) as db:
        db.row_factory = None
        if status:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            result = changes.checkpoint(db, opts.stream, opts.purpose)
            require(opts.receipt is None or opts.receipt == result["receipt"], "checkpoint-mismatch")
            return result
        require(changes.existing(db, opts.stream, "offline"), "missing-subscriber")
        return changes.project(db, opts.stream, raw)


def execute(opts):
    if opts.action == "settings":
        doc = settings.read(opts.bundle)
        return dict(revision=doc["revision"], settings_sha256=sha(encode(doc)),
                    stream=changes.stream_id(doc["tenant"], doc["generation"]),
                    backend=doc["backend"], credentials_checked=False, operational_authority=False)
    if opts.action == "self-check":
        from . import selfcheck

        return selfcheck.file_index(opts.expect) if opts.file_index else selfcheck.verify(opts.expect)
    if opts.action == "inventory":
        from . import inventory

        return dict(revision="mog.service-code/v1", code_sha256=inventory.fingerprint(),
                    authenticated=False, operational_authority=False)
    if opts.action == "version":
        return dict(revision="mog.private-service/v1", settings=settings.REVISION,
                    feed=changes.REVISION, mode="synthetic", operational_authority=False)
    if opts.action in ("consume", "checkpoint"):
        return ingest(opts)
    if opts.action == "probe":
        if opts.kind == "prometheus":
            from .metrics import prometheus

            sys.stdout.write(prometheus(server.probe(opts.runtime, "metrics")))
            return None
        return server.probe(opts.runtime, opts.kind)
    if opts.action == "serve":
        require(not opts.inside_container or opts.expect, "settings-pin-required")
        return server.serve(opts.bundle, opts.runtime, opts.data, opts.expect, opts.inside_container)
    doc = settings.read(opts.bundle, opts.expect)
    if opts.action in ("baseline", "reconcile"):
        from . import reconcile, workspace

        require(doc["backend"] == "postgres", "postgres-only")
        app = workspace.PostgresWorkspace(connect=settings.connections(opts.bundle, doc),
                                          **settings.identity(doc))
        return reconcile.inspect(app, getattr(opts, "receipt", None))
    if opts.action == "backup":
        return local.backup(opts.data, doc, opts.new)
    if opts.action == "restore":
        return local.provision(opts.data, doc, source=opts.copy, receipt=opts.receipt)
    require(opts.action == "init", "no-action")
    return local.provision(opts.data, doc)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    opts = parser().parse_args(argv)
    previous = os.umask(0o077)
    try:
        settings.unique_flags(argv)
        result = execute(opts)
        if result is not None:
            print(encode(result).decode())
        return 0
    except (Exception, KeyboardInterrupt):
        print("Withheld. Check configuration, storage, permissions and service health.",
              file=sys.stderr)
        return 2
    finally:
        os.umask(previous)


if __name__ == "__main__":
    raise SystemExit(main())
