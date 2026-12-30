"""Opt-in integration checks for a fresh disposable PostgreSQL 17.12 lab only.

Never accepts an existing database, network endpoint or user connection string.
The offline test suite does not invoke the lab.
"""
import argparse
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

from capacity import study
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


def exercise(connect):
    import psycopg
    with connect("owner") as c:
        require(c.info.server_version == 170012, "wrong-server")
        require(c.execute("SHOW listen_addresses").fetchone() == ("",), "tcp-listener")
        c.execute("CREATE ROLE mog_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS")
        c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        c.execute(Path(__file__).with_name("schema.sql").read_text(), prepare=False)
        c.execute("INSERT INTO mog.members VALUES ('a','one','analyst'), ('a','view','reader'),"
                  "('a','bot','advisor'), ('b','one','analyst')")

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
    require(invoke(app(), "one", route, session=session)[1] == saved, "reopen")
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
        try:
            c.execute("DELETE FROM mog.audit")
        except psycopg.errors.InsufficientPrivilege:
            pass
        else:
            raise Withheld("audit-privilege")
    with connect("owner") as c:
        require(c.execute("SELECT count(*) FROM mog.outbox").fetchone() == (1,), "outbox")
        c.execute("ALTER TABLE mog.audit ADD CONSTRAINT fail_new CHECK (event <> 'study-saved') NOT VALID")
        require(invoke(primary, "one", "studies", body, session, key="new-study-000002")[0] == 503,
                "audit-denial")
        for table in ("studies", "outbox"):
            require(c.execute("SELECT count(*) FROM mog." + table).fetchone() == (1,), "rollback")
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
        c.execute("ALTER TABLE mog.outbox DISABLE ROW LEVEL SECURITY")
        require(invoke(primary, "one", "session", {})[0] == 503, "disabled-rls")
    return {"concurrency": 4, "distinct_receipts": 1, "audit_failure_rollback": True,
            "tenant_isolation": True, "cross_instance_revocation": True}


def preflight():
    require(sys.platform == "linux" and os.geteuid() != 0, "non-root-linux-required")
    require(not any(name.startswith("PG") for name in os.environ), "ambient-postgres-settings")
    try:
        require(importlib.metadata.version("psycopg") == DRIVER, "driver-version")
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
    driver = preflight()
    # Use an empty home. Libpq must not pick up the operator's personal settings.
    with tempfile.TemporaryDirectory(prefix="mog-db-", dir="/tmp") as work:
        os.environ["HOME"] = work
        data = Path(work) / "data"
        def cmd(*args):
            subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=True, timeout=50)
        cmd("initdb", "-D", data, "-U", "owner", "--encoding=UTF8", "--locale=C",
            "--auth-local=trust", "--auth-host=reject")
        with (data / "postgresql.conf").open("a") as config:
            config.write("\nlisten_addresses=''\nunix_socket_directories='" + work + "'\n"
                         "unix_socket_permissions=0700\nshared_buffers='16MB'\n")
        start = ["pg_ctl", "-D", data, "-w", "-t", "30"]
        try:
            cmd(*start, "-l", Path(work) / "database.log", "start")
            def connect(user):
                return driver.connect(host=work, dbname="postgres", user=user,
                                      connect_timeout=3, autocommit=True, passfile="/dev/null")
            result = exercise(connect)
        finally:
            if (data / "postmaster.pid").exists():
                cmd(*start, "-m", "fast", "stop")
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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
