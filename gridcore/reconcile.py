"""Read-only logical recovery drill for one registered PostgreSQL tenant."""
import hashlib

from capacity import store
from energy import storage
from lfe.catalog import HEX, encode, require, sha
from postgres.backend import Statements

REVISION = "mog.postgres-reconciliation/v1"

# Stable order across same-version logical restore, independent of physical pages and collation.
# Browser sessions must be absent at recovery. Server-side sequences, certificates, grants and
# other tenants are separate administrator checks, outside this row-level receipt.
BASE = (("mog.members", 'actor COLLATE "C"'), ("mog.budget", 'actor COLLATE "C"'),
        ("mog.studies", 'id COLLATE "C"'), ("mog.outbox", 'study_id COLLATE "C"'),
        ("mog.audit", "seq"))
PLANNING = (("mog_planning.workspaces", 'tenant COLLATE "C"'),
            ("mog_planning.energy_cases", "rowid"),
            ("mog_planning.energy_revisions", "rowid"), ("mog_planning.audit", "seq"))


def scan(conn, tx, tables, digest, counts):
    """Only static identifiers. Bound client memory by streaming a few rows per fetch."""
    notes = 0
    for table, order in tables:
        count = 0
        digest.update(encode([table]) + b"\n")
        with conn.cursor(name="mog_recovery_scan") as rows:
            rows.itersize = 4
            rows.execute("SELECT * FROM " + table + " WHERE tenant=%s ORDER BY " + order,
                         (tx.tenant,))
            for row in rows:
                require(row["tenant"] == tx.tenant, "recovery-scope")
                if table == "mog.studies":
                    tx.saved(row)
                if table == "mog_planning.energy_cases":
                    package = storage.read(tx, row["id"])
                    notes += 1 + len(package["case"]["notes"])
                # Bind all fields including retry keys, payloads, review ancestry and read audits.
                data = {k: {"bytes_sha256": sha(v)} if isinstance(v, bytes) else v
                        for k, v in row.items()}
                digest.update(encode(data) + b"\n")
                count += 1
        counts[table] = count
    return notes


def inspect(app, receipt=None):
    """Requires administrator-fenced traffic and a trusted external receipt for comparison."""
    require(receipt is None or type(receipt) is str and HEX.fullmatch(receipt), "receipt")
    counts = {}
    digest = hashlib.sha256(encode([REVISION, app.stream]) + b"\n")
    with app.checked(snapshot=True) as conn:
        tx = store.Transaction(Statements(conn), (app.tenant, "offline", "reader", "offline"),
                               int(app.clock()))
        sessions = conn.execute("SELECT count(*) AS n FROM mog.sessions WHERE tenant=%s",
                                (app.tenant,)).fetchone()["n"]
        require(receipt is None or sessions == 0, "restored-sessions")
        scan(conn, tx, BASE, digest, counts)
        require(counts["mog.studies"] == counts["mog.outbox"], "study-count")
        conn.execute("SET LOCAL search_path = pg_catalog, mog_planning, mog, pg_temp")
        revisions = scan(conn, tx, PLANNING, digest, counts)
        require(counts["mog_planning.workspaces"] == 1 and
                counts["mog_planning.energy_cases"] <= app.case_limit and
                counts["mog_planning.energy_revisions"] == revisions, "planning-count")
    actual = digest.hexdigest()
    require(receipt is None or actual == receipt, "different-recovery-point")
    return dict(revision=REVISION, receipt=actual, rows=counts, sessions=sessions,
                matched=receipt is not None, authenticated=False, operational_authority=False)
