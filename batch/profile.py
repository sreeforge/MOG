"""Offline generation and exact comparison of a suspended study plan. No cluster client."""
import hashlib
import json
import re
import sys

NAMESPACE = "mog-screen"
ACCOUNT = "mog-worker"
LABEL = "app.kubernetes.io/name"
# Deliberately small subset of registry references. No credentials, variables, tags or ports.
SEGMENT = r"[a-z0-9]+(?:-[a-z0-9]+)*"
IMAGE = re.compile(rf"(localhost|{SEGMENT}(?:\.{SEGMENT})+)((?:/{SEGMENT})+)@sha256:[a-f0-9]{{64}}")


def require_image(image):
    match = IMAGE.fullmatch(image) if len(image) <= 384 else None
    if (not match or len(match[1]) + len(match[2]) > 255 or
            any(len(part) > 63 for part in match[1].split("."))):
        raise ValueError("expected a digest-pinned image")


def recipe(image):
    require_image(image)
    return (
        f"FROM {image}\n"
        "WORKDIR /opt/mog\n"
        "COPY worker.py LICENSE ./\n"
        "USER 65532:65532\n"
        'ENTRYPOINT ["python3","-I","-B","-S","/opt/mog/worker.py"]\n'
        'CMD ["day"]\n'
    )


def plan(case, image, architecture=None):
    require_image(image)
    if case not in ("day", "dusk"):
        raise ValueError("unknown case")
    return workload(image, architecture, NAMESPACE, ACCOUNT, "screen", [case])


def workload(image, architecture, namespace_name, service_account, component, arguments):
    """Build the common restricted envelope. Callers own their exact argv allowlist."""
    require_image(image)
    namespace = dict(apiVersion="v1", kind="Namespace", metadata=dict(
        name=namespace_name, labels={"pod-security.kubernetes.io/enforce": "restricted"}))
    isolation = dict(apiVersion="networking.k8s.io/v1", kind="NetworkPolicy",
                     metadata=dict(name="deny-all", namespace=namespace_name),
                     spec=dict(podSelector={}, policyTypes=["Ingress", "Egress"], ingress=[], egress=[]))
    account = dict(apiVersion="v1", kind="ServiceAccount", automountServiceAccountToken=False,
                   metadata=dict(name=service_account, namespace=namespace_name))
    container = dict(name=component, image=image, imagePullPolicy="Never", args=arguments,
                     securityContext=dict(allowPrivilegeEscalation=False, readOnlyRootFilesystem=True,
                                          privileged=False, capabilities=dict(drop=["ALL"])),
                     resources=dict(requests={"cpu": "100m", "memory": "64Mi"},
                                    limits={"cpu": "1", "memory": "128Mi"}))
    pod = dict(automountServiceAccountToken=False, serviceAccountName=service_account,
               restartPolicy="Never", enableServiceLinks=False, containers=[container],
               nodeSelector={"kubernetes.io/os": "linux"}, os={"name": "linux"},
               securityContext=dict(runAsNonRoot=True, runAsUser=65532, runAsGroup=65532,
                                    seccompProfile=dict(type="RuntimeDefault")))
    if architecture is not None:
        if architecture not in ("arm64", "amd64"):
            raise ValueError("unsupported architecture")
        pod["nodeSelector"]["kubernetes.io/arch"] = architecture
    name = component + "-" + arguments[-1] + "-" + hashlib.sha256(image.encode()).hexdigest()[:12]
    template = dict(metadata=dict(labels={LABEL: service_account}), spec=pod)
    job = dict(apiVersion="batch/v1", kind="Job", metadata=dict(namespace=namespace_name, name=name),
               spec=dict(suspend=True, completions=1, parallelism=1, backoffLimit=0,
                         activeDeadlineSeconds=120, template=template))
    return dict(apiVersion="v1", kind="List", items=[namespace, isolation, account, job])


def audit_fragment():
    # An input to operator review. Replacing an existing audit policy could drop unrelated events.
    return dict(rules=[dict(level="Metadata", namespaces=[NAMESPACE]),
                       dict(level="Metadata", resources=[
                           dict(group="", resources=["namespaces"], resourceNames=[NAMESPACE])])])


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def canonical(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"))


def check(case, image, raw, architecture=None):
    expected = plan(case, image, architecture)
    if len(raw) > 32768:
        raise ValueError("plan too large")
    actual = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    if canonical(actual) != canonical(expected):
        raise ValueError("plan differs from policy")
    return dict(status="matches-template", cluster_checked=False,
                plan_sha256=hashlib.sha256(canonical(expected).encode()).hexdigest())


def main(args):
    try:
        if args == ["audit-fragment"]:
            result = audit_fragment()
        elif len(args) == 2 and args[0] == "recipe":
            sys.stdout.write(recipe(args[1]))
            return 0
        elif len(args) == 3 and args[0] == "render":
            result = plan(args[1], args[2])
        elif len(args) == 3 and args[0] == "check":
            result = check(args[1], args[2], sys.stdin.buffer.read(32769))
        else:
            raise ValueError("unsupported request")
    except (ValueError, RecursionError):
        print('{"status":"withheld","reason":"invalid request or template mismatch"}')
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
