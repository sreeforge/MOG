"""Loopback transport checks in an explicitly authorized, disconnected disposable guest."""
import argparse
from contextlib import ExitStack
from http.client import HTTPSConnection
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import time

from energy import examples
from lfe.catalog import decode, encode, require, sha
from . import server, settings

ORIGIN = "https://grid.example.invalid:8443"
ENTRY = [sys.executable, "-I", "-B", "-S", "/opt/mog/gridcore/entry.py"]


def certificates(root):
    """Create lifetime-limited test material in the guest's private temporary directory."""
    def openssl(*args):
        subprocess.run(["/usr/bin/openssl", *args], check=True, cwd=root, timeout=10,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-nodes", "-subj", "/CN=Isolated lab", "-days", "1", "-keyout", "issuer.key",
            "-addext", "basicConstraints=critical,CA:TRUE", "-out", "clients.pem")
    clients = []
    for number, label in enumerate(("server", "author", "viewer", "unbound"), 1):
        openssl("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                "-keyout", label + ".key", "-subj", "/CN=" + label, "-out", "leaf.csr")
        purpose = "serverAuth\nsubjectAltName=IP:127.0.0.1,DNS:grid.example.invalid,DNS:localhost"
        (root / "extensions").write_text("basicConstraints=critical,CA:FALSE\n"
                                         "extendedKeyUsage=" +
                                         (purpose if label == "server" else "clientAuth") + "\n")
        openssl("x509", "-req", "-in", "leaf.csr", "-CA", "clients.pem", "-CAkey", "issuer.key",
                "-set_serial", str(number), "-days", "1", "-extfile", "extensions",
                "-out", label + ".pem")
        if label in ("author", "viewer"):
            cert = ssl.PEM_cert_to_DER_cert((root / (label + ".pem")).read_text())
            clients.append(dict(sha256=sha(cert), subject=label,
                                role="analyst" if label == "author" else "reader"))
    doc = dict(revision=settings.REVISION, backend="sqlite", tenant="lab", database=None,
               generation="a" * 32, origin=ORIGIN, case_limit=10, clients=clients)
    (root / "settings.json").write_bytes(encode(doc))
    return sha(encode(doc))


def hit(root, client, path, data=None, session=None, extra=None):
    context = ssl.create_default_context(cafile=str(root / "clients.pem"))
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    if client:
        context.load_cert_chain(root / (client + ".pem"), root / (client + ".key"))
    conn = HTTPSConnection("127.0.0.1", server.PORT, timeout=5, context=context)
    headers = {"Host": ORIGIN[8:], "Origin": ORIGIN, "Content-Type": "application/json",
               "Idempotency-Key": "lab-transfer-retry-1"}
    if session:
        headers.update({"Cookie": session[0], "X-CSRF-Token": session[1]})
    headers.update(extra or {})
    try:
        payload = encode(data) if data is not None else None
        conn.request("POST" if payload else "GET", path, body=payload, headers=headers)
        response = conn.getresponse()
        body = response.read()
        require(response.getheader("Cache-Control") == "no-store", "no-store")
        return response.status, (decode(body) if response.getheader("Content-Type").startswith(
            "application/json") else body), response.getheader("Set-Cookie")
    finally:
        conn.close()


def session(root, client):
    status, data, cookie = hit(root, client, "/v1/session", {})
    require(status == 201 and not data["local"] and cookie.startswith("__Host-mog=")
            and "; Secure" in cookie, "secure-session")
    return cookie.split(";")[0], data["csrf"]


def capacity(root, run):
    """Hold the admitted request slots briefly. A fifth client must get bounded backpressure."""
    context = ssl.create_default_context(cafile=str(root / "clients.pem"))
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(root / "author.pem", root / "author.key")

    def active(expected):
        for _ in range(100):
            if server.probe(run, "metrics")["active"] == expected:
                return
            time.sleep(0.02)
        raise ValueError("admission-count")

    with ExitStack() as stack:
        for _ in range(server.http.MAX_ACTIVE):
            conn = HTTPSConnection("127.0.0.1", server.PORT, timeout=3, context=context)
            stack.callback(conn.close)
            conn.connect()
        active(server.http.MAX_ACTIVE)
        require(hit(root, "author", "/energy")[0] == 503, "admission-limit")
        require(server.probe(run, "ready")["ready"], "capacity-is-not-storage")
    active(0)
    require(hit(root, "author", "/energy")[0] == 200, "admission-resumed")


def hardware(root, author, reader):
    """Exercise the packaged application at the private TLS boundary, with invented data."""
    base = "/v1/energy/hardware/"
    require(hit(root, "author", "/hardware")[0] == 200, "hardware-page")
    require(hit(root, "viewer", base + "example", session=reader)[0] == 403, "hardware-role")
    status, entry, _ = hit(root, "author", base + "example", session=author)
    require(status == 200 and entry["report"]["operational_authority"] is False, "hardware-site")
    record = entry["record"]
    decision = dict(record=record, action=dict(kind="control", asset="TX-01"))
    status, result, _ = hit(root, "author", base + "actions", decision, author,
                            {"X-MOG-Head": record["head"]})
    require(status == 200 and result["report"]["audit"][-1]["outcome"] == "no-device-channel"
            and not result["report"]["jobs"], "hardware-decision")
    replay = hit(root, "author", base + "replay", result["record"], author)
    require(replay[0] == 200 and replay[1] == result, "hardware-replay")
    return record


def twin(root, author, reader):
    """Check actual mTLS identity, redaction, application pin and large renderer delivery."""
    from hardware.twin import renderer
    from gridcore import inventory

    base = "/v1/energy/twin/"
    require(hit(root, "author", "/twin")[0] == 200, "facility-page")
    for path in renderer.PUBLIC:
        code, raw, _ = hit(root, "author", path)
        require(code == 200 and raw == renderer.module(path), "renderer-integrity")
    baseline = inventory.fingerprint()
    require(hit(root, "viewer", base + "platform", {"baseline": baseline}, reader)[0] == 403,
            "platform-role")
    headers = {"mog.startup": "b"*64, "mog.service": "untrusted"}
    status, receipt, _ = hit(root, "author", base + "platform", {"baseline": baseline}, author, headers)
    require(status == 200 and not receipt["holds"] and receipt["startup_match"] is True
            and receipt["baseline_match"] is True and receipt["process"]["ready"] is True
            and receipt["process"].keys() == {"ready", "draining", "check_age_s"}, "program-receipt")
    status, state, _ = hit(root, "author", base + "examples/ridge", session=author)
    require(status == 200 and not state["report"]["verified_integration"], "facility-example")
    record = state["record"]
    p = state["report"]["proposals"][0]
    action = dict(kind="simulate", profile=p["profile"], proposal=p["sha256"], confirmed=True, fault="none")
    status, value, _ = hit(root, "author", base + "actions", dict(record=record, action=action), author,
                           {"X-MOG-Head": record["head"]})
    require(status == 200 and value["report"]["jobs"][0]["photo"]["synthetic"] and
            value["report"]["operational_authority"] is False, "facility-image")
    outcome = subprocess.run([*ENTRY, "self-check", "--expect", baseline], capture_output=True, timeout=20)
    require(outcome.returncode == 0 and
            decode(outcome.stdout)["exercise_sha256"] == receipt["exercise_sha256"], "offline-pin")


def test(root, run):
    cases = "/v1/energy/cases"
    require(hit(root, "author", "/energy")[0] == 200, "static")
    try:
        hit(root, None, "/energy")
    except OSError:
        pass
    else:
        raise ValueError("certificate-required")
    require(hit(root, "unbound", "/energy")[0] == 403, "unbound-certificate")
    capacity(root, run)
    author = session(root, "author")
    reader = session(root, "viewer")
    record = hardware(root, author, reader)
    twin(root, author, reader)
    request = examples.example("home")
    forged = {"Remote-User": "author", "X-Forwarded-User": "author", "X-Role": "analyst"}
    require(hit(root, "viewer", cases, request, reader, forged)[0] == 403, "forged-identity")
    require(hit(root, "viewer", cases, session=author)[0] == 401, "mismatched-session")
    require(hit(root, "author", cases, request, author, {"Origin": "https://other.invalid"})[0]
            == 403, "wrong-origin")
    require(hit(root, "author", "/v1/session", {"bad": "x" * 2050})[0] == 413, "body-limit")
    require(hit(root, "author", cases, request, author, {"X-CSRF-Token": "stale"})[0] == 403,
            "csrf-required")
    code, saved, _ = hit(root, "author", cases, request, author)
    require(code == 201, "capture")
    again = hit(root, "author", cases, request, author)
    require(again[0] == 200 and saved["id"] == again[1]["id"], "retry")
    route = cases + "/" + saved["id"]
    require(hit(root, "viewer", route + "/brief", session=reader)[0] == 200, "brief")
    require(hit(root, "viewer", route + "/export", session=reader)[0] == 403, "reader-export")
    endpoint = "/v1/energy/changes"
    page = hit(root, "author", endpoint, session=author)[1]
    require(page["cursor"] == saved["acknowledged_head"], "feed")
    tail = hit(root, "author", endpoint, session=author, extra={"X-MOG-Head": page["cursor"]})[1]
    require(tail["events"] == [], "resume")
    inbox = root / "inbox.db"
    for args, expected in [(["--new"], 1), ([], 0)]:
        result = subprocess.run([*ENTRY, "consume", "--inbox", str(inbox), "--stream",
                                 page["stream"], *args], input=encode(page), timeout=10,
                                capture_output=True, check=True)
        require(decode(result.stdout)["added"] == expected, "consumer")
    metrics = server.probe(run, "metrics")
    require(metrics["requests"] >= 13 and metrics["client_errors"] >= 5, "metrics")
    # A simulated detached workspace must stay unavailable until the same file returns.
    database = root / "data/workspace.db"
    parked = root / "parked"
    database.rename(parked)
    try:
        require(hit(root, "author", cases, session=author)[0] == 503, "missing-volume")
        require(hit(root, "author", "/v1/energy/hardware/replay", record, author)[0] == 503,
                "hardware-without-audit")
        require(not database.exists() and not server.probe(run, "live")["ready"], "degraded")
    finally:
        parked.rename(database)
    for _ in range(100):
        if server.probe(run, "metrics")["ready"]:
            break
        time.sleep(0.1)
    else:
        raise ValueError("reattached-volume")
    require(hit(root, "author", route, session=author)[1]["id"] == saved["id"], "resumed")
    restored = hit(root, "author", "/v1/energy/hardware/replay", record, author)
    require(restored[0] == 200 and restored[1]["record"] == record, "hardware-recovered")
    server.probe(run, "drain")
    require(not server.probe(run, "live")["ready"], "draining")
    require(hit(root, "author", cases, request, author)[0] == 503, "drain-refusal")
    return saved, author, page


def wait_ready(run, process, *, attempts=150):
    for _ in range(attempts):
        require(process.poll() is None, "service-exit")
        try:
            if server.probe(run, "ready")["ready"]:
                return
        except (ValueError, OSError):
            pass
        time.sleep(0.1)
    raise ValueError("readiness-timeout")


def exercise():
    require(sys.platform == "linux" and os.geteuid() == 65532
            and os.listdir("/sys/class/net") == ["lo"], "isolated-guest-required")
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        pin = certificates(root)
        run = root / "runtime"
        cfg = ["--bundle", str(root), "--expect", pin, "--data", str(root / "data")]

        def invoke(*args):
            return subprocess.run([*ENTRY, *args], capture_output=True, check=True, timeout=10)

        invoke("init", *cfg)
        cases = "/v1/energy/cases"
        instances = set()
        for attempt in range(3):
            if attempt == 2:
                backup = str(root / "backup.db")
                copy = decode(invoke("backup", *cfg, "--new", backup).stdout)
                require(copy["copy"]["sessions"] == 0, "sessions-in-backup")
                cfg[-1] = str(root / "recovered")
                invoke("restore", *cfg, "--copy", backup, "--receipt", copy["receipt"])
                # Rotate the leaf assigned to the same user. Keep the CA unchanged.
                doc = settings.read(root, pin)
                new_leaf = ssl.PEM_cert_to_DER_cert((root / "unbound.pem").read_text())
                doc["clients"][0]["sha256"] = sha(new_leaf)
                (root / "settings.json").write_bytes(encode(doc))
                cfg[3] = sha(encode(doc))
            process = subprocess.Popen([*ENTRY, "serve", *cfg, "--runtime", str(run)],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       stdin=subprocess.DEVNULL)
            try:
                wait_ready(run, process)
                invoke("probe", "ready", "--runtime", str(run))
                first = decode(invoke("probe", "sample", "--runtime", str(run)).stdout, 2048)
                require(first["revision"] == server.metrics.SAMPLE
                        and first["settings_sha256"] == cfg[3]
                        and first["code_sha256"] == server.inventory.fingerprint()
                        and first["instance"] not in instances and first["status"]["ready"]
                        and first["status"]["requests"] == sum(first["success_bins"]) == 0,
                        "process-sample")
                instances.add(first["instance"])
                if attempt == 0:
                    saved, previous, page = test(root, run)
                    raw = invoke("probe", "sample", "--runtime", str(run)).stdout
                    final = decode(raw, 2048)
                    totals = final["status"]
                    require(first["instance"] == final["instance"] and totals["draining"]
                            and final["uptime_ms"] > first["uptime_ms"]
                            and totals["overloaded"] == 1 and totals["storage_failures"] >= 1
                            and totals["requests"] == sum(final["success_bins"])
                            + totals["client_errors"] + totals["server_errors"]
                            and all(word not in raw for word in
                                    (b"author", b"viewer", b"cookie", b"/v1/", b"example.invalid")),
                            "private-sample")
                    telemetry = invoke("probe", "prometheus", "--runtime", str(run)).stdout
                    require(b"mog_service_ready 0\n" in telemetry
                            and b"mog_service_draining 1\n" in telemetry
                            and b"mog_service_capacity_refusals_total 1\n" in telemetry
                            and b"mog_service_workspace_bytes " in telemetry
                            and all(k not in telemetry for k in (b"author", b"viewer", b"/v1/")),
                            "private-telemetry")
                elif attempt == 1:
                    result = hit(root, "author", cases, session=previous)
                    require(result[1]["cases"][0]["id"] == saved["id"], "restart")
                else:
                    require(hit(root, "author", "/energy")[0] == 403, "retired-leaf")
                    require(hit(root, "unbound", cases, session=previous)[0] == 401, "old-cookie")
                    user = session(root, "unbound")
                    replay = hit(root, "unbound", cases, examples.example("home"), user)
                    # Current holds and the briefing clock can legitimately change.
                    require(replay[0] == 200 and all(replay[1][field] == saved[field]
                            for field in ("id", "acknowledged_head", "package")), "retry-after-restore")
                    require(hit(root, "unbound", "/v1/energy/changes", session=user)[1] == page,
                            "restored-cursor")
            finally:
                if process.poll() is None:
                    process.terminate()
                output, errors = process.communicate(timeout=20)
                require(process.returncode == 0 and not errors and b'"stopped"' in output
                        and all(term not in output for term in
                                (b"cookie", b"viewer", b"author", b"session", b"csrf", b"/v1/")),
                        "shutdown-or-log")
    require(not root.exists(), "temporary-material")
    return dict(status="matched", mutual_tls=True, browser_tested=False, offline_loopback=True,
                postgres=False, private_samples=True, cookie_binding=True, drain=True, restart=True, secrets_removed=True,
                readiness_recovered=True, bounded_admission=True, leaf_rotation=True,
                restored_retry=True, old_cookie_refused=True, cursor_recovered=True)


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
