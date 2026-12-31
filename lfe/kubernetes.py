"""Generate suspended, independent Jobs. No cluster discovery or deployment."""
import re

from .catalog import ARCH, catalog, encode, identity, platform_files, require, select, sha
from .oci import config
from .release import release
from .study import check_study, task

GROUP = "mog.sreeforge.org"
WORKER = "mog-worker"
PLAN = "/var/run/mog-plan"
POLICY_API = "admissionregistration.k8s.io/v1"
DNS = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
PREFIX = re.compile(rf"(?P<host>{DNS}(?:\.{DNS})+)(?::(?P<port>[1-9][0-9]{{0,4}}))?(?:/{DNS})+")


def prefix(value):
    match = PREFIX.fullmatch(value) if type(value) is str and len(value) <= 160 else None
    require(match and int(match["port"] or "443") <= 65535, "registry-path")
    return value


def resource(api, kind, name, namespace=None, **fields):
    meta = {"name": name}
    if namespace:
        meta["namespace"] = namespace
    return dict(apiVersion=api, kind=kind, metadata=meta, **fields)


def base_resources(namespace, count, concurrency, memory):
    ns = resource("v1", "Namespace", namespace)
    ns["metadata"]["labels"] = {
        GROUP + "/mode": "synthetic",
        **{"pod-security.kubernetes.io/" + mode: "restricted" for mode in ("enforce", "warn", "audit")},
    }
    yield ns
    yield resource("networking.k8s.io/v1", "NetworkPolicy", "deny-all", namespace,
                   spec=dict(podSelector={}, policyTypes=["Ingress", "Egress"], ingress=[], egress=[]))
    yield resource("v1", "ServiceAccount", WORKER, namespace, automountServiceAccountToken=False)
    yield resource("rbac.authorization.k8s.io/v1", "Role", "mog-review", namespace, rules=[
        dict(apiGroups=["batch"], resources=["jobs"], verbs=["get", "list", "watch"]),
        dict(apiGroups=[""], resources=["pods"], verbs=["get", "list", "watch"]),
        dict(apiGroups=[""], resources=["pods/log"], verbs=["get"]),
    ])
    yield resource("v1", "LimitRange", "worker-size", namespace, spec=dict(limits=[
        dict(type="Container", min={"cpu": "1", "memory": "256Mi"},
             max={"cpu": "1", "memory": f"{memory}Mi", "ephemeral-storage": "256Mi"})]))
    yield resource("v1", "ResourceQuota", "workers", namespace, spec={"hard": {
        "count/jobs.batch": str(count), "pods": str(concurrency), "services": "0",
        "persistentvolumeclaims": "0", "secrets": "0",
        **{f"{kind}.{key}": value for kind in ("requests", "limits")
           for key, value in (("cpu", str(concurrency)), ("memory", f"{concurrency * memory}Mi"),
                              ("ephemeral-storage", f"{concurrency * 256}Mi"))},
    }})


