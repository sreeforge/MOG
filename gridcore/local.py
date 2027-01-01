"""One owner per volume, explicit first boot and non-destructive offline recovery."""
from contextlib import closing, contextmanager
import fcntl
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import time
from threading import Lock

from capacity import api, store
from energy import recovery, storage
from lfe.catalog import ROOT, encode, require
from lfe.layers import file_hash
from review.core import digest
from . import settings
from .workspace import Workspace

NAME = "workspace.db"
MARK = "identity.json"
LOW_WATER = 256 * 1024 * 1024
HIGH_WATER = 384 * 1024 * 1024


def private(directory):
    root = Path(directory).absolute()
    attrs = root.stat()
    require(root.resolve() == root and not root.is_relative_to(ROOT) and stat.S_ISDIR(attrs.st_mode)
            and attrs.st_uid == os.geteuid() and not attrs.st_mode & 0o077, "private-directory")
    return root


def owned(path):
    attrs = path.lstat()
    require(stat.S_ISREG(attrs.st_mode) and attrs.st_nlink == 1 and attrs.st_size > 0
            and attrs.st_uid == os.geteuid() and not attrs.st_mode & 0o077, "private-file")
    return attrs


def identity(doc):
    require(settings.validate(doc)["backend"] == "sqlite", "local-settings-required")
    return dict(revision="mog.private-volume/v1", **settings.identity(doc))


def grants(doc):
    return {row["subject"]: (doc["tenant"], row["role"]) for row in doc["clients"]}


def sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def provision(directory, doc, *, source=None, receipt=None):
    """Create a NEW directory. Publish the identity file last. Never repair in place."""
    marker = identity(doc)
    root = Path(directory).absolute()
    require(root.resolve() == root and not root.is_relative_to(ROOT) and root.parent.is_dir()
            and not root.is_symlink() and not root.exists(), "new-volume-required")
    require((source is None) == (receipt is None), "restore-pair")
    if source is not None:
        source = Path(source).absolute()
        attrs = owned(source)
        require(source.resolve() == source and not source.is_relative_to(ROOT)
                and attrs.st_size <= recovery.MAX_BYTES, "invalid-copy")
        checksum = file_hash(source)
        require(digest([marker, checksum]) == receipt, "different-backup")
    root.mkdir(mode=0o700)
    path = root / NAME
    if source is None:
        path.touch(mode=0o600, exist_ok=False)
        Workspace(path, doc["origin"], doc["tenant"], doc["generation"], grants(doc),
                  case_limit=doc["case_limit"])
    else:
        recovery.copy(source, path, receipt=checksum)
    with closing(open_existing(path)) as db:
        inspect(db, doc)
    sync(path)
    with (root / MARK).open("xb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(encode(marker))
        stream.flush()
        os.fsync(stream.fileno())
    sync(root)
    sync(root.parent)
    return dict(status="restored" if source else "initialized", identity_sha256=digest(marker))


def open_existing(path):
    """mode=rw prevents an application restart from creating a replacement database."""
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=2)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        return db
    except BaseException:
        db.close()
        raise


def inspect(db, doc):
    storage.check_schema(db)
    require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
            and db.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
            and not db.execute("PRAGMA foreign_key_check").fetchone(), "unhealthy-volume")
    for table in ("studies", "sessions", "budget", "audit", "outbox", "energy_cases",
                  "energy_revisions"):
        require(not db.execute("SELECT 1 FROM " + table + " WHERE tenant<>? LIMIT 1",
                               (doc["tenant"],)).fetchone(), "foreign-tenant")


@contextmanager
def lease(directory, doc):
    """Requires reliable local locking and separate storage-level fencing."""
    root = private(directory)
    marker = identity(doc)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(owned(root / MARK).st_size < 1024 and (root / MARK).read_bytes() == encode(marker),
                "different-volume")
        path = root / NAME
        require(owned(path).st_size <= recovery.MAX_BYTES, "oversize-volume")
        for suffix in ("-journal", "-shm", "-wal"):
            sidecar = root / (NAME + suffix)
            require(not sidecar.is_symlink(), "sidecar-link")
            if sidecar.exists():
                require(suffix == "-journal", "unexpected-journal")
                attrs = sidecar.stat()
                require(stat.S_ISREG(attrs.st_mode) and attrs.st_uid == os.geteuid()
                        and attrs.st_nlink == 1 and not attrs.st_mode & 0o077, "unsafe-journal")
        # Opening read/write lets SQLite recover a hot rollback journal before read-only checks.
        with closing(open_existing(path)) as db:
            inspect(db, doc)
        yield path
    finally:
        os.close(fd)


def backup(directory, doc, destination):
    with lease(directory, doc) as path:
        result = recovery.copy(path, destination)
        sync(Path(destination).absolute().parent)
        return dict(revision="mog.private-copy/v1", copy=result,
                    receipt=digest([identity(doc), result["sha256"]]))


class Unready(api.Unavailable):
    """Safe operator-facing categories. Never include an exception message or path."""


class Local(Workspace):
    """The host holds lease() for the entire lifetime of this instance."""

    def __init__(self, path, doc, clock=time.time):
        # Provisioning is the only path allowed to initialize a database. A runtime
        # restart always opens an existing file, including its first transaction.
        self.marker = encode(identity(doc))
        self.bind(doc["tenant"], doc["generation"], doc["case_limit"])
        self.configure(doc["origin"], clock)
        self.stamp = owned(path)
        self.directory = path.parent.stat()
        self.path = path
        self._lock = Lock()
        self._grants = grants(doc)
        self._prune = True
        self.metrics = {}

    def check(self):
        try:
            attrs = owned(self.path)
            parent = private(self.path.parent)
            marker = parent / MARK
            if (not os.path.samestat(attrs, self.stamp)
                    or not os.path.samestat(self.directory, parent.stat())
                    or owned(marker).st_size != len(self.marker) or marker.read_bytes() != self.marker):
                raise Unready("volume-identity")
            free = shutil.disk_usage(parent).free
            self.metrics = dict(workspace_bytes=attrs.st_size, free_bytes=free)
            if attrs.st_size >= HIGH_WATER:
                raise Unready("workspace-full")
            if free < LOW_WATER:
                raise Unready("volume-low")
        except (OSError, ValueError) as exc:
            raise Unready("volume-inaccessible") from exc

    @contextmanager
    def connection(self):
        with self._lock:
            self.check()
            with closing(open_existing(self.path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    storage.check_schema(db)
                except ValueError as exc:
                    raise Unready("schema") from exc
                if self._prune:
                    old = db.execute("SELECT DISTINCT actor,role,initiator FROM sessions").fetchall()
                    for actor, role, initiator in old:
                        if initiator != actor or self._grants.get(actor) != (self.tenant, role):
                            db.execute("DELETE FROM sessions WHERE actor=? AND initiator=?",
                                       (actor, initiator))
                            principal = (self.tenant, actor, role, initiator)
                            store.Transaction(db, principal, int(self.clock())).audit(
                                "host-invalidated-sessions")
                yield db
            self._prune = False

    @contextmanager
    def transaction(self, env):
        with self.connection() as db:
            yield store.Transaction(db, self.principal(env), int(self.clock()))

    def ready(self):
        with self.connection():
            return dict(backend="sqlite", **self.metrics)

    def replace_grant(self, *args, **kwargs):
        raise RuntimeError("replace the immutable settings and restart under the volume lease")
