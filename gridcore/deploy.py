"""Render a plan or check an exact match on stdin. No credentials in output. No apply."""
import argparse
from copy import deepcopy
import sys

from contingency.deploy import pinned_digest
from lfe.catalog import PYTHON, decode, encode, require, sha
from . import compose, inventory, kubernetes as kube, settings, sizing
from .topology import Plan

LIMIT = 128 * 1024
ACTIONS = ("init", "backup", "restore")
PROFILE = "mog.service-profile/v1"


def parser():
    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    kinds = root.add_subparsers(dest="module", required=True)
    for name in ("base", "kubernetes", "maintenance", "database", "snapshot", "compose", "self-check"):
        p = kinds.add_parser(name, allow_abbrev=False)
        mode = p.add_mutually_exclusive_group()
        mode.add_argument("--check", action="store_true")
        if name in ("kubernetes", "compose"):
            p.add_argument("--profile", action="store_true",
                           help="emit a private comparison profile after --check of a serving plan")
        if name in ("kubernetes", "database"):
            mode.add_argument("--observe", action="store_true", help="compare a saved List on stdin")
            p.add_argument("--csi-driver")
        if name == "kubernetes":
            p.add_argument("--proxy-image")
        p.add_argument("--bundle", required=True)
        p.add_argument("--arch", required=True, choices=tuple(PYTHON))
        if name in ("kubernetes", "maintenance", "compose", "base"):
            p.add_argument("--volume-slot", help="SQLite workspace suffix, independent of credential rotation")
        if name == "self-check":
            p.add_argument("--code", required=True)
            mode.add_argument("--observe", action="store_true", help="review a saved Job run on stdin")
            p.add_argument("--observed-at", help="independently supplied UTC review time")
        if name in ("kubernetes", "maintenance", "compose", "self-check"):
            p.add_argument("--image", required=True)
            p.add_argument("--cache", help="pair with --archive for a serving image comparison")
            p.add_argument("--archive", help="rebuild the MOG image during --check or --observe")
            if name != "self-check":
                p.add_argument("--slot", required=True)
        if name in ("kubernetes", "base"):
            p.add_argument("--mesh-revision")
        if name in ("kubernetes", "base", "database"):
            p.add_argument("--storage-class", required=name == "database")
        if name == "database":
            p.add_argument("--snapshot-class")
            p.add_argument("--observed-at", help="independent UTC capture instant, required for observation")
            p.add_argument("--copy-id", help="also check one completed snapshot at observation")
        if name in ("compose", "database"):
            p.add_argument("--database-image", required=name == "database")
        if name in ("maintenance", "compose"):
            if name == "compose":
                p.add_argument("--action", choices=("serve", *ACTIONS), default="serve")
            else:
                p.add_argument("--action", choices=ACTIONS, required=True)
            p.add_argument("--receipt")
        if name in ("maintenance", "compose", "snapshot"):
            p.add_argument("--copy-id", required=name == "snapshot")
    return root


def render(opts, doc=None):
    if doc is None:
        doc = settings.read(opts.bundle)
    if opts.module == "self-check":
        return kube.self_check(Plan.infrastructure(doc, opts.arch), opts.image, opts.code)
    if hasattr(opts, "image"):
        plan = Plan.create(doc, opts.image, opts.arch, opts.slot, opts.volume_slot)
    else:
        plan = Plan.infrastructure(doc, opts.arch, getattr(opts, "volume_slot", None))
    if opts.module == "database":
        return kube.database(plan, opts.storage_class, opts.database_image, opts.snapshot_class)
    if opts.module == "snapshot":
        return kube.snapshot(plan, opts.copy_id)
    if opts.module == "maintenance":
        return kube.maintenance(plan, opts.action, opts.copy_id, opts.receipt)
    if opts.module == "compose":
        return compose.render(plan, opts.database_image, action=opts.action,
                              copy_id=opts.copy_id, receipt=opts.receipt)
    if opts.module == "base":
        return kube.bundle(kube.infrastructure(plan, opts.storage_class, opts.mesh_revision))
    require(opts.module == "kubernetes", "module")
    return kube.service(plan, opts.storage_class, opts.mesh_revision)


