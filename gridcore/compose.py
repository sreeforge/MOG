"""Compose plans for a preprovisioned host. No image pull, installer or empty database fallback."""
from contingency.deploy import pinned_digest
from lfe.catalog import DATABASE, require
from .image import ENTRY
from .sizing import LIMIT
from .topology import BUNDLE, ESCROW, PROBE, RUNTIME, STATE

PGDATA = "/var/lib/postgresql/data"


def bind(source, target):
    return dict(type="bind", source=source, target=target, read_only=True,
                bind=dict(create_host_path=False))


def volume(name, target, readonly=False):
    return dict(type="volume", source=name, target=target, read_only=readonly,
                volume=dict(nocopy=True))


def common(image, arch, user=65532):
    return dict(image=image, pull_policy="never", platform="linux/" + arch, user=f"{user}:{user}",
                read_only=True, cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
                restart="unless-stopped", stop_grace_period="45s",
                cpus=LIMIT.cpu_m / 1000, mem_limit=f"{LIMIT.memory_mib}m",
                pids_limit=96, logging=dict(driver="local", options={"max-size": "5m", "max-file": "3"}))


def database(plan, image):
    """The offline Bookworm pin is specific to this module, distinct from a CNPG operand."""
    require(plan.durability == "single" and pinned_digest(image) == DATABASE[plan.arch]
            and plan.database_host != "localhost",
            "postgres-image-or-dns")
    return dict(common(image, plan.arch, 999),
                entrypoint=["/usr/lib/postgresql/17/bin/postgres"],
                command=["-D", PGDATA, "-c", "listen_addresses=*", "-c", "ssl=on",
                         "-c", "ssl_min_protocol_version=TLSv1.3", "-c", "ssl_cert_file=/identity/server.pem",
                         "-c", "ssl_key_file=/identity/server.key", "-c", "hba_file=/identity/pg_hba.conf",
                         "-c", "password_encryption=scram-sha-256", "-c", "max_connections=32",
                         "-c", "unix_socket_directories=/var/run/postgresql"],
                volumes=[volume("database", PGDATA), bind("./database", "/identity")],
                tmpfs=["/var/run/postgresql:rw,noexec,nosuid,nodev,uid=999,gid=999,mode=0700,size=8m"],
                networks={"storage": {"aliases": [plan.database_host]}},
                healthcheck=dict(test=["CMD", "pg_isready", "-h", "/var/run/postgresql",
                                       "-U", "mog_api", "-d", plan.database_name],
                                 interval="10s", timeout="5s", retries=4, start_period="30s"))


def render(plan, db_image=None, *, action="serve", copy_id=None, receipt=None):
    args = plan.args(action, copy_id, receipt)
    app = dict(common(plan.image, plan.arch), entrypoint=ENTRY.copy(), command=args)
    shared = plan.shared
    mounts = []
    services = {}
    volumes = {}
    result = dict(name=plan.name, services=services, volumes=volumes)
    if action == "serve":
        mounts.append(bind("./" + plan.credentials, BUNDLE))
        app.update(ports=["127.0.0.1:8443:8443"],
                   tmpfs=[RUNTIME + ":rw,noexec,nosuid,nodev,uid=65532,gid=65532,mode=0700,size=8m"],
                   healthcheck=dict(test=["CMD", *ENTRY, "probe", "ready", *PROBE],
                                    interval="10s", timeout="5s", retries=3, start_period="30s"),
                   networks=["front"])
        result["networks"] = {"front": {}}
        services["api"] = app
    else:
        # No TLS key, database password or listening port on finite maintenance tasks.
        mounts.append(bind("./" + plan.credentials + "/settings.json", BUNDLE + "/settings.json"))
        app.update(network_mode="none", restart="no")
        services["maintenance"] = app
    if shared:
        services["database"] = database(plan, db_image)
        app["networks"].append("storage")
        app["depends_on"] = {"database": {"condition": "service_healthy"}}
        result["networks"]["storage"] = dict(internal=True)
        volumes["database"] = dict(external=True, name=plan.name + "-database")
    else:
        require(db_image is None, "unexpected-database")
        mounts.append(volume("workspace", STATE))
        volumes["workspace"] = dict(external=True, name=plan.name + "-" + plan.workspace)
        if action in ("backup", "restore"):
            mounts.append(volume("copies", ESCROW, action == "restore"))
            volumes["copies"] = dict(external=True, name=plan.name + "-copies")
    app["volumes"] = mounts
    return result