def scratch(mebibytes):
    return min(1024, mebibytes // 2)


def arguments(key, request):
    if request is None:
        return ["check", key, "--cluster-plan"]
    return ["study", key, "--cluster-plan", sha(encode(request))]


def workload(namespace, row, image, request, arch=ARCH, pull="Never"):
    project = row["id"]
    name = "mog-" + project
    definition = identity(project, arch)
    plan = resource("v1", "ConfigMap", name, namespace, immutable=True,
                    data={"component.json": encode(definition).decode("ascii")})
    if request is not None:
        plan["data"]["task.json"] = encode(request).decode("ascii")
    yield plan
    security = dict(runAsNonRoot=True, runAsUser=65532, runAsGroup=65532,
                    seccompProfile={"type": "RuntimeDefault"})
    limits = {"cpu": "1", "memory": f"{row['memory_mib']}Mi", "ephemeral-storage": "256Mi"}
    worker = dict(name=project, image=image, imagePullPolicy=pull,
                  command=config(project)["Entrypoint"], args=arguments(project, request),
                  resources=dict(requests=limits, limits=limits),
                  securityContext=dict(**security, allowPrivilegeEscalation=False, privileged=False,
                                       readOnlyRootFilesystem=True, capabilities={"drop": ["ALL"]}),
                  volumeMounts=[dict(name="scratch", mountPath="/tmp"),
                                dict(name="plan", mountPath=PLAN, readOnly=True)])
    pod = dict(serviceAccountName=WORKER, automountServiceAccountToken=False,
               enableServiceLinks=False, restartPolicy="Never", terminationGracePeriodSeconds=30,
               nodeSelector={"kubernetes.io/arch": arch, "kubernetes.io/os": "linux"},
               securityContext=dict(security, supplementalGroupsPolicy="Strict"),
               os={"name": "linux"}, containers=[worker],
               volumes=[dict(name="scratch", emptyDir=dict(medium="Memory", sizeLimit=str(scratch(row["memory_mib"])) + "Mi")),
                        dict(name="plan", configMap=dict(name=name, defaultMode=0o444))])
    tags = {"app.kubernetes.io/name": project, GROUP + "/mode": "synthetic"}
    template = dict(metadata=dict(labels=tags), spec=pod)
    job = resource("batch/v1", "Job", name, namespace,
                   spec=dict(suspend=True, parallelism=1, completions=1, backoffLimit=0,
                             activeDeadlineSeconds=120 + row["deadline_seconds"], template=template))
    job["metadata"]["labels"] = tags
    yield job


def admission(namespace, images, requests, rows, *, jobs, arch=ARCH, pull="Never"):
    """Scope cluster-level policy by the immutable namespace name. No subjects are granted access."""
    platform_files(arch)
    require(pull in ("Never", "IfNotPresent"), "unsupported-pull-policy")
    name = namespace + ("-jobs" if jobs else "-pods")
    selector = {"matchLabels": {"kubernetes.io/metadata.name": namespace}}
    resources = ["jobs"] if jobs else ["pods", "pods/ephemeralcontainers"]
    rule = dict(apiGroups=["batch" if jobs else ""], apiVersions=["v1"], operations=["CREATE", "UPDATE"],
                resources=resources, scope="Namespaced")
    args = {key: arguments(key, val) for key, val in requests.items()}
    memory = {k: rows[k]["memory_mib"] * 1024**2 for k in images}
    sizes = {k: scratch(rows[k]["memory_mib"]) * 1024**2 for k in images}
    deadlines = {k: 120 + rows[k]["deadline_seconds"] for k in images}
    variables = [
        dict(name="pod", expression="object.spec.template.spec" if jobs else "object.spec"),
        dict(name="worker", expression="variables.pod.containers[0]"),
        dict(name="approved", expression=encode(images).decode("ascii")),
        dict(name="args", expression=encode(args).decode("ascii")),
        dict(name="memory", expression=encode(memory).decode("ascii")),
        dict(name="scratch", expression=encode(sizes).decode("ascii")),
    ]
    conditions = [
        ("One finite worker", "size(variables.pod.containers) == 1 && "
         "!has(variables.pod.initContainers) && !has(variables.pod.ephemeralContainers) && "
         "variables.pod.restartPolicy == 'Never' && !has(variables.worker.ports) && "
         "!has(variables.worker.volumeDevices) && !has(variables.worker.workingDir) && "
         "(!has(variables.worker.tty) || !variables.worker.tty) && "
         "(!has(variables.worker.stdin) || !variables.worker.stdin)"),
        ("Isolated Linux worker", "variables.pod.os.name == 'linux' && "
         "variables.pod.nodeSelector == {'kubernetes.io/arch': '" + arch + "', 'kubernetes.io/os': 'linux'} && "
         "(!has(variables.pod.hostNetwork) || !variables.pod.hostNetwork) && "
         "(!has(variables.pod.hostPID) || !variables.pod.hostPID) && "
         "(!has(variables.pod.hostIPC) || !variables.pod.hostIPC) && "
         "(!has(variables.pod.shareProcessNamespace) || !variables.pod.shareProcessNamespace) && "
         "!has(variables.pod.hostAliases) && !has(variables.pod.dnsConfig) && "
         "!has(variables.pod.runtimeClassName)"),
        ("Dedicated account without credentials", "variables.pod.serviceAccountName == 'mog-worker' && "
         "has(variables.pod.automountServiceAccountToken) && !variables.pod.automountServiceAccountToken && "
         "!variables.pod.enableServiceLinks && !has(variables.pod.imagePullSecrets)"),
        ("Approved image and command", "variables.worker.name in variables.approved && "
         "variables.worker.image == variables.approved[variables.worker.name] && "
         "variables.worker.command == " + encode(config("worker")["Entrypoint"]).decode("ascii") +
         " && variables.worker.args == variables.args[variables.worker.name] && "
         "variables.worker.imagePullPolicy == '" + pull + "'"),
        ("No environment injection", "!has(variables.worker.env) && !has(variables.worker.envFrom) && "
         "!has(variables.worker.lifecycle) && !has(variables.worker.livenessProbe) && "
         "!has(variables.worker.readinessProbe) && !has(variables.worker.startupProbe)"),
        ("Restricted identity", "variables.worker.securityContext.runAsUser == 65532 && "
         "variables.worker.securityContext.runAsGroup == 65532 && "
         "variables.worker.securityContext.runAsNonRoot && !variables.worker.securityContext.privileged && "
         "variables.pod.securityContext.supplementalGroupsPolicy == 'Strict' && "
         "!has(variables.pod.securityContext.supplementalGroups) && "
         "!has(variables.pod.securityContext.fsGroup) && "
         "variables.pod.securityContext.runAsUser == 65532 && "
         "variables.pod.securityContext.runAsGroup == 65532 && "
         "variables.pod.securityContext.runAsNonRoot && "
         "variables.pod.securityContext.seccompProfile.type == 'RuntimeDefault' && "
         "variables.worker.securityContext.readOnlyRootFilesystem && "
         "!variables.worker.securityContext.allowPrivilegeEscalation && "
         "variables.worker.securityContext.capabilities.drop == ['ALL'] && "
         "!has(variables.worker.securityContext.capabilities.add) && "
         "variables.worker.securityContext.seccompProfile.type == 'RuntimeDefault'"),
        ("Only scratch and plan volumes", "size(variables.pod.volumes) == 2 && "
         "variables.pod.volumes.exists(v, v.name == 'scratch' && has(v.emptyDir) && "
         "v.emptyDir.medium == 'Memory' && quantity(v.emptyDir.sizeLimit).asInteger() == "
         "variables.scratch[variables.worker.name]) && "
         "variables.pod.volumes.exists(v, v.name == 'plan' && has(v.configMap) && "
         "v.configMap.name == 'mog-' + variables.worker.name && !has(v.configMap.items) && "
         "v.configMap.defaultMode == 292 && !has(v.configMap.optional))"),
        ("Bounded compute and scratch space",
         "variables.worker.resources.requests == variables.worker.resources.limits && "
         "size(variables.worker.resources.limits) == 3 && "
         "quantity(variables.worker.resources.limits['cpu']).asInteger() == 1 && "
         "quantity(variables.worker.resources.limits['memory']).asInteger() == "
         "variables.memory[variables.worker.name] && "
         "quantity(variables.worker.resources.limits['ephemeral-storage']).asInteger() == 268435456"),
        ("Fixed mount paths", "size(variables.worker.volumeMounts) == 2 && "
         "variables.worker.volumeMounts.exists(m, m.name == 'scratch' && m.mountPath == '/tmp') && "
         "variables.worker.volumeMounts.exists(m, m.name == 'plan' && m.mountPath == '/var/run/mog-plan' && m.readOnly) && "
         "variables.worker.volumeMounts.all(m, !has(m.mountPropagation) && "
         "!has(m.subPath) && !has(m.subPathExpr))"),
    ]
    if jobs:
        variables.append(dict(name="deadlines", expression=encode(deadlines).decode("ascii")))
        conditions.append(("Create suspended singleton jobs only",
                           "(request.operation != 'CREATE' || object.spec.suspend) && "
                           "object.spec.parallelism == 1 && object.spec.completions == 1 && "
                           "object.spec.backoffLimit == 0 && !has(object.spec.podFailurePolicy) && "
                           "object.spec.activeDeadlineSeconds == variables.deadlines[variables.worker.name] && "
                           "object.metadata.name == 'mog-' + variables.worker.name"))
    else:
        conditions.append(("Expected Job owner", "has(object.metadata.ownerReferences) && "
                           "size(object.metadata.ownerReferences) == 1 && "
                           "object.metadata.ownerReferences.all(o, o.kind == 'Job' && o.apiVersion == 'batch/v1' "
                           "&& o.controller && o.name == 'mog-' + variables.worker.name)"))
    policy = resource(POLICY_API, "ValidatingAdmissionPolicy", name, spec=dict(
        failurePolicy="Fail", matchConstraints=dict(namespaceSelector=selector, resourceRules=[rule]),
        variables=variables, validations=[dict(expression=expr, message=msg) for msg, expr in conditions]))
    binding = resource(POLICY_API, "ValidatingAdmissionPolicyBinding", name, spec=dict(
        policyName=name, validationActions=["Deny", "Audit"], matchResources=dict(namespaceSelector=selector)))
    return policy, binding


def render(names, registry, parallelism=1, *, study=None, arch=ARCH, pull="Never"):
    """Render data only. An authorized reviewer must separately admit and release each Job."""
    projects = select(names)
    repo = prefix(registry)
    require(pull in ("Never", "IfNotPresent"), "unsupported-pull-policy")
    require(type(parallelism) is int and 1 <= parallelism <= len(projects), "invalid-concurrency")
    if study is not None:
        check_study(study, projects)
    requests = {p: task(study, p) if study is not None else None for p in projects}
    images = {p: f"{repo}/{p}@" + release(p, arch)["manifest"] for p in projects}
    namespace = "mog-lfe-" + sha(encode([images, parallelism, requests, pull]))[:16]
    rows = catalog()
    items = list(base_resources(namespace, len(images), parallelism,
                                max(rows[k]["memory_mib"] for k in projects)))
    for jobs in (True, False):
        items.extend(admission(namespace, images, requests, rows, jobs=jobs, arch=arch, pull=pull))
    for key in projects:
        items.extend(workload(namespace, rows[key], images[key], requests[key], arch, pull))
    return dict(apiVersion="v1", kind="List", items=items)
