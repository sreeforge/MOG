"""Opt-in fenced recovery drill. Never connects to an existing operator or database."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from energy import examples
from lfe.catalog import decode, encode, require, sha
from postgres import qualification as lab
from . import qualification, server, settings, transport_lab as tls


def check_samples(before, lost, restored, settings_pin):
    """A healthy endpoint after the retry must retain the interruption in its counters."""
    same = ("instance", "settings_sha256", "code_sha256")
    storage = dict(backend="postgres", standby_required=True)
    require(before["settings_sha256"] == settings_pin
            and before["code_sha256"] == server.inventory.fingerprint()
            and all(before[k] == lost[k] == restored[k] for k in same), "changed-service")
    start, outage, end = (sample["status"] for sample in (before, lost, restored))
    require(start["ready"] and not outage["ready"] and end["ready"]
            and start["storage"] == end["storage"] == storage
            and start["storage_failures"] < outage["storage_failures"] <= end["storage_failures"],
            "storage-history")
    # One 503 without a writer, one 503 without a standby, one successful retry.
    require(end["requests"] - start["requests"] == 3
            and end["server_errors"] - start["server_errors"] == 2
            and sum(restored["success_bins"]) - sum(before["success_bins"]) == 1,
            "request-history")


def exercise():
    require(sys.platform == "linux" and os.geteuid() == 65532
            and os.listdir("/sys/class/net") == ["lo"], "isolated-guest-required")
    driver = lab.preflight()
    for name in ("pg_basebackup", "pg_verifybackup"):
        require(shutil.which(name) and lab.VERSION in subprocess.check_output(
            [name, "--version"], text=True, timeout=5).split(), "backup-tools")
    with TemporaryDirectory(prefix="mog-db-", dir="/tmp") as work:
        root = Path(work)
        primary, replica = root / "first", root / "second"
        run = root / "run"
        pgpass = root / "empty-passfile"
        pgpass.touch(mode=0o600)
        tls.certificates(root)
        shutil.copyfile(root / "clients.pem", root / "database.pem")
        password = secrets.token_hex(32)
        (root / "database.password").write_text(password)
        doc = decode((root / "settings.json").read_bytes())
        for row in doc["clients"]:
            del row["role"]
        doc.update(backend="postgres", database=dict(host="localhost", name="postgres", durability="synchronous"),
                   case_limit=qualification.LIMIT, tenant="a")
        (root / "settings.json").write_bytes(encode(doc))

        def command(*args):
            subprocess.run(args, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=40, check=True,
                           env=dict(os.environ, HOME=work))

        def evidence(receipt=None):
            base = ["--bundle", work, "--expect", sha(encode(doc))]
            args = ["baseline"] if receipt is None else ["reconcile", "--receipt", receipt]
            raw = subprocess.check_output([*tls.ENTRY, *args, *base], stdin=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, timeout=20)
            return decode(raw)

        def local(user, port=5432):
            return driver.connect(host=work, port=port, dbname="postgres", user=user,
                                  connect_timeout=3, autocommit=True, passfile=str(pgpass))

        def ctl(data, *args):
            command("pg_ctl", "-D", data, "-w", "-t", "25", *args)

        @contextmanager
        def running(data, port, *, network=False, quorum=False):
            require(not (data / "postmaster.pid").exists(), "data-already-open")
            options = f"-p {port}"
            if network:
                options += " -c listen_addresses=127.0.0.1"
            if quorum:
                options += " -c synchronous_standby_names='ANY 1 (*)'"
            try:
                ctl(data, "-l", root / "postgres.log", "-o", options, "start")
                yield
            finally:
                if (data / "postmaster.pid").exists():
                    ctl(data, "-m", "fast", "stop")
                require(not (data / "postmaster.pid").exists()
                        and not (root / f".s.PGSQL.{port}").exists(), "shutdown-not-confirmed")

        def seed(port, dest):
            command("pg_basebackup", "-h", root, "-p", str(port), "-U", "owner", "-D", dest,
                    "--checkpoint=fast", "--wal-method=stream", "--no-password")
            command("pg_verifybackup", dest)
            with (dest / "postgresql.auto.conf").open("a") as f:
                f.write(f"\nprimary_conninfo='host={root} port=5432 user=owner application_name=standby'\n")
            (dest / "standby.signal").touch()

        def quorum():
            with local("owner") as db:
                for _ in range(150):
                    if db.execute("SELECT state,sync_state FROM pg_stat_replication WHERE "
                                  "application_name='standby'").fetchall() == [("streaming", "quorum")]:
                        return
                    time.sleep(0.1)
            raise ValueError("replication")

        def flushed():
            with local("owner") as db:
                # Compare against a fixed point, independent of subsequent background writes.
                goal = db.execute("SELECT pg_current_wal_flush_lsn()").fetchone()[0]
                for _ in range(100):
                    row = db.execute("SELECT flush_lsn >= %s::pg_lsn FROM pg_stat_replication "
                                     "WHERE application_name='standby' AND sync_state='quorum'", (goal,))
                    if row.fetchone() == (True,):
                        return
                    time.sleep(0.05)
            raise ValueError("remote-flush")

        command("initdb", "-D", primary, "-U", "owner", "--encoding=UTF8", "--locale=C",
                "--auth-local=trust", "--auth-host=reject", "--data-checksums")
        with (primary / "postgresql.conf").open("a") as f:
            f.write(f"""
