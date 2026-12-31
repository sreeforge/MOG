"""Offline policy and review checks. No test contains private keys or contacts a cluster."""
from base64 import b64encode
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
from subprocess import TimeoutExpired
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lfe import approval, observed, study
from lfe.__main__ import arguments, run
from lfe.catalog import encode, sha
from tests.lfe_fixtures import fixed, observations
from tests.test_lfe_observed import capture, NAMES, REGISTRY


def key(seed):
    return "ssh-ed25519 " + b64encode(approval.OPENSSH + bytes([seed]) * 32).decode("ascii")


POLICY = dict(revision="mog.lfe-trust/v1", target="synthetic-lab", generation=3, registry=REGISTRY,
              architecture="arm64", valid_from="2026-01-01T00:00:00Z", valid_until="2026-01-03T00:00:00Z",
              build=key(1), review=key(2))
SIGNATURE = b"-----BEGIN SSH SIGNATURE-----\nfixture\n-----END SSH SIGNATURE-----\n"
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def before(doc=None, count=0):
    result = capture(doc)
    rows = []
    for i in range(len(NAMES)):
        job, pod = result["items"][i*2:i*2+2]
        if i < count:
            rows.extend([job, pod])
            continue
        rows.append(job)
        job["metadata"].update(resourceVersion=str(i+12), generation=1)
        job["spec"]["suspend"] = True
        job["status"] = dict(conditions=[{"type": "Suspended", "status": "True"}])
    result["items"] = rows
    return result


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve()
        self.trust = self.path / "trust.json"
        self.trust.write_bytes(encode(POLICY))
        self.signatures = {}
        for role in approval.ROLES:
            sig = self.path / (role + ".sig")
            sig.write_bytes(SIGNATURE)
            self.signatures[role] = sig

    def test_closed_two_role_policy(self):
        self.assertEqual(approval.validate(POLICY, REGISTRY, "arm64"), (START, START + timedelta(days=2)))
        for change in ({"generation": True}, {"generation": 0}, {"generation": 1.0}, {"extra": 1},
                       {"target": "../dir"}, {"registry": "other.invalid/repo"}, {"architecture": "amd64"},
                       {"review": key(1)}, {"review": key(2) + " comment"}, {"build": "*"},
                       {"review": "ssh-ed25519 " + "A" * 68}, {"review": key(2) + "\n"},
                       {"build": key(1) + "\nnext"}, {"valid_from": "2026-01-01"},
                       {"valid_from": "2026-02-30T00:00:00Z"}, {"valid_until": POLICY["valid_from"]},
                       {"valid_until": "2026-01-08T00:00:01Z"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                approval.validate(dict(POLICY, **change), REGISTRY, "arm64")

    def test_role_specific_arguments_and_bounded_signature_input(self):
        def verifier(args, **kwargs):
            role = args[args.index("-I") + 1]
            self.assertEqual(args[0:3], [Path("/usr/bin/ssh-keygen"), "-Y", "verify"])
            self.assertEqual(args[args.index("-n") + 1], approval.namespace(role))
            self.assertEqual(args[args.index("-f") + 1].read_text(), role + " " + POLICY[role] + "\n")
            self.assertEqual(args[args.index("-s") + 1].read_bytes(), SIGNATURE)
            self.assertEqual(kwargs["input"], b"message\n")
            self.assertEqual(set(kwargs["env"]), {"HOME", "PATH", "LC_ALL"})
            self.assertNotIn("shell", kwargs)
            return SimpleNamespace(returncode=int(role == "review"))

        with patch.object(approval, "TOOL", self.path / "verifier") as binary:
            with self.assertRaises(OSError):
                approval.signature("build", key(1), b"message\n", SIGNATURE)
            self.assertFalse(binary.exists())
        stat = Path.stat

        def metadata(path, **kwargs):
            if path == approval.TOOL:
                return SimpleNamespace(st_mode=0o100755, st_uid=0)
            return stat(path, **kwargs)

        with patch("lfe.approval.subprocess.run", side_effect=verifier) as call, \
                patch.object(Path, "stat", metadata):
            approval.signature("build", key(1), b"message\n", SIGNATURE)
            with self.assertRaisesRegex(ValueError, "signature-refused-review"):
                approval.signature("review", key(2), b"message\n", SIGNATURE)
            call.side_effect = TimeoutExpired("timeout", 10)
            with self.assertRaisesRegex(ValueError, "verification-timeout"):
                approval.signature("build", key(1), b"message\n", SIGNATURE)
            call.reset_mock()
            for value in (b"", SIGNATURE * 2, b"other", SIGNATURE + b"x"):
                with self.assertRaises(ValueError):
                    approval.signature("build", key(1), b"message\n", value)
            call.assert_not_called()
        self.trust.write_bytes(b" " * (approval.MAX_FILE + 1))
        with self.assertRaises(ValueError):
            approval.read_small(self.trust)

    def test_canonical_request_approval_and_hand_off(self):
        parser = arguments()
        snapshot = self.path / "current.json"
        snapshot.write_bytes(encode(before()))
        base = [*NAMES, "--registry", REGISTRY, "--directory", str(self.path), "--trust", str(self.trust)]
        signed = ["--build-signature", str(self.signatures["build"]),
                  "--review-signature", str(self.signatures["review"])]

        def execute(action, *args):
            return run(parser.parse_args([action, *base, *args]), io.BytesIO())

        with patch("lfe.approval.bundle.verify", return_value=dict(release_sha256="1" * 64)) as bundle, \
                patch("lfe.approval.current", return_value=START) as now, \
                patch("lfe.approval.signature") as sign:
            request = execute("approval-request")
            self.assertEqual(request["trust_sha256"], sha(encode(POLICY)))
            self.assertEqual(request["release_sha256"], "1" * 64)
            self.assertFalse(request["operational_authority"])
            sign.assert_not_called()
            msg = encode(request) + b"\n"
            verified = execute("verify-approval", *signed)
            self.assertEqual(verified["statement_sha256"], sha(msg))
            self.assertEqual(verified["verified_roles"], ["build", "review"])
            self.assertEqual([c.args for c in sign.call_args_list],
                             [(role, POLICY[role], msg, SIGNATURE) for role in approval.ROLES])
            from tests.lfe_fixtures import policy_lists, projected

            guards, access = policy_lists(NAMES, REGISTRY)
            (self.path / "guards").write_bytes(encode(guards))
            (self.path / "access").write_bytes(encode(access))
            (self.path / "configs").write_bytes(encode(projected(NAMES, REGISTRY)))
            step = [*signed, "--configmaps", str(self.path / "configs"), "--job", NAMES[0], "--snapshot", str(snapshot),
                    "--guards", str(self.path / "guards"), "--access", str(self.path / "access")]
            self.assertEqual(execute("next-job", *step),
                             observed.resume_patch(NAMES, REGISTRY, before(), [], NAMES[0]))
            with self.assertRaisesRegex(ValueError, "serial-review-only"):
                execute("next-job", *step, "--parallelism", "2")
            for invalid in (None, projected([NAMES[0]], REGISTRY)):
                (self.path / "configs").write_bytes(encode(invalid))
                with self.assertRaises(ValueError):
                    execute("next-job", *step)
            (self.path / "configs").write_bytes(encode(projected(NAMES, REGISTRY)))
            for at in (START - timedelta(seconds=1), START + timedelta(days=2)):
                now.return_value = at
                with self.assertRaisesRegex(ValueError, "outside-trust-window"):
                    execute("next-job", *step)
            with self.assertRaisesRegex(ValueError, "trust-expired"):
                execute("approval-request")
            now.return_value = START
            sign.side_effect = ValueError("unapproved")
            with self.assertRaisesRegex(ValueError, "unapproved"):
                execute("next-job", *step)
            sign.reset_mock()
            bundle.side_effect = ValueError("mismatch")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                execute("next-job", *step)
            sign.assert_not_called()


class ReleaseStepTests(unittest.TestCase):
    def test_json_patch_tests_identity_state_and_version_at_every_step(self):
        for doc in (None, study.template(NAMES, alternate=True)):
            records = observations(doc) if doc is not None else fixed(NAMES)
            for i, key in enumerate(NAMES):
                snapshot = before(doc, i)
                original = deepcopy(snapshot)
                change = observed.resume_patch(NAMES, REGISTRY, snapshot, records[:i], key, study=doc)
                self.assertEqual(snapshot, original)
                self.assertEqual(change[-1], dict(op="replace", path="/spec/suspend", value=False))
                self.assertTrue(all(item["op"] == "test" for item in change[:-1]))
                expected = {"/metadata/" + k: snapshot["items"][i*2]["metadata"][k]
                            for k in ("name", "namespace", "uid", "resourceVersion", "generation")}
                expected["/spec/suspend"] = True
                self.assertEqual({r["path"]: r["value"] for r in change[:-1]}, expected)
                self.assertNotIn(b"private-example", encode(change))

    def test_no_progress_past_failed_missing_or_modified_work(self):
        doc = study.template(NAMES)
        rows = observations(doc)
        step = NAMES[1]
        valid = before(doc, 1)
        for records in ([], rows, rows[1:], [dict(rows[0], architecture="amd64")], fixed(NAMES[:1])):
            with self.assertRaises(ValueError):
                observed.resume_patch(NAMES, REGISTRY, valid, records, step, study=doc)
        for bad in (before(doc), capture(doc), None, {}, dict(valid, items=valid["items"][:-1])):
            with self.assertRaises(ValueError):
                observed.resume_patch(NAMES, REGISTRY, bad, rows[:1], step, study=doc)
        for i, field, value in [
            (0, "status", {"failed": 1}), (1, "status", {"phase": "Running"}),
            (2, "status", {"startTime": "earlier"}), (2, "status", {"failed": 1}),
            (2, "status", {"conditions": [{"type": "Complete", "status": "True"}]}),
            (2, "metadata.generation", 2), (2, "metadata.resourceVersion", ""),
            (2, "metadata.resourceVersion", "not a version"), (2, "spec.suspend", False),
            (2, "spec.manualSelector", True), (2, "spec.selector", {}),
            (2, "spec.template.spec.nodeName", "unexpected"), (2, "spec.ttlSecondsAfterFinished", 1),
        ]:
            changed = deepcopy(valid)
            obj = changed["items"][i]
            *keys, last = field.split(".")
            for key in keys:
                obj = obj[key]
            obj[last] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                observed.resume_patch(NAMES, REGISTRY, changed, rows[:1], step, study=doc)


if __name__ == "__main__":
    unittest.main()
