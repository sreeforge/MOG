"""The collector must be provisioned before the two release signatures are made."""
from copy import deepcopy
from datetime import timedelta
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lfe import approval, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import observations, policy_lists, projected
from tests.test_lfe_approval import POLICY, SIGNATURE, START, key
from tests.test_lfe_observed import NAMES, REGISTRY, capture


class CollectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.policy = dict(POLICY, revision="mog.lfe-trust/v2", collect=key(3))
        self.doc = study.template(NAMES, alternate=True)
        self.receipts = observations(self.doc)
        self.guards, self.access = policy_lists(NAMES, REGISTRY, study=self.doc)
        self.snapshot = capture(self.doc)
        self.maps = projected(NAMES, REGISTRY, study=self.doc)
        self.options = ["--registry", REGISTRY, "--directory", str(self.root / "bundle")]
        for option, obj in (("study", self.doc), ("trust", self.policy), ("guards", self.guards),
                            ("access", self.access), ("snapshot", self.snapshot), ("configmaps", self.maps)):
            dest = self.root / option
            dest.write_bytes(encode(obj))
            self.options.extend(["--" + option, str(dest)])
        for role in approval.COLLECTION_ROLES:
            sig = self.root / role
            sig.write_bytes(SIGNATURE)
            if role != "collect":
                self.options.extend(["--" + role + "-signature", str(sig)])
        for owner, name, value in [(approval.bundle, "verify", {"release_sha256": "a"*64}),
                                   (approval, "current", START), (approval, "signature", None)]:
            change = patch.object(owner, name, return_value=value)
            setattr(self, name, change.start())
            self.addCleanup(change.stop)

    def cli(self, *, verify=False, enqueue=None):
        argv = ["collection-request", *self.options]
        if verify:
            argv[0] = "verify-collection"
            argv.extend(["--collect-signature", str(self.root / "collect")])
        if enqueue is not None:
            argv.extend(["--enqueue", str(enqueue)])
        stream = io.BytesIO(b"".join(encode(r) + b"\n" for r in self.receipts))
        return run(arguments().parse_args(argv), stream)

    def test_store_only_verified_collection(self):
        database = self.root / "events.db"
        self.signature.side_effect = [None, None, ValueError("bad-collector")]
        with self.assertRaisesRegex(ValueError, "bad-collector"):
            self.cli(verify=True, enqueue=database)
        self.assertFalse(database.exists())
        self.signature.side_effect = None
        report = self.cli(verify=True, enqueue=database)
        key = report["request"]["comparison_sha256"]
        self.assertEqual(report["outbox"], dict(event_id=key, inserted=True))
        self.assertFalse(self.cli(verify=True, enqueue=database)["outbox"]["inserted"])

    def test_node_membership_binds_both_release_and_final_collection(self):
        from lfe import preflight
        from tests.test_lfe_approval import before
        from tests.test_lfe_preflight import capture as node_list

        nodes = node_list()
        node = nodes["items"][0]
        node["metadata"]["name"] = "private-name"
        fingerprint = preflight.check(NAMES, REGISTRY, nodes, study=self.doc)["node_set_sha256"]
        policy = dict(self.policy, revision=approval.NODE_POLICY, node_set_sha256=fingerprint)
        path = self.root / "nodes"
        path.write_bytes(encode(nodes))
        original = self.cli()["approval_sha256"]
        self.options += ["--nodes", str(path)]
        with self.assertRaisesRegex(ValueError, "node-policy-required"):
            self.cli()
        (self.root / "trust").write_bytes(encode(policy))
        signed = self.cli(verify=True)
        claim = signed["request"]
        self.assertEqual(claim["nodes_sha256"], sha(encode(nodes)))
        self.assertEqual(claim["node_set_sha256"], fingerprint)
        self.assertNotEqual(claim["approval_sha256"], original)
        self.assertNotIn(b"private-name", encode(signed))
        self.assertNotIn(b"unique-node", encode(signed))
        node["metadata"]["resourceVersion"] = "19"
        path.write_bytes(encode(nodes))
        latest = self.cli()
        self.assertNotEqual(claim["nodes_sha256"], latest["nodes_sha256"])
        self.assertEqual(claim["approval_sha256"], latest["approval_sha256"])

        snap = self.root / "snapshot"
        first = before(self.doc, 1)
        snap.write_bytes(encode(first))
        argv = ["next-job", *self.options, "--job", NAMES[1]]

        def advance():
            return run(arguments().parse_args(argv), io.BytesIO(encode(self.receipts[0]) + b"\n"))

        self.assertEqual(advance()[-1]["value"], False)
        node["metadata"]["uid"] = "replacement"
        path.write_bytes(encode(nodes))
        with self.assertRaisesRegex(ValueError, "node-set-mismatch"):
            advance()
        node["metadata"]["uid"] = "unique-node"
        path.write_bytes(encode(nodes))
        next(x for x in first["items"] if x["kind"] == "Pod")["spec"]["nodeName"] = "different"
        snap.write_bytes(encode(first))
        with self.assertRaisesRegex(ValueError, "unapproved-node"):
            advance()
        snap.write_bytes(encode(self.snapshot))
        node["spec"]["unschedulable"] = True
        path.write_bytes(encode(nodes))
        with self.assertRaisesRegex(ValueError, "node-unavailable"):
            self.cli()
        self.options = self.options[:-2]
        with self.assertRaisesRegex(ValueError, "nodes-required"):
            self.cli()

    def test_node_set_is_required_only_for_the_bound_policy(self):
        bound = dict(self.policy, revision=approval.NODE_POLICY)
        for malformed in (bound, dict(bound, node_set_sha256="0" * 63), dict(bound, node_set_sha256=True),
                          dict(self.policy, node_set_sha256="1" * 64)):
            with self.assertRaises(ValueError):
                approval.validate(malformed, REGISTRY, "arm64")

    def test_collector_is_distinct_and_part_of_the_approved_policy(self):
        for wrong in (dict(POLICY, collect=key(3)), dict(POLICY, revision="mog.lfe-trust/v2"),
                      dict(self.policy, collect=POLICY["review"]), dict(self.policy, collect=POLICY["build"]),
                      dict(self.policy, collect="other"), dict(self.policy, revision="other")):
            with self.assertRaises(ValueError):
                approval.validate(wrong, REGISTRY, "arm64")
        (self.root / "trust").write_bytes(encode(POLICY))
        with self.assertRaisesRegex(ValueError, "collector-policy-required"):
            self.cli()
        (self.root / "trust").write_bytes(encode(self.policy))
        digest = self.cli()["approval_sha256"]
        (self.root / "trust").write_bytes(encode(dict(self.policy, collect=key(4))))
        self.assertNotEqual(digest, self.cli()["approval_sha256"])

    def test_binds_plan_guards_access_run_and_approval_without_raw_cluster_data(self):
        statement = self.cli()
        self.assertEqual(statement["snapshot_sha256"], sha(encode(self.snapshot)))
        self.assertEqual(statement["access_sha256"], sha(encode(self.access)))
        self.assertEqual(statement["configmaps_sha256"], sha(encode(self.maps)))
        self.assertEqual(statement["guards_sha256"], sha(encode(self.guards)))
        self.assertNotIn(b"private-name", encode(statement))
        self.assertNotIn(b"ssh-ed25519", encode(statement))
        self.assertEqual([call.args[0] for call in self.signature.call_args_list], ["build", "review"])
        self.receipts.reverse()
        result = self.cli(verify=True)
        message = encode(statement) + b"\n"
        self.signature.assert_called_with("collect", key(3), message, SIGNATURE)
        self.assertEqual(result["statement_sha256"], sha(message))
        self.assertEqual(result["request"], statement)
        self.assertEqual(result["verified_roles"], ["build", "review", "collect"])
        self.assertIs(result["operational_authority"], False)
        self.assertNotEqual(approval.namespace("review"), approval.namespace("collect"))
        self.snapshot["items"][1]["spec"]["nodeName"] = "another-node"
        (self.root / "snapshot").write_bytes(encode(self.snapshot))
        self.assertNotEqual(self.cli()["snapshot_sha256"], statement["snapshot_sha256"])

    def test_never_sign_an_incomplete_or_drifted_capture(self):
        original = self.receipts
        self.receipts = original[1:]
        with self.assertRaises(ValueError):
            self.cli(verify=True)
        self.receipts = original
        for name, data in (("guards", self.guards), ("access", self.access), ("snapshot", self.snapshot), ("configmaps", self.maps)):
            invalid = deepcopy(data)
            invalid["items"].pop()
            (self.root / name).write_bytes(encode(invalid))
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.cli(verify=True)
            (self.root / name).write_bytes(encode(data))
        self.assertFalse(any(call.args[0] == "collect" for call in self.signature.call_args_list))

    def test_refuse_an_invalid_signature_or_expiry_during_review(self):
        self.signature.side_effect = [None, None, ValueError("signature-refused-collect")]
        with self.assertRaisesRegex(ValueError, "signature-refused-collect"):
            self.cli(verify=True)
        self.signature.side_effect = None
        self.current.side_effect = [START, START + timedelta(days=2)]
        with self.assertRaisesRegex(ValueError, "outside-trust-window"):
            self.cli(verify=True)

    def test_collector_rechecks_the_projected_inputs(self):
        self.maps["items"][0]["data"]["task.json"] += " "
        for value in (None, self.maps):
            (self.root / "configmaps").write_bytes(encode(value))
            with self.assertRaises(ValueError):
                self.cli(verify=True)


if __name__ == "__main__":
    unittest.main()
