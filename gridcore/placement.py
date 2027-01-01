"""Optional upper-bound check of saved candidate nodes. No Kubernetes client."""
from lfe import preflight
from lfe.catalog import encode, require, sha
from . import sizing, trials

MAX_NODES = 64
HOST = "kubernetes.io/hostname"
REVISION = "mog.service-nodes/v1"


def demand(size):
    require(size["target"] == "kubernetes", "kubernetes-required")
    count = size["steady"]["api_instances"]
    limits = size["steady"]["limits"]
    return (limits["cpu_m"] // count, limits["memory_mib"] // count,
            sizing.EPHEMERAL_LIMIT_MIB, 1)


def project(nodes, profile, size):
    """Keep a sorted, capped vector per host. Drop all names, labels, notes and addresses."""
    per_pod = demand(size)
    maximum = size["budget"]["api_instances"]
    selector = {"kubernetes.io/os": "linux", "kubernetes.io/arch": profile["arch"]}
    try:
        require(nodes["apiVersion"] == "v1" and nodes["kind"] in ("List", "NodeList")
                and type(nodes["items"]) is list and 1 <= len(nodes["items"]) <= MAX_NODES,
                "node-list")
        meta = nodes.get("metadata", {})
        require(meta.get("continue", "") == ""
                and trials.number(meta.get("remainingItemCount", 0)) == 0, "partial-capture")
        names, uids, hosts = set(), set(), set()
        rows = []
        for item in nodes["items"]:
            if nodes["kind"] == "List":
                require(item["apiVersion"] == "v1" and item["kind"] == "Node", "node-kind")
            available = preflight.inspect(item, profile["arch"], selector)
            info = item["metadata"]
            host = info["labels"][HOST]
            require(type(host) is str and host and host not in hosts
                    and info["name"] not in names and info["uid"] not in uids, "node-identity")
            hosts.add(host)
            names.add(info["name"])
            uids.add(info["uid"])
            capacity = (available["cpu"], available["memory"] // 2**20,
                        available["ephemeral-storage"] // 2**20, available["pods"])
            rows.append([min(value, need * maximum)
                         for value, need in zip(capacity, per_pod, strict=True)])
    except (TypeError, AttributeError, KeyError, IndexError) as exc:
        raise ValueError("node-capture") from exc
    return dict(revision=REVISION, capture_sha256=sha(encode(nodes)),
                plan_sha256=profile["plan_sha256"], capacity=sorted(rows))


def assess(projection, profile, size):
    per_pod = demand(size)
    trials.exact(projection, ("revision", "capture_sha256", "plan_sha256", "capacity"))
    trials.digest(projection["capture_sha256"])
    rows = projection["capacity"]
    require(projection["revision"] == REVISION and projection["plan_sha256"] == profile["plan_sha256"]
            and type(rows) is list and 1 <= len(rows) <= MAX_NODES, "node-evidence")
    maximum = size["budget"]["api_instances"]
    slots = []
    for row in rows:
        require(type(row) is list and len(row) == len(per_pod), "node-capacity")
        for value, need in zip(row, per_pod, strict=True):
            trials.number(value, 0, need * maximum)
        # Identical API Pods. Leftovers on different hosts cannot be combined.
        slots.append(min(value // need for value, need in zip(row, per_pod, strict=True)))
    require(rows == sorted(rows), "noncanonical-node-order")
    # The shared deployment spreads over hostnames with minDomains=2, maxSkew=1.
    # Budget retiring Pods separately. This does not model scheduler state.
    spread = min(len(rows), size["rollout"]["api_instances"])
    required = max(size["steady"]["api_instances"], spread)
    fit = preflight.group_fit([tuple(row) for row in rows], [per_pod] * maximum)
    return dict(nodes=len(rows), capable_hosts=sum(n > 0 for n in slots), required_hosts=required,
                covered_pods=min(maximum, sum(slots)), planned_pods=maximum,
                whole_pods=fit, scope="allocatable-before-occupancy",
                current_load_checked=False, scheduler_checked=False)