def check(expected, raw):
    require(encode(decode(raw, LIMIT)) == encode(expected), "different-plan")
    return dict(revision="mog.private-plan-check/v1", plan_sha256=sha(encode(expected)),
                matches=True, cluster_checked=False, image_checked=False, authenticated=False,
                operational_authority=False)


def profile(opts, doc, expected, checked):
    """Only the API image may differ. Bind the rest of the checked plan without exporting it."""
    require(opts.module in ("compose", "kubernetes") and getattr(opts, "action", "serve") == "serve"
            and checked["matches"] is True and checked["plan_sha256"] == sha(encode(expected)),
            "checked-service-required")
    masked = deepcopy(expected)
    if opts.module == "compose":
        app = masked["services"]["api"]
    else:
        deployment, = [r for r in masked["items"] if r["kind"] == "Deployment"]
        app, = deployment["spec"]["template"]["spec"]["containers"]
    manifest = pinned_digest(app.pop("image"))
    mesh = getattr(opts, "mesh_revision", None) is not None
    size = sizing.estimate(opts.module, doc["backend"], mesh)
    return dict(revision=PROFILE, target=opts.module, arch=opts.arch, backend=doc["backend"],
                mesh=mesh, settings_sha256=sha(encode(doc)), plan_sha256=checked["plan_sha256"],
                shape_sha256=sha(encode(masked)), sizing_sha256=sha(encode(size)),
                manifest=manifest, image_checked=checked["image_checked"],
                code_sha256=checked["application_image"]["code_sha256"] if checked["image_checked"]
                else inventory.fingerprint(), authenticated=False, operational_authority=False)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    opts = parser().parse_args(argv)
    try:
        settings.unique_flags(argv)
        report = getattr(opts, "profile", False)
        require(not report or (opts.check and getattr(opts, "action", "serve") == "serve"),
                "profile-needs-service-check")
        doc = settings.read(opts.bundle)
        expected = render(opts, doc)
        if getattr(opts, "observe", False):
            from lfe.observed import MAX_CAPTURE
            from . import observed

            records = decode(sys.stdin.buffer.read(MAX_CAPTURE + 1), MAX_CAPTURE)
            if opts.module == "self-check":
                from .verification import verify

                out = verify(expected, records, at=opts.observed_at)
            elif opts.module == "database":
                from .storage_records import verify

                out = verify(expected, records, driver=opts.csi_driver, at=opts.observed_at,
                             copy_id=opts.copy_id)
            else:
                out = observed.verify(expected, records, driver=opts.csi_driver, proxy=opts.proxy_image)
        else:
            require(getattr(opts, "proxy_image", None) is None and getattr(opts, "csi_driver", None) is None,
                    "unexpected-observation-arguments")
            if opts.module == "database":
                require(opts.copy_id is None and opts.observed_at is None, "observation-required")
            if opts.module == "self-check":
                require(opts.observed_at is None, "observation-required")
            out = check(expected, sys.stdin.buffer.read(LIMIT + 1)) if opts.check else expected
        if getattr(opts, "archive", None) is not None or getattr(opts, "cache", None) is not None:
            from . import image

            require(opts.archive and opts.cache and (opts.check or getattr(opts, "observe", False)),
                    "check-with-cache-and-archive")
            # Use the same settings snapshot as the plan. A valid digest alone does
            # not distinguish the SQLite, database-client and test-only archives.
            build = image.verify(opts.cache, opts.archive, opts.arch, doc["backend"], opts.image)
            if opts.module == "self-check":
                require(build["code_sha256"] == opts.code, "baseline-mismatch")
            out.update(image_checked=True, application_image=dict(
                manifest=build["manifest"], archive=build["tar"], code_sha256=build["code_sha256"],
                arch=opts.arch, backend=doc["backend"], byte_match=build["byte_match"]))
        if report:
            out = profile(opts, doc, expected, out)
        sys.stdout.buffer.write(encode(out) + b"\n")
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        print("Withheld. Check module, settings, image digests, storage and plan.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
