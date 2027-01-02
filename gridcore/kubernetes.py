"""Render private-cloud plans. No discovery, credentials, mutation, release or cluster client."""
from lfe.catalog import require
from lfe.kubernetes import resource
from . import mesh
from .image import ENTRY
from .sizing import EPHEMERAL_LIMIT_MIB, LIMIT, PROXY_LIMIT, PROXY_REQUEST, REQUEST, rollout
from .topology import (APP, BUNDLE, DATABASE, EDGE, ESCROW, GATEWAY, LABEL, PROBE, RUNTIME,
                       STATE, label, operand, storage_class)


def bundle(items):
    return dict(apiVersion="v1", kind="List", items=list(items))


def namespace(name, revision=None):
    result = resource("v1", "Namespace", name)
    labels = {"pod-security.kubernetes.io/" + mode: "restricted"
              for mode in ("warn", "audit", "enforce")}
    labels["mog.sreeforge.org/mode"] = "synthetic"
    if revision is not None:
        labels["istio.io/rev"] = label(revision)
    else:
        labels["istio-injection"] = "disabled"
    result["metadata"]["labels"] = labels
    return result


def claim(ns, name, storage, size):
    return resource("v1", "PersistentVolumeClaim", name, ns,
                    spec=dict(storageClassName=storage_class(storage), volumeMode="Filesystem",
                              accessModes=["ReadWriteOncePod"],
                              resources=dict(requests=dict(storage=size))))


def peer(namespace, labels):
    return dict(namespaceSelector=dict(matchLabels={"kubernetes.io/metadata.name": namespace}),
                podSelector=dict(matchLabels=labels))


def ports(port, *protocols):
    return [dict(port=port, protocol=p) for p in protocols or ["TCP"]]


def policy(ns, name, **spec):
    return resource("networking.k8s.io/v1", "NetworkPolicy", name, ns, spec=spec)


def boundary(plan, revision):
    label_selector = dict(matchLabels={LABEL: APP})
    ingress = [{"from": [peer(EDGE, {LABEL: GATEWAY})], "ports": ports(8443)}]
    outbound = []
    if plan.shared or revision:
        outbound.append(dict(to=[peer("kube-system", {"k8s-app": "kube-dns"})],
                             ports=ports(53, "UDP", "TCP")))
    if revision:
        outbound.append(dict(to=[peer("istio-system", {"app": "istiod"})], ports=ports(15012)))
    if plan.shared:
        outbound.append(dict(to=[peer(plan.db_namespace, {"cnpg.io/cluster": DATABASE})],
                             ports=ports(5432)))
    return policy(plan.name, "private-api", podSelector=label_selector,
                  policyTypes=["Ingress", "Egress"], ingress=ingress, egress=outbound)


def infrastructure(plan, storage=None, revision=None):
    if plan.shared:
        plan.require_cluster_database()
        require(storage is None, "api-needs-no-local-volume")
    ns = plan.name
    yield namespace(ns, revision)
    yield policy(ns, "deny-all", podSelector={}, policyTypes=["Ingress", "Egress"],
                 ingress=[], egress=[])
    yield resource("v1", "ServiceAccount", APP, ns, automountServiceAccountToken=False)
    yield resource("v1", "ResourceQuota", "budget", ns, spec=dict(hard={
        "pods": "5", "requests.cpu": "4", "requests.memory": "4Gi",
        "limits.cpu": "10", "limits.memory": "8Gi",
        # Primary, detached restore target and backup staging claim.
        "persistentvolumeclaims": "0" if plan.shared else "3",
        "requests.storage": "0" if plan.shared else "12Gi"}))
    if not plan.shared:
        yield claim(ns, plan.workspace, storage, "2Gi")
        yield claim(ns, "copies", storage, "8Gi")


def probe(kind, delay, count):
    return {"exec": {"command": [*ENTRY, "probe", kind, *PROBE]}, "periodSeconds": delay,
            "timeoutSeconds": 4, "failureThreshold": count}


