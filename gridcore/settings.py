"""Read an administrator-provisioned, immutable bundle. No environment credentials."""
from pathlib import Path
import os
import re
import ssl
import stat

from lfe.catalog import HEX, decode, encode, require, sha
from review.core import token

REVISION = "mog.private-settings/v1"
DNS = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
SETTINGS = "settings.json"


def unique_flags(argv):
    flags = [v.partition("=")[0] for v in argv if v.startswith("--")]
    require(len(set(flags)) == len(flags), "duplicate-argument")


def dns(host):
    require(type(host) is str and len(host) <= 253 and "." in host
            and all(DNS.fullmatch(label) for label in host.split("."))
            and not re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", host.split(".")[-1]),
            "dns-name-required")
    return host


def validate(doc):
    require(type(doc) is dict and doc.keys() == {"revision", "tenant", "origin", "generation",
            "case_limit", "clients", "backend", "database"} and doc["revision"] == REVISION,
            "wrong-settings")
    mode = doc["backend"]
    require(mode in ("sqlite", "postgres") and type(doc["tenant"]) is str
            and DNS.fullmatch(doc["tenant"]) and doc["tenant"][0].isalpha() and
            type(doc["generation"]) is str and re.fullmatch(r"[a-f0-9]{32}", doc["generation"])
            and type(doc["case_limit"]) is int and 1 <= doc["case_limit"] <= 2048,
            "settings-range")
    require(type(doc["origin"]) is str and doc["origin"].startswith("https://"), "https-required")
    host, sep, port = doc["origin"][8:].partition(":")
    dns(host)
    require(not sep or port == "8443", "origin-port")
    if mode == "postgres":
        db = doc["database"]
        require(type(db) is dict and db.keys() == {"host", "name", "durability"}
                and db["durability"] in ("single", "synchronous")
                and type(db["name"]) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", db["name"]),
                "database-settings")
        if db["host"] != "localhost":  # Co-located TLS database on a physical server.
            dns(db["host"])
    else:
        require(doc["database"] is None, "local-only")
    seen = set()
    people = {}
    require(type(doc["clients"]) is list and 1 <= len(doc["clients"]) <= 128, "client-count")
    fields = {"sha256", "subject", "role"} if mode == "sqlite" else {"sha256", "subject"}
    for client in doc["clients"]:
        require(type(client) is dict and client.keys() == fields
                and type(client["sha256"]) is str and HEX.fullmatch(client["sha256"])
                and client["sha256"] not in seen, "client-binding")
        subject = token(client["subject"])
        seen.add(client["sha256"])
        if mode == "sqlite":
            role = client["role"]
            require(role in ("analyst", "reader") and people.setdefault(subject, role) == role,
                    "inconsistent-role")
    return doc


def component(base, name):
    """Allow Kubernetes projected symlinks only within a trusted read-only mount."""
    base = Path(base).absolute()
    path = (base / name).resolve(strict=True)
    attrs = path.stat()
    require(base.resolve() == base and path.is_relative_to(base)
            and stat.S_ISREG(attrs.st_mode) and attrs.st_uid in (0, os.geteuid())
            and not attrs.st_mode & 0o037 and 0 < attrs.st_size <= 65536, "bundle-permissions")
    return path


def read(base, expected=None):
    doc = validate(decode(component(base, SETTINGS).read_bytes(), 65536))
    require(expected is None or sha(encode(doc)) == expected, "different-settings")
    return doc


def identity(doc):
    values = {k: doc[k] for k in ("tenant", "origin", "generation", "case_limit")}
    if doc["backend"] == "postgres":
        values["standby_required"] = doc["database"]["durability"] == "synchronous"
    return values


def transport(base):
    """End-client mutual TLS is independent of any sidecar's workload certificate."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.verify_mode = ssl.CERT_REQUIRED
    context.num_tickets = 0
    context.load_verify_locations(cafile=component(base, "clients.pem"))
    context.load_cert_chain(component(base, "server.pem"), component(base, "server.key"),
                            password=lambda: b"")
    context.set_alpn_protocols(["http/1.1"])
    return context


def connections(base, doc):
    """No DSN or listener options supplied by users. Each request gets one fresh connection."""
    import psycopg

    require(doc["backend"] == "postgres" and not any(k.startswith("PG") for k in os.environ),
            "explicit-postgres-settings")
    ca = str(component(base, "database.pem"))
    password = component(base, "database.password").read_text().removesuffix("\n")
    require(1 <= len(password) <= 1024 and password.isprintable(), "database-password")
    db = doc["database"]

    def connect():
        return psycopg.connect(host=db["host"], dbname=db["name"], user="mog_api", port=5432,
                               password=password, sslmode="verify-full", sslrootcert=ca,
                               ssl_min_protocol_version="TLSv1.3", channel_binding="require",
                               gssencmode="disable", target_session_attrs="read-write",
                               connect_timeout=3, tcp_user_timeout=8000, autocommit=True,
                               options="-c statement_timeout=5000 -c lock_timeout=2000 -c transaction_timeout=20000",
                               application_name="mog_private")

    return connect
