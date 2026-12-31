"""Review the installed policy and namespace inventory before emitting a resume patch.

Saved objects cannot establish cluster identity, effective RBAC, CNI enforcement or
freshness. Collect the lists through an independently trusted, read-only channel.
"""
from copy import deepcopy

from . import kubernetes
from .catalog import ARCH, encode, require, sha
from .observed import UID, complete_list, defaults, normalize_memory, same

ACCESS = {"NetworkPolicy", "Role", "ResourceQuota", "LimitRange", "ServiceAccount"}


def index(snapshot):
    complete_list(snapshot)
    entries, seen = {}, set()
    for obj in snapshot["items"]:
        meta = obj["metadata"]
        key = obj["kind"], meta["name"]
        uid = meta["uid"]
        require(type(uid) is str and UID.fullmatch(uid) and uid not in seen and
                key not in entries and "deletionTimestamp" not in meta, "policy-identity")
        require(not meta.get("annotations") and not meta.get("ownerReferences")
                and not meta.get("finalizers"), "unexpected-policy-metadata")
        if key[0] != "Namespace":
            require(not meta.get("labels"), "unexpected-policy-labels")
        entries[key] = obj
        seen.add(uid)
    return entries


def quantities(data):
    for name, quantity in data.items():
        if name.endswith(("memory", "ephemeral-storage")):
            data[name] = normalize_memory(quantity)
    return data


def check_object(target, actual):
    """Compare spec and rules after a bounded set of Kubernetes API defaults."""
    item = deepcopy(actual)
    kind = target["kind"]
    meta = item.pop("metadata")
    expected = target["metadata"]
    same(meta.get("namespace"), expected.get("namespace"), "policy-namespace")
    spec = item.get("spec")
    if kind == "Namespace":
        labels = dict(expected["labels"], **{"kubernetes.io/metadata.name": expected["name"]})
        same(meta["labels"], labels, "namespace-labels")
        same(item.pop("spec"), {"finalizers": ["kubernetes"]}, "namespace-finalizers")
        same(item.pop("status"), {"phase": "Active"}, "namespace-state")
    elif kind == "NetworkPolicy":
        for field in ("ingress", "egress"):
            spec.setdefault(field, [])
    elif kind == "ResourceQuota":
        quantities(spec["hard"])
        status = item.pop("status")
        same(quantities(status["hard"]), target["spec"]["hard"], "quota-not-observed")
    elif kind == "LimitRange":
        limit, = spec["limits"]
        for field in ("min", "max", "default", "defaultRequest"):
            quantities(limit[field])
        defaults(limit, {"default": limit["max"], "defaultRequest": limit["max"]}, "limit-defaults")
    elif kind in ("ValidatingAdmissionPolicy", "ValidatingAdmissionPolicyBinding"):
        if kind == "ValidatingAdmissionPolicy":
            status = item.pop("status")
            generation = meta["generation"]
            require(type(generation) is int and generation > 0, "missing-policy-generation")
            same(status["observedGeneration"], generation, "policy-not-observed")
            same(status["typeChecking"], {}, "admission-expression-warnings")
            same(status.get("conditions", []), [], "admission-conditions")
            match = spec["matchConstraints"]
        else:
            match = spec["matchResources"]
        defaults(match, dict(matchPolicy="Equivalent", objectSelector={}), "admission-selector")
    same(item, {k: v for k, v in target.items() if k != "metadata"}, "policy-content")


def projections(plan, snapshot):
    """Check every immutable input, including the exact bytes projected into each worker."""
    require(type(snapshot) is dict and snapshot.get("kind") in ("List", "ConfigMapList"),
            "configmap-list")
    actual = index(dict(snapshot, kind="List"))
    expected = {("ConfigMap", obj["metadata"]["name"]): obj for obj in plan["items"]
                if obj["kind"] == "ConfigMap"}
    require(actual.keys() == expected.keys(), "configmap-selection")
    for key, resource in expected.items():
        check_object(resource, actual[key])
    return sha(encode(snapshot))


def verify(names, registry, guards, access, *, parallelism=1, study=None, arch=ARCH, pull="Never",
           configmaps=None):
    plan = kubernetes.render(names, registry, parallelism, study=study, arch=arch, pull=pull)
    expected = {(item["kind"], item["metadata"]["name"]): item for item in plan["items"]
                if item["kind"] not in ("Job", "ConfigMap")}
    namespace = plan["items"][0]["metadata"]["name"]
    try:
        inputs = projections(plan, configmaps) if configmaps is not None else None
        installed = index(guards)
        local = index(access)
        require(installed.keys() == expected.keys(), "policy-selection")
        # List all namespace policies and bindings, including those outside the submitted list.
        # A second NetworkPolicy could allow traffic even when deny-all is still present.
        default = local.pop(("ServiceAccount", "default"))
        require(set(default) <= {"kind", "apiVersion", "metadata", "secrets", "imagePullSecrets"}
                and default["apiVersion"] == "v1" and default["metadata"]["namespace"] == namespace and
                not default.get("secrets") and not default.get("imagePullSecrets"), "default-credentials")
        require(local.keys() == {k for k in expected if k[0] in ACCESS}, "unexpected-access-resource")
        for key, target in expected.items():
            check_object(target, installed[key])
            if key in local:
                same(local[key]["metadata"]["uid"], installed[key]["metadata"]["uid"], "policy-replaced")
                check_object(target, local[key])
    except (AttributeError, KeyError, TypeError, IndexError) as exc:
        raise ValueError("invalid-policy-capture") from exc
    return dict(revision="mog.lfe-guard-review/v1", mode="synthetic", operational_authority=False,
                authenticated=False, verification="saved-policy-match", namespace=namespace,
                plan_sha256=sha(encode(plan)), guards_sha256=sha(encode(guards)),
                access_sha256=sha(encode(access)), configmaps_sha256=inputs, objects=len(expected))
