"""Opt-in, synthetic integration checks. Only a fresh, disconnected Linux guest."""
import argparse
import concurrent.futures
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from capacity import store, study
from energy import examples
from lfe.catalog import ROOT, encode
from postgres import backend
from postgres import qualification as lab
from postgres.qualification import ORIGIN, Withheld, invoke, login, require
from . import reconcile
from .workspace import PostgresWorkspace

GENERATION = "a" * 32
NOW = examples.RECORDED + 300
LIMIT = 22
CASES = "energy/cases"
PAGE = "energy/changes"


def application(connect, tenant="a", generation=GENERATION, limit=LIMIT):
    return PostgresWorkspace(ORIGIN, tenant, generation, lambda: connect("mog_api"),
                             lambda: NOW, case_limit=limit)


def prepare(connect):
    """Start with a saved v2 transfer. Never take a connection string from the caller."""
    with connect("owner") as db:
        require(db.info.server_version == 170012 and db.info.host.startswith("/tmp/mog-db-")
                and db.execute("SHOW listen_addresses").fetchone() == ("",)
                and db.execute("SELECT inet_server_addr(), inet_client_addr()").fetchone()
                == (None, None), "isolated-server")
        db.execute("CREATE ROLE mog_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
        db.execute("CREATE ROLE mog_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        db.execute("GRANT CREATE ON DATABASE postgres TO mog_owner")
    # A normal migration owner must be sufficient. Keep the web role separate.
    with connect("mog_owner") as db:
        require(db.execute("SHOW is_superuser").fetchone() == ("off",), "migration-owner")
        db.execute((ROOT / "postgres/schema.sql").read_text())
        db.execute("INSERT INTO mog.members VALUES ('a','one','analyst'),('b','one','analyst'),"
                   "('a','two','analyst'),('a','reader','reader')")
    old = backend.PostgresApplication(ORIGIN, "a", lambda: connect("mog_api"), lambda: NOW)
    session = login(old, "one")
    code, receipt, _ = invoke(old, "one", "studies", study.defaults("headroom"), session)
    require(code == 201, "seed")
    new = application(connect)
    require(invoke(new, "one", CASES, session=session)[0] == 503, "extension-required")
    with connect("mog_owner") as db:
        db.execute((ROOT / "gridcore/planning.sql").read_text())
        require(invoke(new, "one", CASES, session=session)[0] == 503, "workspace-required")
        db.execute("INSERT INTO mog_planning.workspaces VALUES ('a',%s,%s,%s),('b',%s,%s,%s)",
                   (ORIGIN, GENERATION, LIMIT, ORIGIN, "b" * 32, LIMIT))
    new.ready()
    replicated = PostgresWorkspace(ORIGIN, "a", GENERATION, lambda: connect("mog_api"),
                                   case_limit=LIMIT, standby_required=True)
    require(invoke(replicated, "one", CASES, session=session)[0] == 503, "sender-missing")
    with connect("owner") as db:
        db.execute("ALTER ROLE mog_api SET synchronous_commit=off")
        require(invoke(new, "one", CASES, session=session)[0] == 503, "unsafe-commit")
        db.execute("ALTER ROLE mog_api RESET synchronous_commit")
    path = "studies/" + receipt["id"]
    require(invoke(new, "one", path, session=session)[:2] == (200, receipt), "transfer-upgrade")
    require(invoke(old, "one", path, session=session)[:2] == (200, receipt), "transfer-rollback")
    return session, receipt


def denied(connect, app, session, path, cursor):
    """Fail closed on the other tenant, schema drift, privilege drift and role changes."""
    import psycopg

    other = application(connect, "b", "b" * 32)
    other_cookie = login(other, "one")
    require(invoke(other, "one", path, session=session)[0] == 401, "tenant-cookie")
    require(invoke(other, "one", path, session=other_cookie)[0] == 404, "tenant-case")
    require(invoke(other, "one", PAGE, session=other_cookie)[1]["events"] == [], "tenant-page")
    require(other.stream != cursor["stream"], "tenant-stream")
    require(invoke(other, "one", "energy/twin/directory", session=session)[0] == 401, "facility-scope")
    for candidate in [application(connect, generation="c" * 32), application(connect, limit=1)]:
        require(invoke(candidate, "one", "session", {})[0] == 503, "wrong-replica")
    reader = login(app, "reader")
    require(invoke(app, "reader", path + "/brief", session=reader)[0] == 200, "brief")
    for route in [path, PAGE, path + "/export", "energy/twin/directory"]:
        require(invoke(app, "reader", route, session=reader)[0] == 403, "reader")
    with connect("mog_api") as db:
        for table in ("energy_cases", "energy_revisions", "audit", "workspaces"):
            require(db.execute("SELECT count(*) FROM mog_planning." + table).fetchone()
                    == (0,), "missing-scope")
        db.execute("SELECT set_config('mog.tenant', 'b', false)")
        require(db.execute("SELECT count(*) FROM mog_planning.energy_cases").fetchone()
                == (0,), "row-policy")
        try:
            db.execute("DELETE FROM mog_planning.audit")
        except psycopg.errors.InsufficientPrivilege:
            pass
        else:
            raise Withheld("privileged")
    with connect("owner") as db:
        for grant in ("UPDATE(head) ON mog_planning.energy_revisions",
                      "INSERT ON mog_planning.workspaces", "TRUNCATE ON mog_planning.audit",
                      "CREATE ON SCHEMA mog_planning", "CREATE ON SCHEMA public",
                      "UPDATE ON mog.sessions", "TRUNCATE ON mog.budget",
                      "UPDATE ON mog.schema_version", "CREATE ON DATABASE postgres"):
            db.execute("GRANT " + grant + " TO mog_api")
            require(invoke(app, "one", path, session=session)[0] == 503, "unsafe-grant")
            db.execute("REVOKE " + grant + " FROM mog_api")
            if grant == "UPDATE ON mog.sessions":
                # Table-level REVOKE can also remove the narrow column grant.
                db.execute("GRANT UPDATE(touched) ON mog.sessions TO mog_api")
            app.ready()
        for grant in ("INSERT ON mog.outbox", "SELECT ON mog.studies",
                      "DELETE ON mog.sessions", "UPDATE ON mog.budget"):
            db.execute("REVOKE " + grant + " FROM mog_api")
            require(invoke(app, "one", path, session=session)[0] == 503, "missing-grant")
            db.execute("GRANT " + grant + " TO mog_api")
            app.ready()
        db.execute("ALTER SCHEMA public RENAME TO alternate")
        app.ready()
        db.execute("ALTER SCHEMA alternate RENAME TO public")
        db.execute("ALTER TABLE mog.members DISABLE TRIGGER membership_change")
        require(invoke(app, "one", path, session=session)[0] == 503, "revocation-disabled")
        db.execute("ALTER TABLE mog.members ENABLE TRIGGER membership_change")
        db.execute("ALTER TABLE mog_planning.energy_cases DISABLE ROW LEVEL SECURITY")
        require(invoke(app, "one", path, session=session)[0] == 503, "unsafe-rls")
        db.execute("ALTER TABLE mog_planning.energy_cases ENABLE ROW LEVEL SECURITY")
        db.execute("DELETE FROM mog.members WHERE tenant='a' AND actor='reader'")
        db.execute("INSERT INTO mog.members VALUES ('a','reader','reader')")
        require(invoke(app, "reader", CASES, session=reader)[0] == 401, "stale-grant")
    app.ready()


def count(db):
    return db.execute("SELECT (SELECT count(*) FROM mog_planning.energy_cases), "
                      "(SELECT count(*) FROM mog_planning.energy_revisions), "
                      "(SELECT count(*) FROM mog_planning.audit)").fetchone()


def failures(connect, app, session, path, note):
    """Exercise immediate and commit-time failure with the very same request."""
    with connect("owner") as db:
        before = count(db)
        db.execute("ALTER TABLE mog_planning.audit ADD CONSTRAINT refuse "
                   "CHECK (event <> 'energy-annotated') NOT VALID")
        require(invoke(app, "one", path, note, session, key=lab.KEY + "-note")[0] == 503
                and count(db) == before, "audit-rollback")
        db.execute("ALTER TABLE mog_planning.audit DROP CONSTRAINT refuse")
        db.execute("CREATE TABLE mog_planning.gate (head text PRIMARY KEY)")
        db.execute("ALTER TABLE mog_planning.energy_revisions ADD CONSTRAINT block_new "
                   "FOREIGN KEY (head) REFERENCES mog_planning.gate(head) "
                   "DEFERRABLE INITIALLY DEFERRED NOT VALID")
        require(invoke(app, "one", path, note, session, key=lab.KEY + "-note")[0] == 503
                and count(db) == before, "commit-rollback")
        db.execute("ALTER TABLE mog_planning.energy_revisions DROP CONSTRAINT block_new")
    # A warning at transaction end represents an uncertain acknowledgement. The
    # revision exists on the server, so the retry must return the previous receipt.
    with connect("owner") as db:
        db.execute("""CREATE FUNCTION mog_planning.warn() RETURNS trigger AS $$
                      BEGIN RAISE WARNING 'uncertain'; RETURN NEW; END;
                      $$ LANGUAGE plpgsql""")
        db.execute("""CREATE CONSTRAINT TRIGGER warning AFTER INSERT ON mog_planning.energy_revisions
                      DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION mog_planning.warn()""")
        require(invoke(app, "one", path, note, session, key=lab.KEY + "-note")[0] == 503
                and count(db)[1] == before[1] + 1, "uncertain")
        db.execute("DROP TRIGGER warning ON mog_planning.energy_revisions")
        db.execute("DROP FUNCTION mog_planning.warn()")
    code, written, _ = invoke(app, "one", path, note, session, key=lab.KEY + "-note")
    require(code == 200, "retry")
    return written


def restore(connect, session, transfer, case, page):
    """Logical backup, clean database, same disposable cluster. No saved browser sessions."""
    import psycopg

    def withheld(app, receipt, reason):
        try:
            reconcile.inspect(app, receipt)
        except ValueError as exc:
            require(str(exc) == reason, "reconciliation-reason")
        else:
            raise Withheld("unsafe-recovery")

    source_app = application(connect)
    baseline = reconcile.inspect(source_app)
    require(baseline["rows"]["mog.studies"] == 1 and
            baseline["rows"]["mog_planning.energy_cases"] == LIMIT and
            baseline["rows"]["mog_planning.energy_revisions"] == LIMIT + 2, "recovery-scope")
    receipt = baseline["receipt"]
    withheld(source_app, receipt, "restored-sessions")
    with connect("owner") as db, TemporaryDirectory(dir="/tmp") as temp:
        source = db.info.host
        args = ["--host", source, "--username", "owner", "--no-password"]
        backup = str(Path(temp) / "lab.dump")
        for command in (["pg_dump", *args, "--format=custom", "--exclude-table-data=mog.sessions",
                         "--file", backup, "postgres"],
                        ["pg_restore", *args, "--exit-on-error", "--single-transaction",
                         "--dbname", "restored", backup]):
            if command[0] == "pg_restore":
                db.execute("CREATE DATABASE restored")
            subprocess.run(command, check=True, timeout=20, env=dict(os.environ, HOME=temp),
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def recovered(user):
            return psycopg.connect(host=source, user=user, dbname="restored", connect_timeout=3,
                                    autocommit=True, passfile=str(Path(source) / "empty-passfile"))

        require(reconcile.inspect(source_app) == baseline, "changed-source")
        app = application(recovered)
        app.ready()
        check = (ROOT / "gridcore/verify_sequences.sql").read_text()
        generator = "mog_planning.energy_revisions_rowid_seq"
        with recovered("mog_owner") as owner:
            owner.execute(check)
            initial = owner.execute("SELECT last_value,is_called FROM " + generator).fetchone()
            owner.execute("SELECT setval(%s,1,false)", (generator,))
        # Row receipts alone cannot detect an unsafe next identity value.
        require(reconcile.inspect(app, receipt)["matched"], "row-check-only")
        try:
            with recovered("mog_owner") as owner:
                owner.execute(check)
        except psycopg.errors.RaiseException as exc:
            require("sequence unsafe" in str(exc), "wrong-sequence-failure")
        else:
            raise Withheld("sequence-regression")
        with recovered("mog_owner") as owner:
            owner.execute("SELECT setval(%s,%s,%s)", (generator, *initial))
            owner.execute(check)
        require(reconcile.inspect(app, receipt) == dict(baseline, sessions=0, matched=True),
                "reconciled")
        withheld(app, "d" * 64, "different-recovery-point")
        # Simulate loss of a read-only audit row that is not part of the evidence note chain.
        with recovered("owner") as copy:
            change = "UPDATE mog_planning.audit SET event=%s WHERE tenant='a' AND event=%s"
            require(copy.execute(change, ("missing-log", "energy-history")).rowcount > 0, "seed-history")
            withheld(app, receipt, "different-recovery-point")
            copy.execute(change, ("energy-history", "missing-log"))
        require(reconcile.inspect(app, receipt)["matched"], "recovery-retry")
        require(invoke(app, "one", CASES, session=session)[0] == 401, "restored-session")
        restored = login(app, "one")
        for route, expected in [("studies/" + transfer["id"], transfer),
                                (CASES + "/" + case["id"] + "/export", case["package"]),
                                (PAGE, page)]:
            require(invoke(app, "one", route, session=restored)[:2] == (200, expected), "restore")
        fresh = dict(key=lab.KEY + "-after-restore")
        request = study.defaults("headroom")
        created = invoke(app, "one", "studies", request, restored, **fresh)
        retry = invoke(app, "one", "studies", request, restored, **fresh)
        require((created[0], retry[0]) == (201, 200) and created[1] == retry[1],
                "write-after-restore")
        with recovered("mog_owner") as owner:
            owner.execute(check)
        with recovered("owner") as copy:
            copy.execute("UPDATE mog_planning.energy_revisions SET notification='{}'::bytea "
                         "WHERE id=%s", (case["id"],))
            require(invoke(app, "one", PAGE, session=restored)[0] == 409, "damaged-copy")
        try:
            reconcile.inspect(app)
        except store.Deny as exc:
            require(exc.code == 409, "evidence-drift")
        else:
            raise Withheld("invalid-evidence")


def facility_roundtrip(connect, first, second, session):
    """Same review transaction on two API instances. The operator retains the record."""
    from hardware.values import digest

    root = "energy/twin/"
    status, facility, _ = invoke(first, "one", root+"examples/ridge", session=session)
    require(status == 200 and not facility["report"]["operational_authority"], "facility")
    record = facility["record"]
    p = facility["report"]["proposals"][0]

    def submit(app, before):
        def request(env, reply):
            return app(dict(env, HTTP_X_MOG_HEAD=before), reply)
        return invoke(request, "one", root+"actions", dict(record=record, action=dict(
            kind="simulate", profile=p["profile"], proposal=p["sha256"], confirmed=True, fault="none")),
            session, key="TwinOffline")

    require(submit(first, "f"*64)[0] == 409, "stale-facility")
    outcome, saved, _ = submit(first, record["head"])
    require(outcome == 200 and saved["report"]["jobs"][0]["photo"]["synthetic"]
            and saved["report"]["audit"][0]["outcome"] == "recorded", "exercise")
    require(invoke(second, "one", root+"replay", saved["record"], session)[:2] == (200, saved),
            "replica-replay")
    audit = "twin-recorded." + digest(saved["report"]["audit"][0])
    with connect("owner") as db:
        require(db.execute("SELECT tenant,actor,role,study_id FROM mog_planning.audit WHERE event=%s",
                           (audit,)).fetchall() == [("a", "one", "analyst", None)], "facility-audit")
    return saved


def exercise(connect, restart):
    session, transfer = prepare(connect)
    first, second = application(connect), application(connect)
    body = examples.example("home")

    def submit(app):
        return invoke(app, "one", CASES, body, session)[:2]

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(submit, [first, second] * 2))
    require(sorted(code for code, _ in results) == [200, 200, 200, 201]
            and all(row == results[0][1] for _, row in results), "concurrent-capture")
    case = results[0][1]
    path = CASES + "/" + case["id"]
    require(invoke(first, "one", CASES, examples.example("fleet"), session)[0] == 409, "conflict")
    note = dict(head=case["acknowledged_head"], action="propose", reason="request-evidence")
    proposal = failures(connect, second, session, path + "/reviews", note)
    require(invoke(first, "one", path + "/reviews", note, session,
                   key=lab.KEY + "-stale")[0] == 409, "stale-head")
    decision = dict(head=proposal["acknowledged_head"], action="respond", reason="challenge")
    peer = login(second, "two")
    code, reviewed, _ = invoke(second, "two", path + "/reviews", decision, peer)
    require(code == 201 and not reviewed["brief"]["engineering_signoff"], "second-person")
    before = invoke(first, "one", PAGE, session=session)[1]
    require(len(before["events"]) == 3 and before["cursor"] == reviewed["acknowledged_head"],
            "review-feed")
    denied(connect, second, session, path, before)
    retained = facility_roundtrip(connect, first, second, session)
    restart()
    require(invoke(first, "one", "energy/twin/replay", retained["record"], session)[:2]
            == (200, retained), "facility-restart")
    require(invoke(first, "one", PAGE, session=session)[:2] == (200, before), "restart")
    for i in range(1, LIMIT):
        code, _, _ = invoke(first, "two", CASES, body, peer, key=lab.KEY + str(i))
        require(code == 201, "page-item")
    require(invoke(second, "two", CASES, body, peer, key=lab.KEY + "full")[0] == 409, "quota")
    index = invoke(first, "one", CASES, session=session)[1]
    tail = invoke(second, "one", CASES + "/before/" + index["before"], session=session)[1]
    require(len(index["cases"]) == 20 and len(tail["cases"]) == 2 and
            tail["cases"][-1]["id"] == case["id"] and index["usage"]["cases"] == LIMIT and
            index["usage"]["revisions"] == LIMIT + 2, "keyset")
    page = invoke(first, "one", PAGE, session=session)[1]
    restore(connect, session, transfer, reviewed, page)
    return dict(status="matched", database_tested=True, server=lab.VERSION, psycopg=lab.DRIVER,
                reconciled_cases=LIMIT, reconciled_transfers=1, audit_drift_refused=True,
                instances=2, concurrent_retries=3, committed_cases=LIMIT, revisions=LIMIT + 2,
                facility_replay=True, facility_audit=True, facility_external_record=True,
                transfer_upgrade=True, previous_transfer_reader=True, role_drift_refused=True,
                unprivileged_migration=True, sequence_check=True, sequence_drift_refused=True,
                commit_rollback=True, uncertain_commit_replayed=True, synchronous_gate=True,
                restart=True, logical_restore=True, old_session_refused=True,
                network_tested=False, failover_tested=False, operational_authority=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-disposable-lab", action="store_true")
    args = parser.parse_args(argv)
    if not args.run_disposable_lab:
        print('{"status":"disabled","database_tested":false}')
        return 0
    try:
        require(sys.platform == "linux" and os.geteuid() == 65532 and
                os.listdir("/sys/class/net") == ["lo"], "isolated-guest-required")
        for name in ("pg_dump", "pg_restore"):
            require(shutil.which(name) and lab.VERSION in subprocess.check_output(
                [name, "--version"], text=True, timeout=5).split(), "tool-version")
        result = lab.disposable(exercise, lab.DRIVER)
    except Exception as exc:
        print(encode(dict(status="withheld", reason=str(exc) if isinstance(exc, Withheld)
                          else "lab-failure")).decode())
        return 2
    print(encode(result).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
