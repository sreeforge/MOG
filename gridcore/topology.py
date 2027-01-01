"""Deterministic deployment inputs shared by the Kubernetes and Compose renderers."""
from dataclasses import dataclass
import re

from contingency.deploy import pinned_digest
from lfe.catalog import HEX, PYTHON, encode, require, sha
from . import settings

BUNDLE = "/run/identity"
STATE = "/var/lib/mog"
DATA = STATE + "/workspace"
RUNTIME = "/run/mog"
CONTROL = RUNTIME + "/health"
ESCROW = "/var/lib/copies"
APP = "mog-api"
EDGE = "mog-edge"
GATEWAY = "mog-ingress"
DATABASE = "grid"
LABEL = "app.kubernetes.io/name"
PROBE = ["--runtime", CONTROL]


def label(value):
    require(type(value) is str and settings.DNS.fullmatch(value), "invalid-label")
    return value


@dataclass(frozen=True)
class Plan:
    backend: str
    name: str
    origin: str
    settings_pin: str
    image: str
    arch: str
    credentials: str
    database_host: str = ""
    database_name: str = ""
    durability: str = ""
    volume_slot: str = ""

    @classmethod
    def infrastructure(cls, doc, arch, volume_slot=None):
        settings.validate(doc)
        require(arch in PYTHON and len(doc["tenant"]) <= 40, "target")
        name = label("mog-" + doc["tenant"])
        db = doc["database"] or {}
        if volume_slot is not None:
            require(not db and len(label(volume_slot)) <= 16, "local-volume-slot")
        return cls(doc["backend"], name, doc["origin"], sha(encode(doc)), "", arch, "",
                   db.get("host", ""), db.get("name", ""), db.get("durability", ""),
                   volume_slot or "")

    @classmethod
    def create(cls, doc, image, arch, slot, volume_slot=None):
        from dataclasses import replace

        pinned_digest(image)
        return replace(cls.infrastructure(doc, arch, volume_slot), image=image,
                       credentials=label("mog-private-" + label(slot)))

    @property
    def shared(self):
        return self.backend == "postgres"

    @property
    def workspace(self):
        require(not self.shared, "no-local-volume")
        return "workspace-" + label(self.volume_slot) if self.volume_slot else "workspace"

    @property
    def db_namespace(self):
        return self.name + "-storage"

    @property
    def fqdn(self):
        return f"{APP}.{self.name}.svc.cluster.local"

    def require_cluster_database(self):
        require(self.shared and self.durability == "synchronous" and self.database_host ==
                f"{DATABASE}-rw.{self.db_namespace}.svc.cluster.local", "database-service")

    def args(self, action="serve", copy_id=None, receipt=None):
        pinned_digest(self.image)
        label(self.credentials)
        base = [action, "--bundle", BUNDLE, "--expect", self.settings_pin]
        if not self.shared:
            base += ["--data", DATA]
        if action == "serve":
            require(copy_id is None and receipt is None, "unexpected-copy")
            return base + [*PROBE, "--inside-container"]
        require(not self.shared and action in ("init", "backup", "restore"), "local-only")
        if action == "init":
            require(copy_id is None and receipt is None, "unexpected-copy")
        elif action == "backup":
            require(receipt is None, "unexpected-receipt")
            base += ["--new", ESCROW + "/" + label(copy_id) + ".db"]
        else:
            require(type(receipt) is str and HEX.fullmatch(receipt), "receipt-required")
            base += ["--copy", ESCROW + "/" + label(copy_id) + ".db", "--receipt", receipt]
        return base


def storage_class(name):
    require(type(name) is str and 1 <= len(name) <= 253 and
            all(settings.DNS.fullmatch(k) for k in name.split(".")), "storage-class-required")
    return name


def operand(image):
    """A compatible operator image has an explicit v17 tag as well as an immutable digest."""
    require(type(image) is str, "postgres-operand")
    m = re.fullmatch(r"(.+):17\.([0-9]+)(?:-[a-z0-9.-]+)?(@sha256:[0-9a-f]{64})", image)
    require(m and len(m[2]) <= 3 and int(m[2]) >= 12, "postgres-operand")
    pinned_digest(m[1] + m[3])
    return image
