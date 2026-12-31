"""Export checks retain signatures and recompute results without consuming private API snapshots."""
from datetime import timedelta
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lfe import approval, attestation, combine, evidence, kubernetes, study, trust
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import fixed, observations, policy_lists, projected
from tests.test_lfe_approval import SIGNATURE, POLICY, START, key
from tests.test_lfe_compatibility import other_platform
from tests.test_lfe_observed import NAMES, REGISTRY, capture


class AttestationTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        for owner, name, value in [(approval.bundle, "verify", {"release_sha256": "c" * 64}),
                                   (approval, "current", START), (approval, "signature", None)]:
            changed = patch.object(owner, name, return_value=value)
            setattr(self, name, changed.start())
            self.addCleanup(changed.stop)
        self.parent = study.template(NAMES, alternate=True)
        self.trust = dict(POLICY, revision="mog.lfe-trust/v2", collect=key(3))
        self.path = self.root / "trusted"
        self.path.write_bytes(encode(self.trust))

    def export(self, doc, subdir, nodes=None):
        folder = self.root / subdir
        folder.mkdir()
        for role in approval.COLLECTION_ROLES:
            (folder / (role + ".sig")).write_bytes(SIGNATURE)
        names = doc["projects"]
        installed, access = policy_lists(names, REGISTRY, study=doc)
        with patch("tests.test_lfe_observed.NAMES", names):
            raw = capture(doc)
        sigs = {k: folder / (k + ".sig") for k in approval.ROLES}
        rows = observations(doc)
        statement = approval.collection(names, REGISTRY, self.root, self.path, sigs, installed, access,
                                        raw, rows, configmaps=projected(names, REGISTRY, study=doc),
                                        study=doc, nodes=nodes)
        (folder / "collection.json").write_bytes(encode(statement) + b"\n")
        (folder / "records").write_bytes(b"".join(encode(row) + b"\n" for row in rows))
        (folder / "study").write_bytes(encode(doc))
        return statement, folder

    def cli(self, folder, *extra):
        options = ["verify-export", "--registry", REGISTRY, "--directory", str(self.root),
                   "--study", str(folder / "study"), "--trust", str(self.path),
                   "--statement", str(folder / "collection.json")]
        for role in approval.COLLECTION_ROLES:
            options.extend(["--" + role + "-signature", str(folder / (role + ".sig"))])
        return run(arguments().parse_args([*options, *extra]), io.BytesIO((folder / "records").read_bytes()))

    def test_enqueue_verifies_before_opening_and_keeps_evidence_separate(self):
        from lfe import events

        statement, folder = self.export(self.parent, "remote")
        database = self.root / "private.db"
        self.signature.side_effect = [None, None, ValueError("refused-collector")]
        with self.assertRaisesRegex(ValueError, "refused-collector"):
            self.cli(folder, "--enqueue", str(database))
        self.assertFalse(database.exists())
        self.signature.side_effect = None
        before = self.cli(folder)
        accepted = self.cli(folder, "--enqueue", str(database))
        key = statement["comparison_sha256"]
        self.assertEqual(accepted.pop("outbox"), {"inserted": True, "event_id": key})
        self.assertEqual(before, accepted)
        self.assertFalse(self.cli(folder, "--enqueue", str(database))["outbox"]["inserted"])
        with events.local(database, existing=True) as journal:
            payload = journal.lookup(key)
            self.assertEqual(journal.pending(), [(key, payload)])
            self.assertEqual(payload, events.pack(self.parent["projects"], observations(self.parent),
                                                  study=self.parent)[1])
            self.assertNotIn(statement["snapshot_sha256"].encode(), payload)
            self.assertNotIn(self.trust["collect"].encode(), payload)

    def test_node_bound_exports_check_the_approved_set_without_disclosing_it(self):
        from lfe import preflight
        from tests.test_lfe_preflight import capture as node_list

        nodes = node_list()
        nodes["items"][0]["metadata"]["name"] = "private-name"
        fit = preflight.check(self.parent["projects"], REGISTRY, nodes, study=self.parent)
        self.trust.update(revision=approval.NODE_POLICY, node_set_sha256=fit["node_set_sha256"])
        self.path.write_bytes(encode(self.trust))
        statement, folder = self.export(self.parent, "nodes", nodes=nodes)
        checked = self.cli(folder)
        self.assertEqual(checked["statement_sha256"], sha(encode(statement) + b"\n"))
        self.assertFalse(checked["raw_cluster_captures_checked"])
        self.assertNotIn(b"private-name", encode(statement))
        self.assertEqual(statement["nodes_sha256"], fit["nodes_sha256"])
        for changed, message in ((dict(statement, nodes_sha256=None), "collection-digests"),
                                 (dict(statement, node_set_sha256="7" * 64), "collection-statement-mismatch")):
            (folder / "collection.json").write_bytes(encode(changed) + b"\n")
            with self.assertRaisesRegex(ValueError, message):
                self.cli(folder)

    def test_no_private_captures_needed_or_reported(self):
        request, folder = self.export(self.parent, "first")
        self.signature.reset_mock()
        answer = self.cli(folder)
        self.assertEqual(answer["statement_sha256"], sha(encode(request) + b"\n"))
        self.assertEqual(answer["comparison_sha256"], request["comparison_sha256"])
        self.assertEqual(answer["verified_roles"], ["build", "review", "collect"])
        self.assertEqual([call.args[0] for call in self.signature.call_args_list], answer["verified_roles"])
        self.signature.assert_called_with("collect", self.trust["collect"], encode(request) + b"\n", SIGNATURE)
        self.assertFalse(answer["raw_cluster_captures_checked"])
        self.assertFalse(answer["operational_authority"])
        for text in ("private-name", "ssh-ed25519", "registry.invalid", *attestation.CAPTURES):
            self.assertNotIn(text, str(answer))

    def test_unknown_claims_and_wrong_scope_are_rejected(self):
        request, folder = self.export(self.parent, "first")
        dest = folder / "collection.json"
        for name in request:
            wrong = "bad" if name in attestation.CAPTURES else "f" * 64
            dest.write_bytes(encode(dict(request, **{name: wrong})) + b"\n")
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.cli(folder)
        for data in (encode(request), encode(request) + b"\n\n",
                     encode(dict(request, extra="unexpected")) + b"\n", b"[]", b"{}"):
            dest.write_bytes(data)
            with self.assertRaises(ValueError):
                self.cli(folder)
        dest.write_bytes(encode(request) + b"\n")
        (folder / "records").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "missing-observation"):
            self.cli(folder)
        self.path.write_bytes(encode(POLICY))
        with self.assertRaisesRegex(ValueError, "collector-policy-required"):
            self.cli(folder)

    def test_expiry_and_collector_refusal_are_enforced(self):
        _, folder = self.export(self.parent, "first")
        self.signature.side_effect = [None, None, ValueError("signature-refused-collect")]
        with self.assertRaisesRegex(ValueError, "signature-refused-collect"):
            self.cli(folder)
        self.signature.side_effect = None
        self.current.side_effect = [START, START + timedelta(days=2)]
        with self.assertRaisesRegex(ValueError, "outside-trust-window"):
            self.cli(folder)

    def platform_exports(self, doc, *, stores=False):
        # Each CPU gets its own plan, role files and collection statement.
        args = ["parity"]
        if doc:
            (self.root / "study").write_bytes(encode(doc))
            args += ["--study", str(self.root / "study")]
        else:
            args.extend(NAMES)
        arm = observations(doc) if doc else fixed(NAMES)
        proofs = []
        for arch, rows in (("arm64", arm), ("amd64", other_platform(arm, doc))):
            folder = self.root / arch
            folder.mkdir(mode=0o700)
            policy = dict(self.trust, architecture=arch, target="test-" + arch)
            path = folder / "policy"
            path.write_bytes(encode(policy))
            for role in approval.COLLECTION_ROLES:
                (folder / (role + ".sig")).write_bytes(SIGNATURE)
            sigs = {k: folder / (k + ".sig") for k in approval.ROLES}
            decision = approval.review(NAMES, REGISTRY, folder, path, arch=arch, study=doc, signatures=sigs)
            controls = dict.fromkeys(attestation.CAPTURES, "b" * 64)
            plan = kubernetes.render(NAMES, REGISTRY, arch=arch, study=doc)
            report = evidence.compose(NAMES, rows, study=doc)
            facts = dict(jobs=len(NAMES), snapshot_sha256="a" * 64, plan_sha256=sha(encode(plan)),
                         comparison_sha256=report["comparison_sha256"])
            claim = approval.collection_statement(policy, decision, controls, facts)
            (folder / "collection.json").write_bytes(encode(claim) + b"\n")
            (folder / "records").write_bytes(b"".join(encode(row) + b"\n" for row in reversed(rows)))
            args += ["--" + arch, str(folder / "records")]
            if stores:
                trust.manage("init", folder / "trust.db", source=path)
                path = folder / "trust.db"
            proofs.append(["--store-proof" if stores else "--proof", str(folder), str(path), str(folder)])
        self.signature.reset_mock()
        return args, proofs

    def test_signed_parity_checks_both_complete_exports_in_either_order(self):
        args, (arm, amd) = self.platform_exports(self.parent)
        parser = arguments()
        result = run(parser.parse_args(args + amd + arm), io.BytesIO())
        self.assertEqual(self.signature.call_count, 6)
        self.assertEqual(result["verification"], "signed-exports-and-values-match")
        self.assertFalse(result["operational_authority"] or result["authenticated"])
        self.assertFalse(result["raw_cluster_captures_checked"])
        self.assertEqual(result, run(parser.parse_args(args + arm + amd), io.BytesIO()))
        for arch in ("arm64", "amd64"):
            item = result["exports"][arch]
            self.assertEqual(item["comparison_sha256"], result["comparisons"][arch])
            self.assertEqual(item["statement_sha256"], sha((self.root / arch / "collection.json").read_bytes()))
        plain = run(parser.parse_args(args), io.BytesIO())
        self.assertNotIn("exports", plain)
        self.assertEqual(plain["results_sha256"], result["results_sha256"])
        for bad in (arm, arm + arm, amd + arm + amd, arm + amd[:-1] + [arm[-1]]):
            with self.assertRaises(ValueError):
                run(parser.parse_args(args + bad), io.BytesIO())

    def test_fixed_parity_uses_active_stores_only(self):
        args, (arm, amd) = self.platform_exports(None, stores=True)
        parser = arguments()
        self.assertEqual(len(run(parser.parse_args(args + arm + amd), io.BytesIO())["exports"]), 2)
        with self.assertRaisesRegex(ValueError, "one-proof-per-platform"):
            run(parser.parse_args(args + arm), io.BytesIO())
        path = Path(amd[2])
        previous = trust.manage("history", path)["head"]
        trust.manage("withdraw", path, previous=previous)
        with self.assertRaisesRegex(ValueError, "trust-withdrawn"):
            run(parser.parse_args(args + arm + amd), io.BytesIO())

    def test_parity_rechecks_the_first_window_after_both_exports(self):
        args, (arm, amd) = self.platform_exports(self.parent)
        self.current.side_effect = [START] * 4 + [START + timedelta(days=2)]
        with self.assertRaisesRegex(ValueError, "outside-trust-window"):
            run(arguments().parse_args(args + arm + amd), io.BytesIO())

    def test_shared_exports_require_a_signature_set_for_each_original(self):
        parent = self.root / "parent"
        parent.write_bytes(encode(self.parent))
        shared = [NAMES[0]]
        pairs, proofs = [], []
        for i, doc in enumerate([self.parent, combine.subset(self.parent, shared)]):
            _, folder = self.export(doc, str(i))
            pairs.append((folder / "study", folder / "records"))
            proofs.append((self.root, self.path, folder))
        self.signature.reset_mock()
        output = combine.render(pairs, "json", expect=parent, proofs=proofs, shared=shared)
        self.assertEqual(self.signature.call_count, 6)
        self.assertTrue(all("signed_collection_sha256" in x for x in output["sources"].values()))
        self.assertFalse(output["authenticated"])
        for invalid in (proofs[:1], proofs[::-1], proofs[:1] * 2):
            with self.assertRaises(ValueError):
                combine.render(pairs, "study", expect=parent, proofs=invalid, shared=shared)

    def test_split_studies_require_all_proofs_in_input_order_and_the_expected_parent(self):
        pairs, proofs = [], []
        parent = self.root / "expected"
        parent.write_bytes(encode(self.parent))
        for k in NAMES:
            _, folder = self.export(combine.subset(self.parent, [k]), k)
            pairs.append((folder / "study", folder / "records"))
            proofs.append((self.root, self.path, folder))
        options = ["combine", "--expect", str(parent)]
        for pair, proof in zip(pairs, proofs):
            options.extend(["--input", *map(str, pair), "--proof", *map(str, proof)])
        result = run(arguments().parse_args(options), io.BytesIO())
        self.assertEqual(sha(encode(self.parent)), result["proposed_study_sha256"])
        self.assertFalse(result["authenticated"])
        self.assertFalse(result["raw_cluster_captures_checked"])
        self.assertEqual(result["verification"], "signed-exports-and-parent-match")
        self.assertTrue(all("signed_collection_sha256" in value for value in result["sources"].values()))
        digest = result.pop("combination_sha256")
        self.assertEqual(digest, sha(encode(result)))
        markdown = combine.render(pairs, "markdown", expect=parent, proofs=proofs)
        self.assertIn(digest, markdown)
        self.assertEqual(markdown.count("Signed collection SHA-256"), 2)
        for order in (proofs[:1], proofs[::-1], proofs + proofs):
            with self.assertRaises(ValueError):
                combine.render(pairs, "json", expect=parent, proofs=order)
        with self.assertRaisesRegex(ValueError, "expected-study-required"):
            combine.render(pairs, "study", proofs=proofs)


if __name__ == "__main__":
    unittest.main()
