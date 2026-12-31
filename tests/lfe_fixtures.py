"""Synthetic wire examples for offline unit tests only. No native execution here."""
from lfe import evidence, reference, study, worker
from lfe.catalog import identity


def fixed(names):
    return [worker.receipt(identity(k), evidence.expected(k)) for k in names]


def observations(doc):
    rows = []
    for key in doc["projects"]:
        request = study.task(doc, key)
        rows.append(worker.receipt(identity(key), reference.answer(request), request))
    return rows


def policy_lists(names, registry, **options):
    from copy import deepcopy
    from lfe import guards, kubernetes

    approved = kubernetes.render(names, registry, **options)["items"]
    namespace = approved[0]["metadata"]["name"]
    installed = []
    for index, resource in enumerate(approved):
        kind = resource["kind"]
        if kind in ("Job", "ConfigMap"):
            continue
        obj = deepcopy(resource)
        meta = obj["metadata"]
        meta.update(uid=f"uid-{index}", resourceVersion="12")
        spec = obj.get("spec")
        if kind == "Namespace":
            meta["labels"]["kubernetes.io/metadata.name"] = namespace
            obj.update(status={"phase": "Active"}, spec={"finalizers": ["kubernetes"]})
        elif kind == "LimitRange":
            entry, = spec["limits"]
            for name in ("default", "defaultRequest"):
                entry[name] = entry["max"].copy()
        elif kind == "ResourceQuota":
            obj["status"] = dict(hard=spec["hard"].copy(), used={"pods": "0"})
        elif kind == "NetworkPolicy":
            del spec["ingress"], spec["egress"]
        elif kind == "ValidatingAdmissionPolicy":
            meta["generation"] = 1
            obj["status"] = {"observedGeneration": 1, "typeChecking": {}}
            spec["matchConstraints"].update(objectSelector={}, matchPolicy="Equivalent")
        elif kind == "ValidatingAdmissionPolicyBinding":
            spec["matchResources"].update(objectSelector={}, matchPolicy="Equivalent")
        installed.append(obj)
    access = [deepcopy(obj) for obj in installed if obj["kind"] in guards.ACCESS]
    access.append(dict(apiVersion="v1", kind="ServiceAccount",
                       metadata=dict(name="default", namespace=namespace, uid="unrelated")))
    return tuple(dict(kind="List", apiVersion="v1", items=items) for items in (installed, access))


def projected(names, registry, **options):
    from lfe import kubernetes

    items = [obj for obj in kubernetes.render(names, registry, **options)["items"] if obj["kind"] == "ConfigMap"]
    for number, obj in enumerate(items):
        obj["metadata"].update(uid=f"map-{number}", resourceVersion=str(100 + number))
    return dict(kind="List", apiVersion="v1", metadata={"resourceVersion": ""}, items=items)
