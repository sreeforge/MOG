"""Portable workload contracts. These tests perform no cluster or runtime operations."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from energy import study
from gridcore import compose, deploy, image, kubernetes as k, settings, topology
from lfe.catalog import DATABASE, decode, encode, sha

API = "mirror.example.invalid/mog/service@sha256:" + "a" * 64
PG = "mirror.example.invalid/data/postgres:17.12-bookworm@sha256:" + "b" * 64
CLASS = "private-csi"


def doc(shared):
    who = dict(sha256="e" * 64, subject="engineer")
    if not shared:
        who["role"] = "analyst"
    return dict(revision=settings.REVISION, origin="https://grid.example.invalid:8443",
                generation="c" * 32, tenant="north", case_limit=256, clients=[who],
                backend="postgres" if shared else "sqlite",
                database=dict(host="grid-rw.mog-north-storage.svc.cluster.local",
                              name="planning", durability="synchronous") if shared else None)


def plan(shared=False, arch="arm64"):
    return topology.Plan.create(doc(shared), API, arch, "r01")


def kind(bundle, name):
    obj, = [i for i in bundle["items"] if i["kind"] == name]
    return obj


class Portability(unittest.TestCase):
    def test_immutable_inputs_and_minimal_code(self):
        source = dict(image.application())
        self.assertTrue(set(study.SOURCES) <= source.keys())
        self.assertIn("LICENSE", source)
        for key in source:
            self.assertFalse(key.endswith((".key", ".pem", ".sql", ".tar")))
            self.assertNotIn("qualification", key)
            self.assertNotIn("transport_lab", key)
        for arch in ("arm64", "amd64"):
            self.assertEqual(set(image.wheels(arch, "sqlite")), {"h11-0.16.0"})
            wheels = image.wheels(arch, "postgres")
            self.assertEqual(len(wheels), 4)
            self.assertIn("psycopg-binary-3.3.11", wheels)
            self.assertNotIn("kafka", str(wheels))
        for arch, mode in [("x64", "sqlite"), ("arm64", "other")]:
            with self.assertRaises(ValueError):
                image.wheels(arch, mode)

    def test_security_probes_and_no_secret_values(self):
        for arch in ("arm64", "amd64"):
            for shared in (False, True):
                p = plan(shared, arch)
                obj = k.service(p, None if shared else CLASS)
                self.assertEqual(decode(encode(obj)), obj)
                raw = encode(obj)
                self.assertNotIn(b"engineer", raw)
                self.assertNotIn(b"e" * 64, raw)
                self.assertFalse(any(i["kind"] in ("Secret", "RoleBinding", "Ingress")
                                     for i in obj["items"]))
                cluster = kind(obj, "Deployment")["spec"]
                pod = cluster["template"]["spec"]
                self.assertNotIn("hostNetwork", pod)
                self.assertFalse(pod["automountServiceAccountToken"])
                self.assertEqual(pod["nodeSelector"]["kubernetes.io/arch"], arch)
                app, = pod["containers"]
                self.assertEqual(app["image"], API)
                self.assertEqual(app["imagePullPolicy"], "Never")
                self.assertEqual(app["command"], image.ENTRY)
                self.assertIn(sha(encode(doc(shared))), app["args"])
                security = app["securityContext"]
                self.assertEqual(security["capabilities"], {"drop": ["ALL"]})
                self.assertTrue(security["readOnlyRootFilesystem"] and security["runAsNonRoot"])
                self.assertFalse(security["privileged"] or security["allowPrivilegeEscalation"])
                for name, probe in [("liveness", "live"), ("startup", "live"), ("readiness", "ready")]:
                    self.assertIn(probe, app[name + "Probe"]["exec"]["command"])
                self.assertIn("drain", app["lifecycle"]["preStop"]["exec"]["command"])
                self.assertEqual(kind(obj, "Service")["spec"]["type"], "ClusterIP")
                policy, access = [i["spec"] for i in obj["items"] if i["kind"] == "NetworkPolicy"]
                self.assertEqual(policy["ingress"] + policy["egress"], [])
                self.assertEqual(len(access["ingress"]), 1)
                self.assertEqual({port["port"] for entry in access["egress"]
                                  for port in entry["ports"]}, {5432, 53} if shared else set())
                self.assertEqual(pod["volumes"][0]["secret"]["defaultMode"], 0o440)
                self.assertEqual("database.password" in str(pod["volumes"]), shared)

    def test_single_writer_and_stateless_rollout(self):
        local = k.service(plan(), CLASS)
        deploy_spec = kind(local, "Deployment")["spec"]
        self.assertEqual(deploy_spec["replicas"], 1)
        self.assertEqual(deploy_spec["strategy"], {"type": "Recreate"})
        pvcs = [i for i in local["items"] if i["kind"] == "PersistentVolumeClaim"]
        self.assertEqual({i["metadata"]["name"] for i in pvcs}, {"workspace", "copies"})
        for item in pvcs:
            self.assertEqual(item["spec"]["accessModes"], ["ReadWriteOncePod"])
            self.assertEqual(item["spec"]["storageClassName"], CLASS)
        self.assertNotIn("copies", str(deploy_spec))
        hosted = k.service(plan(True))
        deploy_spec = kind(hosted, "Deployment")["spec"]
        self.assertEqual(deploy_spec["replicas"], 2)
        self.assertNotIn("persistentVolumeClaim", str(deploy_spec))
        self.assertEqual(deploy_spec["strategy"]["rollingUpdate"], dict(maxSurge=1, maxUnavailable=0))
        self.assertEqual(kind(hosted, "PodDisruptionBudget")["spec"]["minAvailable"], 1)
        self.assertEqual(deploy_spec["template"]["spec"]["topologySpreadConstraints"][0]
                         ["whenUnsatisfiable"], "DoNotSchedule")

    def test_optional_mesh_is_opaque_and_restricted(self):
        p = plan(True)
        direct = k.service(p)
        self.assertNotIn("Gateway", str(direct))
        obj = k.service(p, revision="stable")
        self.assertEqual(kind(obj, "Namespace")["metadata"]["labels"]["istio.io/rev"], "stable")
        self.assertEqual(kind(obj, "PeerAuthentication")["spec"]["mtls"]["mode"], "STRICT")
        rule = kind(obj, "AuthorizationPolicy")["spec"]
        self.assertEqual(rule["action"], "ALLOW")
        self.assertEqual(rule["rules"][0]["from"][0]["source"]["principals"],
                         ["cluster.local/ns/mog-edge/sa/mog-ingress"])
        server, = kind(obj, "Gateway")["spec"]["servers"]
        self.assertEqual(server["tls"]["mode"], "PASSTHROUGH")
        self.assertEqual(server["port"]["number"], 8443)
        self.assertEqual(kind(obj, "DestinationRule")["spec"]["trafficPolicy"],
                         {"tls": {"mode": "ISTIO_MUTUAL"}})
        routes = kind(obj, "VirtualService")["spec"]
        self.assertNotIn("http", routes)
        self.assertEqual(routes["tls"][0]["route"][0]["destination"]["host"], p.fqdn)
        self.assertEqual(len(routes["tls"][0]["match"]), 1)
        self.assertIn("15012", str(obj))
        self.assertNotIn("15012", str(direct))

    def test_maintenance_is_detached_and_suspended(self):
        for action, copy_id, receipt in [("init", None, None), ("backup", "drill", None),
                                          ("restore", "drill", "d" * 64)]:
            job = k.maintenance(plan(), action, copy_id, receipt)
            spec = job["spec"]
            self.assertTrue(spec["suspend"])
            self.assertEqual((spec["parallelism"], spec["backoffLimit"]), (1, 0))
            pod = spec["template"]["spec"]
            self.assertNotIn("server.key", str(pod))
            app, = pod["containers"]
            self.assertNotIn("ports", app)
            self.assertIn(action, app["args"])
            if copy_id:
                self.assertEqual(app["volumeMounts"][-1]["readOnly"], action == "restore")
            self.assertEqual(spec["template"]["metadata"]["labels"]["sidecar.istio.io/inject"], "false")
            light = compose.render(plan(), action=action, copy_id=copy_id, receipt=receipt)
            self.assertEqual(set(light["services"]), {"maintenance"})
            task = light["services"]["maintenance"]
            self.assertEqual((task["network_mode"], task["restart"]), ("none", "no"))
            self.assertNotIn("ports", task)

    def test_separate_recovery_volume_independent_of_credential_slots(self):
        saved = topology.Plan.create(doc(False), API, "arm64", "r01", "restored")
        newer = topology.Plan.create(doc(False), API, "arm64", "r02", "restored")
        self.assertNotEqual(newer.credentials, saved.credentials)
        self.assertEqual(newer.workspace, saved.workspace)
        self.assertNotEqual(saved.workspace, plan().workspace)
        serving = k.service(newer, CLASS)
        pvcs = {i["metadata"]["name"] for i in serving["items"] if i["kind"] == "PersistentVolumeClaim"}
        self.assertEqual(pvcs, {"workspace-restored", "copies"})
        self.assertEqual(kind(serving, "ResourceQuota")["spec"]["hard"]["persistentvolumeclaims"], "3")
        restore = k.maintenance(saved, "restore", "drill", "a" * 64)
        for work in [restore, kind(serving, "Deployment")]:
            volumes = work["spec"]["template"]["spec"]["volumes"]
            target, = [v["persistentVolumeClaim"] for v in volumes if v["name"] == "workspace"]
            self.assertEqual(target["claimName"], "workspace-restored")
        for action in ("restore", "serve"):
            options = {} if action == "serve" else dict(copy_id="drill", receipt="a"*64)
            item = compose.render(newer, action=action, **options)
            self.assertEqual(item["volumes"]["workspace"]["name"], "mog-north-workspace-restored")
        for slot in ("", "a"*17, "copy/path", "LIVE"):
            with self.assertRaises(ValueError):
                topology.Plan.infrastructure(doc(False), "arm64", slot)
        with self.assertRaises(ValueError):
            topology.Plan.infrastructure(doc(True), "amd64", "restore")

    def test_separate_operator_prerequisites(self):
        p = plan(True)
        plan_pg = k.database(p, CLASS, PG, "snapshots-csi")
        cluster = kind(plan_pg, "Cluster")
        self.assertEqual(cluster["metadata"]["namespace"], p.db_namespace)
        spec = cluster["spec"]
        self.assertEqual(spec["instances"], 3)
        self.assertEqual(spec["imageName"], PG)
        self.assertEqual(spec["affinity"]["podAntiAffinityType"], "required")
        self.assertEqual(spec["storage"]["storageClass"], CLASS)
        self.assertFalse(spec["enableSuperuserAccess"])
        self.assertEqual(spec["managed"]["roles"][0]["name"], "mog_api")
        self.assertEqual(spec["postgresql"]["synchronous"]["dataDurability"], "required")
        self.assertFalse(spec["backup"]["volumeSnapshot"]["online"])
        self.assertNotIn("backup", kind(k.database(p, CLASS, PG), "Cluster")["spec"])
        self.assertEqual(k.snapshot(p, "drill")["spec"]["method"], "volumeSnapshot")
        self.assertEqual(kind(plan_pg, "NetworkPolicy")["spec"]["policyTypes"], ["Ingress"])

    def test_compose_separates_networks_and_storage(self):
        for arch in ("arm64", "amd64"):
            pg = "mirror.example.invalid/postgres@" + DATABASE[arch]
            with self.assertRaises(ValueError):
                compose.render(plan(True, arch), pg)
            conf = doc(True)
            conf["database"]["durability"] = "single"
            single = topology.Plan.create(conf, API, arch, "r01")
            with self.assertRaises(ValueError):
                k.service(single)
            data = compose.render(single, pg)
            api, db = data["services"]["api"], data["services"]["database"]
            self.assertEqual(api["ports"], ["127.0.0.1:8443:8443"])
            self.assertNotIn("ports", db)
            self.assertTrue(data["networks"]["storage"]["internal"])
            self.assertEqual(set(db["networks"]), {"storage"})
            self.assertEqual(db["entrypoint"], ["/usr/lib/postgresql/17/bin/postgres"])
            self.assertEqual(db["user"], "999:999")
            self.assertTrue(data["volumes"]["database"]["external"])
            for service in (api, db):
                self.assertTrue(service["read_only"])
                self.assertEqual(service["pull_policy"], "never")
                self.assertNotIn("environment", service)
            light = compose.render(plan(False, arch))
            self.assertTrue(light["volumes"]["workspace"]["external"])
            self.assertNotIn("database", light["services"])

    def test_reject_mixed_modules_and_ambiguous_names(self):
        for attempt in [lambda: topology.Plan.create(doc(False), "public:latest", "arm64", "r1"),
                        lambda: topology.Plan.create(doc(False), API, "amd64", "a/b"),
                        lambda: k.service(plan(True), CLASS), lambda: k.service(plan(), None),
                        lambda: k.service(plan(), CLASS, "not a label"),
                        lambda: k.database(plan(True), CLASS, API),
                        lambda: k.database(plan(), CLASS, PG),
                        lambda: k.maintenance(plan(), "restore", "lost"),
                        lambda: k.maintenance(plan(), "backup", "../bad"),
                        lambda: k.maintenance(plan(True), "init"),
                        lambda: k.snapshot(plan(), "test"),
                        lambda: compose.render(plan(True), PG),
                        lambda: compose.render(plan(), PG)]:
            with self.assertRaises(ValueError):
                attempt()

    def test_ambiguous_mesh_selection(self):
        with self.assertRaises(ValueError):
            list(k.infrastructure(plan(False), "local", ""))

    def test_exact_plan_and_mutations(self):
        original = k.service(plan(), CLASS, "stable")
        self.assertFalse(deploy.check(original, encode(original))["cluster_checked"])
        for change in ("replicas", "template", "policy", "mesh", "volumes"):
            altered = deepcopy(original)
            spec = kind(altered, "Deployment")["spec"]
            if change == "replicas":
                spec["replicas"] = 2
            elif change == "template":
                spec["template"]["spec"]["containers"][0]["imagePullPolicy"] = "Always"
            elif change == "policy":
                altered["items"].pop(1)
            elif change == "mesh":
                kind(altered, "PeerAuthentication")["spec"]["mtls"]["mode"] = "PERMISSIVE"
            else:
                spec["template"]["spec"]["volumes"].append({"name": "shared"})
            with self.assertRaises(ValueError):
                deploy.check(original, encode(altered))

    def test_cli_reproducible_and_refuses_extra_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            path = directory / "settings.json"
            path.write_bytes(encode(doc(False)))
            path.chmod(0o600)
            inspect = [sys.executable, "-B", "-S", "-m", "gridcore", "settings", "--bundle", str(directory)]
            info = subprocess.run(inspect, capture_output=True, check=True)
            self.assertEqual(decode(info.stdout)["settings_sha256"], sha(encode(doc(False))))
            self.assertEqual(decode(info.stdout)["stream"],
                             sha(encode(["mog.review-stream/v1", "north", "c" * 32])))
            self.assertNotIn(b"engineer", info.stdout)
            bad = subprocess.run([*inspect, "--bundle", str(directory)], capture_output=True)
            self.assertEqual((bad.returncode, bad.stdout), (2, b""))
            cmd = [sys.executable, "-B", "-S", "-m", "gridcore.deploy", "kubernetes", "--bundle",
                   str(directory), "--arch", "arm64", "--slot", "r01", "--image", API,
                   "--storage-class", CLASS]
            result = subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(decode(result.stdout), k.service(plan(), CLASS))
            check = subprocess.run([*cmd, "--check"], input=result.stdout,
                                   capture_output=True, check=True)
            self.assertTrue(decode(check.stdout)["matches"])
            self.assertFalse(decode(check.stdout)["image_checked"])
            image_args = ["--cache", str(directory), "--archive", str(path)]
            for more in (image_args, ["--check", *image_args], ["--check", *image_args[:2]],
                         ["--check", *image_args[2:]]):
                withheld = subprocess.run([*cmd, *more], input=result.stdout, capture_output=True)
                self.assertEqual((withheld.returncode, withheld.stdout), (2, b""))
                self.assertNotIn(b"engineer", withheld.stderr)
            bad = subprocess.run([*cmd, "--arch=amd64"], capture_output=True)
            self.assertEqual((bad.returncode, bad.stdout), (2, b""))
