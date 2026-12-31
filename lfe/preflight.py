"""Review a saved, selector-filtered Node list against a synthetic Kubernetes plan.

Use allocatable resources as an upper bound. Occupancy, runtime configuration
and the actual scheduling decision must be checked by the cluster operator.
"""
import re

from .catalog import ARCH, encode, require, sha
from .kubernetes import render

# Integer quantities emitted by the kubelet. Compare CPU in millicores, storage
# in bytes, and Pod counts directly. A lower bound cannot round up.
SCALE = {"": 1, "k": 1000, "M": 1000**2, "G": 1000**3, "T": 1000**4, "P": 1000**5,
         "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4, "Pi": 1024**5}
UNITS = {"cpu": {"": 1000, "m": 1}, "memory": SCALE, "ephemeral-storage": SCALE, "pods": {"": 1}}


def quantity(key, value):
    match = re.fullmatch(r"(0|[1-9][0-9]{0,18})([a-zA-Z]{0,2})", value) if type(value) is str else None
    require(match and match[2] in UNITS[key], "node-quantity")
    result = int(match[1]) * UNITS[key][match[2]]
    require(result <= 2**63 - 1, "node-quantity")
    return result


def inspect(item, arch, selector):
    require(item.get("kind", "Node") == "Node" and item.get("apiVersion", "v1") == "v1", "node-kind")
    meta, spec, status = item["metadata"], item["spec"], item["status"]
    require(all(type(meta[key]) is str and meta[key] for key in ("name", "uid")), "node-identity")
    require(meta.get("deletionTimestamp") is None and spec.get("unschedulable", False) is False,
            "node-unavailable")
    info, labels = status["nodeInfo"], meta["labels"]
    require(all(labels[k] == v for k, v in selector.items()) and info["operatingSystem"] == "linux"
            and info["architecture"] == arch, "node-platform")
    require(status.get("features", {}).get("supplementalGroupsPolicy") is True, "node-strict-groups")
    taints = spec.get("taints", [])
    require(type(taints) is list and all(t["effect"] == "PreferNoSchedule" for t in taints),
            "node-taint")
    conditions = status["conditions"]
    require(type(conditions) is list, "node-conditions")
    actual = {condition["type"]: condition["status"] for condition in conditions}
    require(len(actual) == len(conditions) and actual.get("Ready") == "True"
            and actual.get("NetworkUnavailable", "False") == "False"
            and all(actual.get(k) == "False" for k in ("MemoryPressure", "DiskPressure", "PIDPressure")),
            "node-conditions")
    return {key: quantity(key, status["allocatable"][key]) for key in UNITS}


def group_fit(capacities, requests, *, max_states=4096):
    """Pack whole Pods, never fractions of a Pod, into advertised node resources."""
    # Limit the search on large heterogeneous clusters. Exhaustion is inconclusive.
    # A successful assignment is a capacity example, not a scheduling instruction.
    jobs = sorted(requests, reverse=True)
    remaining = max_states

    def visit(index, space):
        nonlocal remaining
        if index == len(jobs):
            return True
        if not remaining:
            return None
        remaining -= 1
        need = jobs[index]
        previous = None
        for i, node in enumerate(space):
            if node == previous:
                continue
            previous = node
            if any(a < b for a, b in zip(node, need, strict=True)):
                continue
            free = tuple(a - b for a, b in zip(node, need, strict=True))
            smaller = space[:i] + space[i+1:] + [free]
            outcome = visit(index + 1, sorted(smaller))
            if outcome is not False:
                return outcome
        return False

    if any(sum(column) < sum(demand)
           for column, demand in zip(zip(*capacities), zip(*jobs), strict=True)):
        return "insufficient"
    found = visit(0, sorted(capacities))
    return "unknown" if found is None else "fits" if found else "insufficient"


def concurrency(names, parallelism, study, specs, available):
    from .batches import schedule

    fields = ("memory", "cpu", "ephemeral-storage", "pods")
    capacities = [tuple(node[k] for k in fields) for node in available]
    requests = {}
    for pod in specs:
        container, = pod["containers"]
        values = container["resources"]["requests"]
        requests[container["name"]] = tuple(quantity(k, values[k]) for k in fields[:-1]) + (1,)
    groups = []
    for index, group in enumerate(schedule(names, parallelism, study)["batches"], 1):
        jobs = [requests[k] for k in group]
        memory, cpu, storage, count = map(sum, zip(*jobs, strict=True))
        groups.append(dict(batch=index, pods=count, memory_bytes=memory, cpu_millicores=cpu,
                           ephemeral_storage_bytes=storage, allocatable_fit=group_fit(capacities, jobs)))
    return dict(scope="allocatable-before-occupancy", current_load_checked=False, batches=groups)


def check(names, registry, nodes, *, study=None, arch=ARCH, parallelism=1, pull="Never"):
    plan = render(names, registry, parallelism=parallelism, study=study, arch=arch, pull=pull)
    specs = [item["spec"]["template"]["spec"] for item in plan["items"] if item["kind"] == "Job"]
    selector = specs[0]["nodeSelector"]
    require(all(spec["nodeSelector"] == selector and len(spec["containers"]) == 1 for spec in specs),
            "unknown-worker-shape")
    requests = [spec["containers"][0]["resources"]["requests"] for spec in specs]
    need = {key: max(quantity(key, row[key]) for row in requests) for key in UNITS if key != "pods"}
    need["pods"] = 1
    try:
        require(nodes["apiVersion"] == "v1" and nodes["kind"] in ("List", "NodeList")
                and type(nodes["items"]) is list and 0 < len(nodes["items"]) <= 256, "node-list")
        meta = nodes.get("metadata", {})
        require(meta.get("continue", "") == "" and meta.get("remainingItemCount", 0) == 0,
                "partial-node-list")
        available = []
        for item in nodes["items"]:
            if nodes["kind"] == "List":
                require(item["kind"] == "Node" and item["apiVersion"] == "v1", "node-kind")
            available.append(inspect(item, arch, selector))
        for key in ("name", "uid"):
            require(len({item["metadata"][key] for item in nodes["items"]}) == len(available), "duplicate-node")
    except (AttributeError, TypeError, KeyError, IndexError):
        raise ValueError("invalid-node-capture") from None

    # Every node in this dedicated lab must be able to fit every single Job.
    # Do not pool resources across nodes or infer free capacity from allocatable.
    for key, minimum in need.items():
        require(all(row[key] >= minimum for row in available), "node-insufficient-" + key)
    identities = sorted((item["metadata"]["name"], item["metadata"]["uid"]) for item in nodes["items"])
    extra = {}
    if parallelism > 1:
        extra["concurrency"] = concurrency(names, parallelism, study, specs, available)
    return dict(revision="mog.lfe-preflight/v1", mode="synthetic", architecture=arch,
                node_set_sha256=sha(encode(identities)),
                plan_sha256=sha(encode(plan)), nodes_sha256=sha(encode(nodes)), nodes=len(available),
                jobs=len(specs), pod_quota=parallelism, scope="individual-job-allocatable-limits",
                largest_request=dict(cpu_millicores=need["cpu"], memory_bytes=need["memory"],
                                     ephemeral_storage_bytes=need["ephemeral-storage"]),
                operational_authority=False, **extra)


def placement(names, registry, snapshot, nodes, expected, **options):
    """Check the current node list and the assignments of already verified Pods."""
    if expected is None:
        require(nodes is None, "node-policy-required")
        return {}
    require(type(nodes) is dict, "nodes-required")
    fit = check(names, registry, nodes, **options)
    require(fit["node_set_sha256"] == expected, "node-set-mismatch")
    members = {item["metadata"]["name"] for item in nodes["items"]}
    for item in snapshot["items"]:
        if item["kind"] == "Pod":
            require(item["spec"]["nodeName"] in members, "unapproved-node")
    return dict(nodes_sha256=fit["nodes_sha256"])