def template(plan, args, revision=None):
    serving = args[0] == "serve"
    labels = {LABEL: APP if serving else "mog-maintenance"}
    if not revision:
        labels["sidecar.istio.io/inject"] = "false"
    metadata = dict(labels=labels)
    if revision:
        metadata["annotations"] = {"proxy.istio.io/config": '{"holdApplicationUntilProxyStarts":true}',
                                   "sidecar.istio.io/proxyCPU": PROXY_REQUEST.cpu,
                                   "sidecar.istio.io/proxyCPULimit": PROXY_LIMIT.cpu,
                                   "sidecar.istio.io/proxyMemory": PROXY_REQUEST.memory,
                                   "sidecar.istio.io/proxyMemoryLimit": PROXY_LIMIT.memory}
    security = dict(runAsNonRoot=True, runAsUser=65532, runAsGroup=65532,
                    seccompProfile=dict(type="RuntimeDefault"))
    keys = ["settings.json"]
    if serving:
        keys.extend(["clients.pem", "server.pem", "server.key"])
        if plan.shared:
            keys.extend(["database.pem", "database.password"])
    secret = dict(secretName=plan.credentials, defaultMode=0o440,
                  items=[dict(key=k, path=k) for k in keys])
    mounts = [dict(name="identity", mountPath=BUNDLE, readOnly=True)]
    volumes = [dict(name="identity", secret=secret)]
    if not plan.shared:
        mounts.append(dict(name="workspace", mountPath=STATE))
        volumes.append(dict(name="workspace", persistentVolumeClaim=dict(claimName=plan.workspace)))
    if args[0] in ("backup", "restore"):
        volumes.append(dict(name="copies", persistentVolumeClaim=dict(
            claimName="copies", readOnly=args[0] == "restore")))
        mounts.append(dict(name="copies", mountPath=ESCROW, readOnly=args[0] == "restore"))
    app = dict(name="mog", image=plan.image, imagePullPolicy="Never", command=ENTRY.copy(), args=args,
               securityContext=dict(security, privileged=False, allowPrivilegeEscalation=False,
                                    readOnlyRootFilesystem=True, capabilities=dict(drop=["ALL"])),
               resources=dict(requests={"cpu": REQUEST.cpu, "memory": REQUEST.memory,
                                        "ephemeral-storage": "32Mi"},
                              limits={"cpu": LIMIT.cpu, "memory": LIMIT.memory,
                                      "ephemeral-storage": f"{EPHEMERAL_LIMIT_MIB}Mi"}),
               volumeMounts=mounts)
    if serving:
        volumes.append(dict(name="runtime", emptyDir=dict(medium="Memory", sizeLimit="8Mi")))
        mounts.append(dict(name="runtime", mountPath=RUNTIME))
        app.update(ports=[dict(name="tcp-mog", containerPort=8443, protocol="TCP")],
                   startupProbe=probe("live", 5, 12), livenessProbe=probe("live", 20, 3),
                   readinessProbe=probe("ready", 10, 1),
                   lifecycle=dict(preStop={"exec": probe("drain", 5, 1)["exec"]}))
    spec = dict(os=dict(name="linux"), serviceAccountName=APP, automountServiceAccountToken=False,
                enableServiceLinks=False, restartPolicy="Always" if serving else "Never",
                terminationGracePeriodSeconds=45, volumes=volumes, containers=[app],
                securityContext=dict(runAsNonRoot=True, fsGroup=65532,
                                     fsGroupChangePolicy="OnRootMismatch",
                                     seccompProfile=dict(type="RuntimeDefault"),
                                     supplementalGroupsPolicy="Strict"),
                nodeSelector={"kubernetes.io/os": "linux", "kubernetes.io/arch": plan.arch})
    if plan.shared:
        spec["topologySpreadConstraints"] = [dict(
            maxSkew=1, minDomains=2, topologyKey="kubernetes.io/hostname",
            whenUnsatisfiable="DoNotSchedule", labelSelector=dict(matchLabels={LABEL: APP}))]
    return dict(metadata=metadata, spec=spec)


def service(plan, storage=None, revision=None):
    ns = plan.name
    items = list(infrastructure(plan, storage, revision))
    items.append(boundary(plan, revision))
    selected = {LABEL: APP}
    match = dict(matchLabels=selected)
    items.append(resource("v1", "Service", APP, ns, spec=dict(
        type="ClusterIP", selector=selected, ports=[dict(name="tcp-mog", port=8443,
                                                       targetPort="tcp-mog", protocol="TCP")])))
    if revision:
        items.extend(mesh.objects(plan))
    items.append(resource("policy/v1", "PodDisruptionBudget", APP, ns,
                          spec=dict(minAvailable=1, selector=match)))
    items.append(resource("apps/v1", "Deployment", APP, ns, spec=dict(
        **rollout(plan.shared), revisionHistoryLimit=3,
        minReadySeconds=15, progressDeadlineSeconds=300, selector=match,
        template=template(plan, plan.args(), revision))))
    return bundle(items)


def maintenance(plan, action, copy_id=None, receipt=None):
    """Separate suspended Job. Operator must first drain and fence the volume."""
    require(action in ("init", "backup", "restore"), "maintenance-action")
    args = plan.args(action, copy_id, receipt)
    suffix = "-" + copy_id if copy_id else ""
    if plan.volume_slot:
        suffix += "-" + plan.volume_slot
    name = label("mog-" + action + suffix)
    require(len(name) <= 50, "job-name")
    return resource("batch/v1", "Job", name, plan.name, spec=dict(
        suspend=True, completions=1, parallelism=1, backoffLimit=0, activeDeadlineSeconds=900,
        template=template(plan, args)))