listen_addresses=''
unix_socket_directories='{root}'
unix_socket_permissions=0700
shared_buffers='16MB'
max_connections=20
ssl=on
ssl_min_protocol_version='TLSv1.3'
ssl_cert_file='{root}/server.pem'
ssl_key_file='{root}/server.key'
password_encryption='scram-sha-256'
""")
        (primary / "pg_hba.conf").write_text(
            "local all all trust\nlocal replication owner trust\n"
            "hostssl postgres mog_api 127.0.0.1/32 scram-sha-256\n")
        with running(primary, 5432):
            qualification.prepare(local)
            with local("owner") as db:
                db.execute(driver.sql.SQL("ALTER ROLE mog_api PASSWORD {}").format(
                    driver.sql.Literal(password)))
                db.execute("UPDATE mog_planning.workspaces SET origin=%s WHERE tenant='a'", (tls.ORIGIN,))
                db.execute("INSERT INTO mog.members VALUES ('a','author','analyst'),('a','viewer','reader')")
            seed(5432, replica)
        replacement = root / "replacement"
        child = None
        try:
            with running(replica, 5433):
                with running(primary, 5432, network=True, quorum=True):
                    quorum()
                    with local("owner", 5433) as db:
                        require(db.execute("SELECT pg_is_in_recovery()").fetchone() == (True,), "replica")
                    standby = qualification.PostgresWorkspace(
                        tls.ORIGIN, "a", qualification.GENERATION,
                        lambda: local("mog_api", 5433), case_limit=qualification.LIMIT)
                    from capacity.api import Unavailable
                    try:
                        standby.ready()
                    except Unavailable:
                        pass
                    else:
                        raise ValueError("read-only")
                    factory = settings.connections(root, settings.read(root))
                    with factory() as db:
                        require(db.execute("SELECT ssl,version FROM pg_stat_ssl "
                                           "WHERE pid=pg_backend_pid()").fetchone()
                                == (True, "TLSv1.3"), "verified-database-tls")
                    child = subprocess.Popen([*tls.ENTRY, "serve", "--bundle", work, "--expect",
                                              sha(encode(doc)), "--runtime", str(run)],
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             stdin=subprocess.DEVNULL)
                    tls.wait_ready(run, child)
                    user = tls.session(root, "author")
                    route = "/v1/energy/cases"
                    request = examples.example("compute")
                    code, original, _ = tls.hit(root, "author", route, request, user)
                    require(code == 201, "commit")
                    baseline = evidence()
                    require(baseline["sessions"] > 0 and not baseline["matched"], "baseline")
                    flushed()
                    before = server.probe(run, "sample")
                # The old process and socket are gone. No attempt to promote an unfenced writer.
                begin = time.monotonic()
                require(tls.hit(root, "author", route, request, user)[0] == 503
                        and not server.probe(run, "live")["ready"], "loss-of-writer")
                lost = server.probe(run, "sample")
                ctl(replica, "promote")
                with local("owner", 5433) as db:
                    require(db.execute("SELECT pg_is_in_recovery()").fetchone() == (False,), "promotion")
                # Keep the promoted server on its private socket while seeding a fresh copy.
                seed(5433, replacement)
            # Require synchronous replication on the restored endpoint. Before the
            # replacement joins, the service must withhold admission even on a writer.
            with running(replica, 5432, network=True, quorum=True):
                with factory() as db:
                    require(not db.execute("SELECT pg_is_in_recovery()").fetchone()[0], "writer")
                require(tls.hit(root, "author", route, request, user)[0] == 503, "missing-quorum")
                app = qualification.PostgresWorkspace(connect=factory, **settings.identity(doc))
                try:
                    app.ready()
                except Unavailable:
                    pass
                else:
                    raise ValueError("missing-standby")
                with running(replacement, 5434):
                    quorum()
                    tls.wait_ready(run, child)
                    elapsed = round(time.monotonic() - begin, 3)
                    require(evidence() == baseline, "lost-rows")
                    code, replay, _ = tls.hit(root, "author", route, request, user)
                    require(code == 200 and original["id"] == replay["id"] and
                            original["acknowledged_head"] == replay["acknowledged_head"], "lost-ack")
                    flushed()
                    with local("owner") as db:
                        require(qualification.count(db)[:2] == (1, 1), "duplicate")
                    check_samples(before, lost, server.probe(run, "sample"), sha(encode(doc)))
                    # A distinct restore workflow must invalidate sessions before comparing receipts.
                    server.probe(run, "drain")
                    after = evidence()
                    with local("owner") as db:
                        db.execute("DELETE FROM mog.sessions")
                    require(evidence(after["receipt"])["matched"], "cli-reconciliation")
                    flushed()
                    with local("owner", 5434) as db:
                        require(db.execute("SELECT pg_is_in_recovery()").fetchone() == (True,) and
                                qualification.count(db)[:2] == (1, 1), "replacement")
        finally:
            if child is not None:
                if child.poll() is None:
                    child.terminate()
                output, errors = child.communicate(timeout=20)
                require(child.returncode == 0 and not errors and password.encode() not in output
                        and b'"stopped"' in output, "service-shutdown")
    require(not root.exists(), "guest-cleanup")
    return dict(status="matched", server=lab.VERSION, standby="streaming-quorum", copies_at_end=2,
                rebuilt_standby=True, absent_sender_refused=True,
                checked_base_backup=True, application_tls=True, database_tls=True, fenced=True,
                observed_interruption_s=elapsed, same_session=True, committed_cases=1, revisions=1,
                rows_preserved=True, restore_cli=True, private_samples=True, automatic_failover=False,
                cluster_tested=False, operational_authority=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-disposable-lab", action="store_true")
    if not parser.parse_args().run_disposable_lab:
        print('{"status":"disabled"}')
        return 0
    os.umask(0o077)
    try:
        result = exercise()
    except Exception:
        print('{"status":"withheld"}')
        return 2
    print(encode(result).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
