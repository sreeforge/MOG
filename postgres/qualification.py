"""Opt-in integration checks for a fresh disposable PostgreSQL 17.12 lab only.

Never accepts an existing database, network endpoint or user connection string.
The offline test suite does not invoke the lab.
"""
import argparse
from contextlib import contextmanager
import importlib.metadata
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from capacity import store, study
from .backend import PostgresApplication

ORIGIN = "https://lab.example.invalid"
VERSION = "17.12"
DRIVER = "3.3.11"
KEY = "test-transfer-000001"


class Withheld(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Withheld(reason)


def invoke(app, subject, path, payload=None, session=None, *, initiator=None, key=KEY):
    raw = b"" if payload is None else study.encoded(payload)
    env = {"HTTP_HOST": ORIGIN[8:], "wsgi.url_scheme": "https", "HTTP_ORIGIN": ORIGIN,
           "REMOTE_USER": subject, "mog.initiator": initiator, "PATH_INFO": "/v1/" + path,
           "REQUEST_METHOD": "GET" if payload is None else "POST", "CONTENT_TYPE": "application/json",
           "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw),
           "HTTP_IDEMPOTENCY_KEY": key}
    if session:
        env.update(HTTP_COOKIE=session[0], HTTP_X_CSRF_TOKEN=session[1])
    info = []
    data, = app(env, lambda status, headers: info.extend((int(status[:3]), dict(headers))))
    code, headers = info
    result = json.loads(data) if headers["Content-Type"].startswith("application/json") else data
    return code, result, headers


def login(app, subject, initiator=None):
    code, data, headers = invoke(app, subject, "session", {}, initiator=initiator)
    require(code == 201, "session")
    return headers["Set-Cookie"].split(";")[0], data["csrf"]


def check_revocation(owner, first, second):
    """Advance a second connection between snapshot acquisition and revocation."""
    import psycopg
    owner.execute("INSERT INTO mog.members VALUES ('a','late','analyst')")
    for level in ("REPEATABLE READ", "SERIALIZABLE"):
        try:
            with owner.transaction():
                owner.execute("SET TRANSACTION ISOLATION LEVEL " + level)
                require(owner.execute("SELECT role FROM mog.members WHERE actor='late'").fetchone()
                        == ("analyst",), "snapshot")
                later = login(first, "late")
                owner.execute("DELETE FROM mog.members WHERE actor='late'")
        except psycopg.errors.InvalidTransactionState as exc:
            require(exc.sqlstate == "25000" and
                    exc.diag.message_primary == "membership changes require read committed",
                    "unexpected-transaction-error")
        else:
            raise Withheld("stale-revocation-snapshot")
        require(invoke(second, "late", "studies", session=later)[0] == 200, "grant-rollback")
        with owner.transaction():
            owner.execute("DELETE FROM mog.members WHERE actor='late'")
            owner.execute("INSERT INTO mog.members VALUES ('a','late','analyst')")
        require(invoke(second, "late", "studies", session=later)[0] == 401, "late-revocation")
    current = login(first, "late")
    owner.execute("UPDATE mog.members SET role='reader' WHERE actor='late'")
    owner.execute("UPDATE mog.members SET role='analyst' WHERE actor='late'")
    require(invoke(second, "late", "studies", session=current)[0] == 401, "role-revocation")


def check_grants(owner, app):
    """Inject one unexpected permission at a time in the throwaway database."""
    owner.execute("CREATE ROLE mog_extra NOLOGIN")
    grants = ("UPDATE(role) ON mog.members", "INSERT(actor) ON mog.members",
              "UPDATE(event) ON mog.audit", "DELETE ON mog.studies",
              "TRUNCATE ON mog.outbox", "TRIGGER ON mog.members", "mog_extra")
    for permission in grants:
        owner.execute("GRANT " + permission + " TO mog_api")
        require(invoke(app, "one", "session", {})[0] == 503, "excess-grant")
        owner.execute("REVOKE " + permission + " FROM mog_api")
        require(invoke(app, "one", "session", {})[0] == 201, "grant-recovery")
    return len(grants)


def check_rollback(owner, connect, primary, secondary, session, body):
    """Exercise an immediate write failure and a deferred failure at COMMIT."""
    import psycopg

    def counts():
        return owner.execute("SELECT (SELECT count(*) FROM mog.studies), "
                             "(SELECT count(*) FROM mog.outbox), "
                             "(SELECT count(*) FROM mog.audit)").fetchone()

    key = "new-study-000002"
    before = counts()
    require(before[:2] == (1, 1), "receipt-count")
    unavailable = (503, {"error": "storage-unavailable"})
    owner.execute("ALTER TABLE mog.audit ADD CONSTRAINT fail_new "
                  "CHECK (event <> 'study-saved') NOT VALID")
    require(invoke(primary, "one", "studies", body, session, key=key)[:2] == unavailable,
            "audit-denial")
    require(counts() == before, "audit-rollback")
    owner.execute("ALTER TABLE mog.audit DROP CONSTRAINT fail_new")

    # A new study has no matching gate entry. Existing outbox rows are unaffected.
    owner.execute("CREATE TABLE mog.commit_gate (id text PRIMARY KEY)")
    owner.execute("ALTER TABLE mog.outbox ADD CONSTRAINT deferred_gate FOREIGN KEY (study_id) "
                  "REFERENCES mog.commit_gate(id) DEFERRABLE INITIALLY DEFERRED NOT VALID")
    errors = []

    @contextmanager
    def observed_connection():
        try:
            with connect("mog_api") as conn:
                yield conn
        except psycopg.errors.ForeignKeyViolation as exc:
            errors.append(exc.diag.constraint_name)
            raise

    app = PostgresApplication(ORIGIN, "a", observed_connection)
    require(invoke(app, "one", "studies", body, session, key=key)[:2] == unavailable
            and errors == ["deferred_gate"], "commit-denial")
    require(counts() == before, "commit-rollback")
    owner.execute("ALTER TABLE mog.outbox DROP CONSTRAINT deferred_gate")
    code, saved, _ = invoke(primary, "one", "studies", body, session, key=key)
    require(code == 201 and saved["report"] == study.calculate(body), "retry-after-rollback")
    require(invoke(secondary, "one", "studies", body, session, key=key)[:2] == (200, saved)
            and counts() == (2, 2, before[2] + 2), "replay-after-rollback")


def check_expiry(connect):
    # Keep the deterministic clock and its session cleanup in a separate tenant.
    now = 2_000_000_000
    app = PostgresApplication(ORIGIN, "clock", lambda: connect("mog_api"), lambda: now)
    for age in (store.IDLE, store.LIFETIME):
        session = login(app, "timer")
        start = now
        if age == store.LIFETIME:
            # Keep this session active so only the absolute lifetime can expire.
            while now + store.IDLE - 1 < start + age:
                now += store.IDLE - 1
                require(invoke(app, "timer", "studies", session=session)[0] == 200, "active-session")
        now = start + age
        require(invoke(app, "timer", "studies", session=session)[:2] ==
                (401, {"error": "session-expired"}), "session-expiry")


def exercise(connect, restart):
    import psycopg
    with connect("owner") as c:
        require(c.info.server_version == 170012, "wrong-server")
        require(c.execute("SHOW listen_addresses").fetchone() == ("",), "tcp-listener")
        require(c.execute("SELECT inet_server_addr(), inet_client_addr()").fetchone()
                == (None, None), "unix-socket-required")
        c.execute("CREATE ROLE mog_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
        c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        c.execute(Path(__file__).with_name("schema.sql").read_text(), prepare=False)
        c.execute("INSERT INTO mog.members VALUES ('a','one','analyst'), ('a','view','reader'),"
                  "('a','bot','advisor'), ('b','one','analyst'), ('clock','timer','reader')")

    def app(tenant="a"):
        return PostgresApplication(ORIGIN, tenant, lambda: connect("mog_api"))

    primary, secondary = app(), app()
    session = login(primary, "one")
    body = study.defaults("constrained")

    def submit(i):
        return invoke(primary if i % 2 else secondary, "one", "studies", body, session)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(submit, range(4)))
    require(sorted(row[0] for row in results) == [200, 200, 200, 201], "duplicate-write")
    saved = results[0][1]
    require(all(row[1] == saved for row in results) and saved["report"] == study.calculate(body),
            "receipt")
    route = "studies/" + saved["id"]
    with connect("owner") as c:
        events = c.execute("SELECT event, count(*) FROM mog.audit WHERE study_id=%s GROUP BY event",
                           (saved["id"],)).fetchall()
        require(dict(events) == {"study-saved": 1, "study-replayed": 3}, "retry-audit")
        require(c.execute("SELECT study_id FROM mog.outbox").fetchall() == [(saved["id"],)], "outbox")
    restart()
    require(invoke(app(), "one", route, session=session)[:2] == (200, saved), "reopen")
    require(submit(0)[:2] == (200, saved), "retry-after-restart")
    require(invoke(primary, "one", "studies", dict(body, district_kw=9), session)[0] == 409,
            "idempotency-conflict")
    reader = login(primary, "view")
    require(invoke(primary, "view", "studies", body, reader)[0] == 403, "reader")
    require(invoke(primary, "view", route + "/shortfall_lower_kw.csv", session=reader)[1] ==
            b"event_start,event_value\r\n2030-01-15T17:00:00Z,2000\r\n", "csv")
    other = app("b")
    require(invoke(other, "one", route, session=session)[0] == 401, "wrong-cookie")
    require(invoke(other, "one", route, session=login(other, "one"))[0] == 404, "tenant")
    with connect("mog_api") as c:
        require(c.execute("SELECT count(*) FROM mog.studies").fetchone() == (0,), "missing-scope")
        c.execute("SELECT set_config('mog.tenant','b',false)")
        require(c.execute("SELECT count(*) FROM mog.studies").fetchone() == (0,), "database-scope")
        c.execute("SELECT set_config('mog.tenant','a',false)")
        require(c.execute("SELECT id FROM mog.studies").fetchall() == [(saved["id"],)], "own-scope")
        try:
            c.execute("DELETE FROM mog.audit")
        except psycopg.errors.InsufficientPrivilege:
            pass
        else:
            raise Withheld("audit-privilege")
    with connect("owner") as c:
        check_revocation(c, primary, secondary)
        grant_count = check_grants(c, primary)
        check_rollback(c, connect, primary, secondary, session, body)
        proposal = login(primary, "bot", "one")
        require(invoke(primary, "bot", "studies", body, proposal,
                       initiator="one")[1]["origin"] == "proposal", "delegation")
        try:
            c.execute("TRUNCATE mog.members")
        except psycopg.errors.RaiseException:
            pass
        else:
            raise Withheld("unsafe-grant-reset")
        c.execute("DELETE FROM mog.members WHERE actor='one' AND tenant='a'")
        c.execute("INSERT INTO mog.members VALUES('a','one','analyst')")
        require(invoke(secondary, "one", route, session=session)[0] == 401, "revocation")
        require(invoke(primary, "bot", "studies", body, proposal,
                       initiator="one")[0] == 401, "delegated-revocation")
        c.execute("ALTER TABLE mog.schema_version RENAME TO current_version")
        c.execute("CREATE VIEW mog.schema_version AS SELECT 1 AS version")
        c.execute("GRANT SELECT ON mog.schema_version TO mog_api")
        require(invoke(primary, "one", "session", {})[0] == 503, "old-schema")
        c.execute("ALTER VIEW mog.schema_version RENAME TO old_version")
        c.execute("ALTER TABLE mog.current_version RENAME TO schema_version")
        require(invoke(primary, "one", "session", {})[0] == 201, "schema-recovery")
        check_expiry(connect)
        c.execute("ALTER TABLE mog.outbox DISABLE ROW LEVEL SECURITY")
        require(invoke(primary, "one", "session", {})[0] == 503, "disabled-rls")
    return {"concurrency": 4, "distinct_receipts": 1, "audit_failure_rollback": True,
            "commit_failure_rollback": True, "retry_after_restart": True,
            "idle_and_absolute_expiry": True,
            "tenant_isolation": True, "cross_instance_revocation": True,
            "stale_snapshot_refused": True, "excess_grants_refused": grant_count,
            "old_schema_refused": True, "unix_socket_only": True, "libpq": psycopg.pq.version()}


def preflight(driver_version=DRIVER):
    require(sys.platform == "linux" and os.geteuid() != 0, "non-root-linux-required")
    require(not any(name.startswith("PG") for name in os.environ), "ambient-postgres-settings")
    try:
        require(importlib.metadata.version("psycopg") == driver_version, "driver-version")
        import psycopg
    except ImportError as exc:
        raise Withheld("driver-unavailable") from exc
    except importlib.metadata.PackageNotFoundError as exc:
        raise Withheld("driver-unavailable") from exc
    for tool in ("postgres", "pg_ctl", "initdb"):
        require(shutil.which(tool), "missing-" + tool)
        output = subprocess.check_output([tool, "--version"], text=True, timeout=10)
        require(VERSION in output.split(), "version-" + tool)
    return psycopg


def run():
    return disposable(exercise, DRIVER)


def disposable(checks, driver_version):
    """Run a fixed integration suite against a new server and check teardown."""
    driver = preflight(driver_version)
    # Keep all server state and the lab's empty passfile in the private workspace.
    with tempfile.TemporaryDirectory(prefix="mog-db-", dir="/tmp") as work:
        # Never consult host credentials. An empty regular file also avoids
        # libpq's warning for character devices such as /dev/null.
        passfile = Path(work) / "empty-passfile"
        passfile.touch(mode=0o600, exist_ok=False)
        data = Path(work) / "data"

        def cmd(*args):
            subprocess.run(args, env=dict(os.environ, HOME=work),
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=True, timeout=50)

        cmd("initdb", "-D", data, "-U", "owner", "--encoding=UTF8", "--locale=C",
            "--auth-local=trust", "--auth-host=reject")
        with (data / "postgresql.conf").open("a") as config:
            config.write("\nlisten_addresses=''\nunix_socket_directories='" + work + "'\n"
                         "unix_socket_permissions=0700\nshared_buffers='16MB'\n")
        ctl = ["pg_ctl", "-D", data, "-w", "-t", "30"]

        def start():
            cmd(*ctl, "-l", Path(work) / "database.log", "start")

        def stop():
            cmd(*ctl, "-m", "fast", "stop")
            require(not (data / "postmaster.pid").exists() and
                    not list(Path(work).glob(".s.PGSQL.*")), "incomplete-shutdown")

        def restart():
            stop()
            start()

        def connect(user):
            return driver.connect(host=work, dbname="postgres", user=user,
                                  connect_timeout=3, autocommit=True, passfile=str(passfile))

        try:
            start()
            result = checks(connect, restart)
            require((data / "postmaster.pid").is_file(), "unexpected-shutdown")
        finally:
            if (data / "postmaster.pid").exists():
                stop()
    require(not Path(work).exists(), "incomplete-cleanup")
    return dict(result, clean_shutdown=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-disposable-lab", action="store_true")
    opts = parser.parse_args()
    try:
        if not opts.run_disposable_lab:
            preflight()
            print('{"status":"prerequisites-only","database_tested":false}')
            return 0
        result = run()
    except Exception as exc:
        print(json.dumps({"status": "withheld", "reason": str(exc) if isinstance(exc, Withheld)
                          else type(exc).__name__, "database_tested": False}))
        return 2
    print(json.dumps({"status": "matched", "postgresql": VERSION, "driver": DRIVER,
                      "database_tested": True, "checks": result}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