def database(plan, storage, image, snapshot_class=None):
    """Optional CloudNativePG operand. Bring an operator, networking and approved credentials."""
    plan.require_cluster_database()
    ns = plan.db_namespace
    storage_class(storage)
    # The operator also needs API-server egress. Only render the known ingress peers.
    inside = {"cnpg.io/cluster": DATABASE}
    traffic = policy(ns, "database-ingress", podSelector={}, policyTypes=["Ingress"], ingress=[
        {"from": [peer(plan.name, {LABEL: APP})], "ports": ports(5432)},
        {"from": [peer(ns, inside)], "ports": ports(5432) + ports(8000)},
        {"from": [peer("cnpg-system", {LABEL: "cloudnative-pg"})],
         "ports": ports(8000) + ports(5432)}])
    pg = dict(instances=3, imageName=operand(image), imagePullPolicy="Never",
              enableSuperuserAccess=False, primaryUpdateStrategy="supervised",
              primaryLease=dict(leaseDurationSeconds=15, renewDeadlineSeconds=10,
                                retryPeriodSeconds=2, releasedLeaseDurationSeconds=1),
              probes=dict(liveness=dict(isolationCheck=dict(enabled=True))),
              certificates=dict(serverAltDNSNames=[plan.database_host]),
              affinity=dict(enablePodAntiAffinity=True, podAntiAffinityType="required",
                            topologyKey="kubernetes.io/hostname",
                            nodeSelector={"kubernetes.io/os": "linux", "kubernetes.io/arch": plan.arch}),
              storage=dict(storageClass=storage, size="32Gi"),
              resources=dict(requests=dict(cpu="500m", memory="1Gi"),
                             limits=dict(cpu="2", memory="2Gi")),
              bootstrap=dict(initdb=dict(database=plan.database_name, owner="mog_owner",
                                         encoding="UTF8", dataChecksums=True)),
              managed=dict(roles=[dict(name="mog_api", ensure="present", login=True, superuser=False,
                                       createdb=False, createrole=False, replication=False,
                                       passwordSecret=dict(name="mog-api-database"))]),
              postgresql=dict(pg_hba=["hostssl " + plan.database_name + " mog_api all scram-sha-256",
                                      "host all mog_api all reject"],
                              synchronous=dict(method="any", number=1, dataDurability="required",
                                               failoverQuorum=True),
                              parameters={"synchronous_commit": "on", "password_encryption": "scram-sha-256",
                                          "ssl_min_protocol_version": "TLSv1.3"}))
    if snapshot_class is not None:
        pg["backup"] = dict(target="prefer-standby", volumeSnapshot=dict(
            className=storage_class(snapshot_class), online=False, snapshotOwnerReference="none"))
    cluster = resource("postgresql.cnpg.io/v1", "Cluster", DATABASE, ns, spec=pg)
    return bundle([namespace(ns), traffic, cluster])


def snapshot(plan, copy_id):
    """One explicit cold backup request, never included in the serving plan."""
    plan.require_cluster_database()
    return resource("postgresql.cnpg.io/v1", "Backup", label("copy-" + label(copy_id)),
                    plan.db_namespace, spec=dict(cluster=dict(name=DATABASE), target="prefer-standby",
                                                 method="volumeSnapshot", online=False))


def self_check(plan, image, code):
    """Isolated source and simulation check, without workspace storage or service identity."""
    from contingency.deploy import pinned_digest
    from hardware.values import digest, hash_value

    pinned_digest(image)
    hash_value(code)
    # Outside the mog-* tenant namespace prefix. Rebuilding a runtime for the
    # same program produces a distinct immutable Job name even on the same CPU.
    ns, role = label("verify-" + plan.name), "mog-verify"
    labels = {LABEL: role, "sidecar.istio.io/inject": "false"}
    identity = resource("v1", "ServiceAccount", role, ns, automountServiceAccountToken=False)
    boundary = policy(ns, "isolated", podSelector={}, ingress=[], egress=[],
                      policyTypes=["Ingress", "Egress"])
    security = dict(runAsNonRoot=True, runAsUser=65532, runAsGroup=65532,
                    seccompProfile=dict(type="RuntimeDefault"))
    app = dict(name="verify", image=image, imagePullPolicy="Never", command=ENTRY.copy(),
               args=["self-check", "--expect", code],
               securityContext=dict(security, privileged=False, allowPrivilegeEscalation=False,
                                    readOnlyRootFilesystem=True, capabilities=dict(drop=["ALL"])),
               resources=dict(requests={"cpu": "100m", "memory": "96Mi", "ephemeral-storage": "8Mi"},
                              limits={"cpu": "500m", "memory": "192Mi", "ephemeral-storage": "16Mi"}))
    pod = dict(os=dict(name="linux"), serviceAccountName=role, automountServiceAccountToken=False,
               enableServiceLinks=False, restartPolicy="Never", terminationGracePeriodSeconds=10,
               containers=[app], securityContext=dict(security, supplementalGroupsPolicy="Strict"),
               nodeSelector={"kubernetes.io/os": "linux", "kubernetes.io/arch": plan.arch})
    job = resource("batch/v1", "Job", role + "-" + digest([image, code])[:16] + "-" + plan.arch, ns,
                   spec=dict(suspend=True, completions=1, parallelism=1, backoffLimit=0,
                             activeDeadlineSeconds=120,
                             template=dict(metadata=dict(labels=labels), spec=pod)))
    job["metadata"]["labels"] = labels.copy()
    return bundle([namespace(ns), identity, boundary, job])
