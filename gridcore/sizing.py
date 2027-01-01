"""Resource declarations shared by the renderers and the offline change comparison."""
from dataclasses import asdict, dataclass

from lfe.catalog import require


@dataclass(frozen=True)
class Size:
    cpu_m: int
    memory_mib: int

    @property
    def cpu(self):
        return str(self.cpu_m // 1000) if self.cpu_m % 1000 == 0 else f"{self.cpu_m}m"

    @property
    def memory(self):
        return f"{self.memory_mib}Mi"

    def __add__(self, other):
        return Size(self.cpu_m + other.cpu_m, self.memory_mib + other.memory_mib)

    def __mul__(self, count):
        return Size(self.cpu_m * count, self.memory_mib * count)


EPHEMERAL_LIMIT_MIB = 128
ZERO = Size(0, 0)
REQUEST = Size(250, 256)
LIMIT = Size(1000, 512)
PROXY_REQUEST = Size(100, 128)
PROXY_LIMIT = Size(500, 256)


def rollout(shared):
    if shared:
        return dict(replicas=2, strategy=dict(type="RollingUpdate",
                                             rollingUpdate=dict(maxSurge=1, maxUnavailable=0)))
    return dict(replicas=1, strategy=dict(type="Recreate"))


def estimate(target, backend, mesh):
    """One replacement, starting settled. Count limits even while the old Pods drain."""
    require(target in ("kubernetes", "compose") and backend in ("sqlite", "postgres")
            and type(mesh) is bool and (not mesh or target == "kubernetes"), "invalid-platform")
    cluster = target == "kubernetes"
    shared = backend == "postgres"
    plan = rollout(cluster and shared)
    steady = plan["replicas"]
    surge = plan["strategy"].get("rollingUpdate", {}).get("maxSurge", 0)
    # Budget a full retiring generation in addition to ordinary surge. This is
    # a planning allowance, never a bound on repeated or interrupted rollouts.
    retiring = steady if surge else 0
    database = LIMIT if shared and not cluster else ZERO
    requests = REQUEST + PROXY_REQUEST if mesh else REQUEST
    limits = LIMIT + PROXY_LIMIT if mesh else LIMIT

    def phase(count):
        return dict(api_instances=count, limits=asdict(limits * count + database),
                    requests=asdict(requests * count) if cluster else None)

    scope = "separate" if cluster else "included"
    return dict(target=target, backend=backend, mesh=mesh,
                database_scope=scope if shared else "embedded",
                maintenance_required=not surge, terminating_allowance=retiring,
                steady=phase(steady), rollout=phase(steady + surge),
                budget=phase(steady + surge + retiring))
