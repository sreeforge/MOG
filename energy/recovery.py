"""Offline SQLite recovery for a dedicated, trusted, quiescent planning workspace."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time

from capacity import store
from lfe.catalog import HEX, ROOT, encode, require
from lfe.layers import file_hash
from . import storage

MAX_BYTES = 512 * 1024 * 1024


def _source(path):
    path = Path(path).absolute()
    require(path.resolve() == path and not path.is_relative_to(ROOT) and path.is_file()
            and 0 < path.stat().st_size <= MAX_BYTES, "invalid-source")
    return path


def _standalone(path):
    for ext in ("-wal", "-shm", "-journal"):
        other = Path(str(path) + ext)
        require(not other.exists() and not other.is_symlink(), "sidecar-present")


def _read(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    return db


def inspect(path):
    """Verify the complete snapshot, including original transfer studies, with no writes."""
    path = _source(path)
    _standalone(path)
    with closing(_read(path)) as db:
        db.execute("BEGIN")
        storage.check_schema(db)
        require(db.execute("PRAGMA integrity_check(1)").fetchone()[0] == "ok"
                and not db.execute("PRAGMA foreign_key_check").fetchone(), "database-check")
        require(not db.execute("SELECT 1 FROM sessions LIMIT 1").fetchone(), "live-sessions")
        now = int(time.time())
        transfers = cases = revisions = 0
        for row in db.execute("SELECT * FROM studies"):
            tx = store.Transaction(db, (row["tenant"], "offline", "reader", "offline"), now)
            tx.saved(row)
            transfers += 1
        for row in db.execute("SELECT tenant,id FROM energy_cases"):
            tx = store.Transaction(db, (row["tenant"], "offline", "reader", "offline"), now)
            package = storage.read(tx, row["id"])
            cases += 1
            revisions += 1 + len(package["case"]["notes"])
        counts = db.execute("SELECT event,count(*) FROM audit WHERE event IN "
                            "('energy-captured','energy-annotated','study-saved','proposal-saved') "
                            "GROUP BY event")
        events = dict(counts)
        require(cases == events.get("energy-captured", 0)
                and revisions - cases == events.get("energy-annotated", 0)
                and transfers == events.get("study-saved", 0) + events.get("proposal-saved", 0),
                "audit-count")
    return dict(revision="mog.workspace-copy/v1", study_count=transfers, case_count=cases,
                revision_count=revisions, sessions=0, bytes=path.stat().st_size,
                sha256=file_hash(path), authenticated=False, operational_authority=False)


def copy(source, destination, *, receipt=None):
    """Backup via SQLite, or verify an existing detached copy before restoring to a new path."""
    source = _source(source)
    destination = Path(destination).absolute()
    parent = destination.parent
    require(parent.is_dir() and parent.resolve() == parent and not parent.is_relative_to(ROOT)
            and not destination.is_symlink() and not destination.exists(), "new-path-required")
    _standalone(destination)
    with TemporaryDirectory(dir=parent) as tmp:
        staged = Path(tmp) / "verified.db"
        if receipt is None:
            # Only the temporary copy is modified. Never import old browser sessions.
            with closing(_read(source)) as original, closing(sqlite3.connect(staged)) as db:
                storage.check_schema(original)
                deadline = time.monotonic() + 30

                def progress(status, remaining, pages):
                    require(time.monotonic() <= deadline, "backup-timeout")

                original.backup(db, pages=128, progress=progress)
                db.execute("PRAGMA trusted_schema=OFF")
                storage.check_schema(db)
                db.execute("PRAGMA journal_mode=DELETE")
                db.execute("PRAGMA secure_delete=ON")
                with db:
                    db.execute("DELETE FROM sessions")
        else:
            require(type(receipt) is str and HEX.fullmatch(receipt), "receipt-required")
            _standalone(source)
            shutil.copyfile(source, staged)
            require(file_hash(staged) == receipt, "wrong-checkpoint")
        staged.chmod(0o600)
        result = inspect(staged)
        require(receipt is None or result["sha256"] == receipt, "changed-snapshot")
        with staged.open("rb") as f:
            os.fsync(f.fileno())
        _standalone(destination)
        os.link(staged, destination)
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("backup", "restore"):
        p = sub.add_parser(command, allow_abbrev=False)
        p.add_argument("--source", type=Path, required=True)
        p.add_argument("--new", type=Path, required=True)
        if command == "restore":
            p.add_argument("--receipt", required=True)
    args = parser.parse_args(argv)
    try:
        result = copy(args.source, args.new, receipt=getattr(args, "receipt", None))
        print(encode(result).decode("ascii"))
        return 0
    except (ValueError, OSError, sqlite3.Error, store.Deny, TypeError, IndexError, KeyError):
        print("Withheld. Check source, revision, database, receipt and destination.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
