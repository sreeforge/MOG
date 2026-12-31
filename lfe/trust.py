"""Owner-managed, single-target trust history for a disconnected reviewer."""
from contextlib import contextmanager
from datetime import timezone
import os
from pathlib import Path
import sqlite3
import stat
from tempfile import TemporaryDirectory

from . import approval
from .catalog import HEX, ROOT, decode, encode, require, sha

VERSIONS = ("mog.lfe-trust/v1", *approval.COLLECTORS)
SCHEMA = """CREATE TABLE policies (
    position INTEGER PRIMARY KEY,
    action TEXT NOT NULL CHECK (action IN ('init', 'rotate', 'withdraw')),
    recorded TEXT NOT NULL,
    policy BLOB NOT NULL,
    digest TEXT UNIQUE NOT NULL CHECK (length(digest) = 64)
)"""


def _private(path, *, new=False):
    path = Path(path).absolute()
    folder = path.parent
    require(path.resolve() == path and not path.is_relative_to(ROOT) and folder.is_dir()
            and folder.stat().st_uid == os.getuid() and not folder.stat().st_mode & 0o077,
            "private-folder-required")
    if new:
        require(not path.exists() and not path.is_symlink(), "output-exists")
    else:
        state = path.lstat()
        require(stat.S_ISREG(state.st_mode) and state.st_uid == os.getuid()
                and state.st_nlink == 1 and not state.st_mode & 0o077, "private-store-required")
    return path


@contextmanager
def _transaction(path, *, write=False, new=False):
    mode = "rw" if write else "ro"
    db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, isolation_level=None, timeout=3)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",), "trust-journal-mode")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if new:
            db.execute(SCHEMA)
        objects = db.execute("SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL").fetchall()
        require(objects == [(SCHEMA,)], "unexpected-trust-schema")
        yield db
        db.execute("COMMIT")
    finally:
        db.close()


def _entry(rows, policy, action, when):
    """Chain the public summary to the preceding transition and the exact canonical policy."""
    approval.instant(when)
    require(type(policy) is dict, "trust-policy")
    approval.validate(policy, policy.get("registry"), policy.get("architecture"))
    require((not rows and action == "init") or (rows and action in ("rotate", "withdraw")),
            "trust-transition")
    last = rows[-1] if rows else None
    fingerprint = sha(encode(policy))
    if last:
        require(last["target"] == policy["target"], "trust-target-changed")
        if action == "withdraw":
            require(last["action"] != "withdraw" and fingerprint == last["trust_sha256"],
                    "not-active-policy")
        else:
            require(policy["generation"] > last["generation"], "trust-generation")
            require(VERSIONS.index(policy["revision"]) >= VERSIONS.index(last["policy_revision"]),
                    "trust-downgrade")
    row = dict(position=len(rows) + 1, action=action, recorded=when, target=policy["target"],
               generation=policy["generation"], policy_revision=policy["revision"],
               previous_sha256=last["entry_sha256"] if last else None, trust_sha256=fingerprint)
    return dict(row, entry_sha256=sha(encode(row)))


def _read(db):
    rows = []
    query = "SELECT position, action, recorded, policy, digest FROM policies ORDER BY position"
    for index, action, when, data, digest in db.execute(query):
        policy = decode(data, approval.MAX_FILE)
        entry = _entry(rows, policy, action, when)
        require(index == entry["position"] and digest == entry["entry_sha256"] and
                encode(policy) == data, "trust-history-mismatch")
        rows.append(entry)
    require(rows, "empty-trust-store")
    return rows, policy


def _record(db, rows, policy, action):
    when = approval.current().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = _entry(rows, policy, action, when)
    if action != "withdraw":
        require(approval.current() < approval.instant(policy["valid_until"]), "trust-expired")
    db.execute("INSERT INTO policies VALUES(?,?,?,?,?)",
               (row["position"], action, when, encode(policy), row["entry_sha256"]))
    return row


def manage(action, store, *, source=None, previous=None):
    """Provision out of band. Rotation and withdrawal require the operator's expected head."""
    require(action in ("init", "rotate", "withdraw", "history"), "trust-action")
    path = _private(store, new=action == "init")
    if action in ("init", "rotate"):
        policy = decode(approval.read_small(source), approval.MAX_FILE)
    if action == "init":
        with TemporaryDirectory(prefix="mog-trust-", dir=path.parent) as tmp:
            stage = Path(tmp) / "policies.sqlite"
            stage.touch(mode=0o600, exist_ok=False)
            with _transaction(stage, write=True, new=True) as db:
                entry = _record(db, [], policy, action)
            os.link(stage, path)
            return entry
    with _transaction(path, write=action != "history") as db:
        rows, current = _read(db)
        if action == "history":
            return dict(revision="mog.lfe-trust-history/v1", entries=rows, head=rows[-1]["entry_sha256"],
                        withdrawn=rows[-1]["action"] == "withdraw")
        require(type(previous) is str and HEX.fullmatch(previous) and previous == rows[-1]["entry_sha256"],
                "trust-head-changed")
        return _record(db, rows, current if action == "withdraw" else policy, action)


@contextmanager
def active(path):
    """Hold a rollback-journal read transaction for the lifetime of one local review."""
    with _transaction(_private(path)) as db:
        rows, policy = _read(db)
        require(rows[-1]["action"] != "withdraw", "trust-withdrawn")
        yield policy
