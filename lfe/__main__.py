"""Select, package, compare and record independent synthetic LF Energy operations."""
import argparse
from contextlib import contextmanager, ExitStack
from http.client import HTTPException
from pathlib import Path
import re
import sqlite3
import sys
import tarfile
import zipfile

from . import events, evidence, kubernetes, release, study, supply
from .catalog import ARCH, PYTHON, catalog, decode, encode, require, select, sha
from .inventory import inventory


COLLECTION = ("collection-request", "verify-collection")
RELEASE = ("next-job", "next-batch")
APPROVAL = ("approval-request", "verify-approval", *RELEASE, "verify-export", *COLLECTION)


COMMAND_GROUPS = {
    "Choose projects": "list picker template parameters connections task plan",
    "Reuse studies": "assemble subset partition combine changes",
    "Prepare inputs": "fetch audit inventory notices verify-notices",
    "Package images": "review-build build verify-image portable verify-portable",
    "Run locally": "run qualify verify-qualification parity",
    "Check results": "compare report export-sample import-sample",
    "Run experiments": "experiment verify-experiment",
    "Study use cases": "intervals charging flexibility storage-flow harbor",
    "Store and replay": "enqueue pending measurements replay",
    "Prepare Kubernetes": "batches kubernetes preflight verify-plan",
    "Review transfers": "bundle verify-bundle approval-request verify-approval",
    "Manage trust": "trust-init trust-history trust-rotate trust-withdraw",
    "Release Jobs": "verify-guards next-job next-batch",
    "Review a run": "verify-run collection-request verify-collection verify-export",
}


def image_inputs(command, *, cache=True, labs=False):
    source = command.add_mutually_exclusive_group(required=True)
    source.add_argument("--images", type=Path, help="directory of prebuilt, verified OCI archives")
    if cache:
        source.add_argument("--cache", type=Path, help="build and discard one OCI archive at a time")
    source.add_argument("--portable", type=Path, help="verify both platforms and restore one image at a time")
    scopes = ["selection", "all", "labs"] if labs else ["selection", "all"]
    scope = command.add_mutually_exclusive_group()
    scope.add_argument("--media-scope", choices=scopes, help="expected archive contents (default selection)")
    scope.add_argument("--media-study", type=Path, help="study listing all projects expected on this medium")


def export_inputs(command, description):
    proofs = command.add_mutually_exclusive_group()
    proofs.add_argument("--proof", nargs=3, action="append", type=Path, metavar=("BUNDLE", "TRUST", "SIGNATURES"),
                        help=description)
    proofs.add_argument("--store-proof", nargs=3, action="append", type=Path, metavar=("BUNDLE", "STORE", "SIGNATURES"),
                        help="as --proof, with one local trust store per input")


def arguments():
    start = """Start offline
  python3 -m lfe list
  python3 -m lfe template rtdip power-grid-model
  python3 -m lfe connections rtdip power-grid-model

Use COMMAND --help for arguments. See docs/lfe.md for examples."""
    groups = "\n".join(f"  {label:<19} {names}" for label, names in COMMAND_GROUPS.items())
    parser = argparse.ArgumentParser(prog="python3 -m lfe", allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     description=__doc__, epilog=start + "\n\nCommands\n" + groups)
    commands = parser.add_subparsers(dest="action", required=True, metavar="COMMAND")

    def add(action, help_text, *, projects=True):
        sub = commands.add_parser(action, description=help_text, allow_abbrev=False)
        with_study = action in (
            "kubernetes", "preflight", "verify-plan", "verify-guards", "verify-run", "bundle", "verify-bundle", "compare", "report", "enqueue",
            "notices", "verify-notices", "batches", "portable", "verify-portable", "run", "task", "plan", "picker", "fetch", "audit", "review-build", "build", "inventory", "parameters", "harbor", "flexibility", "connections", "parity", *APPROVAL)
        if with_study:
            sub.add_argument("--study", type=Path, required=action in ("task", "harbor", "flexibility"),
                             help="synthetic study from template or picker. May supply the project list")
        if action in ("partition", "notices", "verify-notices", "plan", "inventory", "audit", "fetch", "review-build", "build", "verify-image", "kubernetes", "preflight",
                      "verify-plan", "verify-guards", "verify-run", "bundle", "verify-bundle", *APPROVAL):
            sub.add_argument("--arch", choices=sorted(PYTHON), default=ARCH,
                             help="target Linux CPU architecture (default arm64)")
        if projects:
            sub.add_argument("projects", nargs="*" if with_study else "+", metavar="PROJECT",
                             help="one or more exact identifiers, or 'all' for directory projects only")
        return sub

    for action, help_text in (
        ("init", "Provision a new local trust store for one target."),
        ("rotate", "Advance this target to a newer independently approved policy."),
        ("withdraw", "Stop accepting the current policy in this store."),
        ("history", "Check and print the local policy history without public keys."),
    ):
        cmd = add("trust-" + action, help_text, projects=False)
        cmd.add_argument("--store", type=Path, required=True, help="private SQLite file outside the checkout")
        if action in ("init", "rotate"):
            cmd.add_argument("--policy", type=Path, required=True, help="independently provisioned trust JSON")
        if action in ("rotate", "withdraw"):
            cmd.add_argument("--previous", required=True, help="expected current entry SHA-256")

    listing = add("list", "List exact project identifiers and available operations.", projects=False)
    listing.add_argument("--labs", action="store_true", help="also list disconnected service labs")
    listing.add_argument("--json", action="store_true", help="print the machine-readable catalog")
    add("plan", "Show the pinned sources, sizes and images for a selection.")
    template = add("template", "Write an editable, bounded synthetic study for a selection.")
    variant = template.add_mutually_exclusive_group()
    variant.add_argument("--alternate", action="store_true", help="use the second example input set")
    variant.add_argument("--edge", choices=["low", "high"], help="exercise values near the input bounds")
    builder = add("picker", "Write a local HTML study builder. No network or container needed.", projects=False)
    builder.add_argument("--output", required=True, type=Path, help="new .html file outside the checkout")
    add("connections", "Show study inputs, execution order, shared results and compatible routes.")
    add("parameters", "List integer bounds, vector lengths and examples for the selection.")
    batches = add("batches", "Group independent Jobs without crossing a verified input dependency.")
    batches.add_argument("--parallelism", type=int, required=True, help="maximum simultaneous Jobs in the handoff")
    charging = add("charging", "Add identical charging sessions to verified hourly feeder results.", projects=False)
    charging.add_argument("--study", type=Path, required=True, help="baseline with CitrineOS, meter and AC solver")
    charging.add_argument("--sessions", required=True, type=int, help="total simultaneous sessions, equal on each phase")
    mode = charging.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true", help="write a study with the additional energy")
    mode.add_argument("--after", type=Path, help="verified results of the new study for comparison")
    charging.add_argument("--format", choices=("json", "markdown"), default="json")
    storage = add("storage-flow", "Check a six-hour schedule on identical AC feeders.", projects=False)
    storage.add_argument("--study", type=Path, required=True, help="study with a meter, AC solver and optimizer")
    storage.add_argument("--feeders", required=True, type=int, help="number of identical feeders sharing storage")
    flow = storage.add_mutually_exclusive_group(required=True)
    flow.add_argument("--hour", type=int, choices=range(1, 7), help="write the solver study for this hour")
    flow.add_argument("--hours", type=Path, nargs=6, metavar="FILE", help="six solver receipt files in order")
    storage.add_argument("--format", choices=("json", "markdown"), default="json")
    intervals = add("intervals", "Use verified hourly receipts on stdin to study quarter-hour AC loads.", projects=False)
    intervals.add_argument("--study", type=Path, required=True, help="hourly study with meter and AC solver")
    method = intervals.add_mutually_exclusive_group(required=True)
    method.add_argument("--slot", type=int, choices=(1, 2, 3, 4), help="write the requested equivalent solver study")
    method.add_argument("--quarters", type=Path, nargs=4, metavar="FILE", help="four sets of solver receipts in order")
    intervals.add_argument("--format", choices=("json", "markdown", "covxtreme-study"), default="json")
    intervals.add_argument("--cdf", type=Path, help="receipts from the optional covXtreme distribution study")
    task = add("task", "Write the input for one selected worker on stdout.", projects=False)
    task.add_argument("project")
    notices = add("notices", "Copy the selected project notices from verified cached files.")
    notices.add_argument("--cache", required=True, type=Path, help="cache prepared with fetch --with-notices")
    notices.add_argument("--output", required=True, type=Path, help="new external directory beside a transfer")
    verify_notices = add("verify-notices", "Verify a separate project notice directory offline.")
    verify_notices.add_argument("--directory", required=True, type=Path, help="directory created by notices")
    bill = add("inventory", "Write a CycloneDX 1.6 build input inventory to stdout.")
    bill.add_argument("--cache", type=Path, help="also read Debian, JAR and wheel metadata from a verified cache")
    for name, desc in [
        ("fetch", "Download only pinned inputs over HTTPS. Requires network access."),
        ("audit", "Verify every cached input offline."),
        ("build", "Build and verify each OCI archive offline. Existing files are refused."),
    ]:
        cmd = add(name, desc)
        if name in ("fetch", "audit"):
            cmd.add_argument("--with-notices", action="store_true", help="include project-level notice files")
        cmd.add_argument("--cache", required=True, type=Path, help="external content-addressed cache")
        if name == "build":
            cmd.add_argument("--output", required=True, type=Path, help="external output directory")
    review = add("review-build", "Check which recipes changed and optionally measure candidate archives offline.")
    review.add_argument("--cache", type=Path, help="rebuild from this verified cache and discard each archive")
    pack = add("portable", "Build one offline OCI archive for Linux ARM64 and AMD64.")
    pack.add_argument("--cache", type=Path, help="verified offline cache for both platforms")
    for arch in sorted(PYTHON):
        pack.add_argument("--" + arch, type=Path, help=f"directory of approved {arch} archives")
    pack.add_argument("--from-media", nargs=2, action="append", metavar=("SCOPE", "ARCHIVE"),
                      help="take images from a verified OCI archive. SCOPE is all, labs or its study path. Repeat to mix")
    pack.add_argument("--output", type=Path, required=True, help="new OCI archive outside the checkout")
    media = add("verify-portable", "Verify both platforms. Optionally restore single-platform archives.")
    media.add_argument("--archive", type=Path, required=True)
    media.add_argument("--arch", choices=sorted(PYTHON), help="restore archives for this Linux CPU")
    media.add_argument("--output", type=Path, help="new external directory for restored images")
    restore = media.add_mutually_exclusive_group()
    restore.add_argument("--only", action="append", metavar="PROJECT", help="restore just this project. Repeat as needed")
    restore.add_argument("--only-study", type=Path, help="restore precisely the projects in a smaller study")
    replay = add("replay", "Replay one stored event in an isolated SQL and Kafka lab.", projects=False)
    replay.add_argument("--database", required=True, type=Path, help="existing private SQLite outbox")
    replay.add_argument("--event", required=True, help="exact event ID from enqueue or pending")
    suite = add("qualify", "Run repeated fixed checks and both synthetic studies. Print one complete capture.")
    check = add("verify-qualification", "Verify the full receipt set on stdin. Optionally compare platforms.")
    for cmd in (suite, check):
        cmd.add_argument("--labs", action="store_true", help="also include both fixed service labs")
    check.add_argument("--arch", choices=sorted(PYTHON), default=ARCH, help="expected CPU of the input")
    check.add_argument("--other", type=Path, help="complete capture for the opposite CPU architecture")
    local = add("run", "Run local workers and print verified JSON lines.")
    partial = local.add_mutually_exclusive_group()
    partial.add_argument("--only", action="append", metavar="PROJECT",
                         help="run only these projects from the same study. Repeat for each worker")
    partial.add_argument("--resume", type=Path, help="verify prior study JSON lines and run the missing projects")
    experiment = add("experiment", "Run related feeder comparisons with one baseline.", projects=False)
    inspect = add("verify-experiment", "Recompute all cases and verify a complete capture from stdin.", projects=False)
    for action in (experiment, inspect):
        action.add_argument("--study", type=Path, required=True, help="expected baseline study")
        action.add_argument("--quarters", action="store_true", help="compare four intervals with the metered hour")
        action.add_argument("--with-cdf", action="store_true", help="add a covXtreme check to --quarters")
        action.add_argument("--sessions", type=int, help="compare the baseline with this many charging sessions")
        action.add_argument("--feeders", type=int, help="check storage on this many identical feeders")
    inspect.add_argument("--arch", choices=sorted(PYTHON), required=True, help="expected Linux CPU")
    inspect.add_argument("--format", choices=["json", "markdown", "svg", "study", "records"], default="json")
    inspect.add_argument("--case", help="verified case name for --format study or records")
    for execution in (replay, suite, local, experiment):
        execution.add_argument("--engine", choices=["apple", "podman"], required=True,
                               help="use Apple container or rootless Podman on Linux")
        image_inputs(execution, labs=execution is not experiment)
    image = add("verify-image", "Check one OCI archive against the release digests.", projects=False)
    image.add_argument("project")
    image.add_argument("archive", type=Path)
    for name, desc in [
        ("bundle", "Package deduplicated OCI images, Kubernetes policies, suspended Jobs and an inventory."),
        ("verify-bundle", "Verify every blob and document against the selection. Never extract or run."),
        ("approval-request", "Check the bundle and print the exact statement to sign independently."),
        ("verify-approval", "Require the approved build and review signatures on a verified bundle."),
        ("next-batch", "Check signed prior work and prepare conditional patches for an independent group."),
        ("next-job", "Review the signed serial handoff, saved state and prior receipts. Print a JSON Patch only."),
        ("collection-request", "Check the approved release and final captures. Print the statement to sign."),
        ("verify-export", "Verify signed results while the raw cluster snapshots remain at the source."),
        ("verify-collection", "Verify the approved handoff, final captures and independent collector signature."),
        ("kubernetes", "Print suspended Jobs and their policies. Never contact a cluster."),
        ("preflight", "Check a saved Node list for worker compatibility and individual resource limits."),
        ("verify-guards", "Compare installed policies and namespace resources with the approved plan."),
        ("verify-run", "Check saved Job and Pod JSON and the receipts on stdin against the release."),
        ("verify-plan", "Compare a generated Kubernetes JSON document on stdin to the selected plan."),
    ]:
        cmd = add(name, desc)
        cmd.add_argument("--registry", required=True, help="approved registry host and repository prefix")
        cmd.add_argument("--parallelism", type=int, default=1, help="namespace Pod quota")
        if name == "preflight":
            cmd.add_argument("--nodes", type=Path, required=True, help="saved Node list for the selected Linux CPU")
        if name in (*RELEASE, *COLLECTION):
            cmd.add_argument("--nodes", type=Path, help="current eligible node list, required with trust v3")
        if name in ("verify-guards", *RELEASE, *COLLECTION):
            cmd.add_argument("--guards", type=Path, required=True, help="saved objects from policy.json")
            cmd.add_argument("--access", type=Path, required=True, help="saved namespace access inventory")
            cmd.add_argument("--configmaps", type=Path, required=name != "verify-guards",
                             help="saved ConfigMaps excluding the cluster root CA, required after installation")
        if name in ("verify-run", *RELEASE, *COLLECTION):
            cmd.add_argument("--snapshot", type=Path, required=True, help="saved kubectl get jobs,pods -o json output")
        if name in ("kubernetes", "preflight", "verify-plan", "verify-guards", "verify-run"):
            cmd.add_argument("--pull-if-missing", action="store_true",
                             help="allow the node to pull missing images by digest from the named registry")
        if name == "bundle":
            image_inputs(cmd)
            cmd.add_argument("--output", type=Path, required=True, help="new directory in an external folder")
        if name in APPROVAL:
            policy = cmd.add_mutually_exclusive_group(required=True)
            policy.add_argument("--trust", type=Path, help="separately provisioned trust policy")
            policy.add_argument("--trust-store", type=Path, help="use only the current policy of this local store")
        if name in (*RELEASE, "verify-approval", "verify-export", *COLLECTION):
            for role in ("build", "review"):
                cmd.add_argument("--" + role + "-signature", required=True, type=Path,
                                 help="detached OpenSSH signature of the canonical request")
        if name == "verify-export":
            cmd.add_argument("--statement", type=Path, required=True, help="collector's exact signed collection JSON")
        if name in ("verify-collection", "verify-export"):
            cmd.add_argument("--enqueue", type=Path, metavar="DATABASE",
                             help="store the same receipts in a private SQLite outbox after all three approvals")
            cmd.add_argument("--collect-signature", required=True, type=Path,
                             help="detached OpenSSH signature of the final collection statement")
        if name == "next-batch":
            cmd.add_argument("--batch", required=True, type=int, help="one-based group in the batches document")
        if name == "next-job":
            cmd.add_argument("--job", required=True, help="project identifier expected next in serial order")
        if name in ("verify-bundle", *APPROVAL):
            cmd.add_argument("--directory", type=Path, required=True, help="external bundle directory")
    add("flexibility", "Compare a verified flexibility request with meter power and optional event records.")
    harbor = add("harbor", "Check a verified storage schedule against the synthetic Harbor network.")
    harbor.add_argument("--transfer", type=Path, help="optional saved MOG transfer report with matching reserve")
    platforms = add("parity", "Check two complete receipt files against their own platforms and each other.")
    export_inputs(platforms, "verify one signed export per platform. Repeat twice in either order")
    for arch in sorted(PYTHON):
        platforms.add_argument("--" + arch, required=True, type=Path, help=f"file of {arch} JSON lines")
    split = add("partition", "Divide a study by verified OCI transfer size and Job count.", projects=False)
    split.add_argument("--study", type=Path, required=True, help="parent study")
    image_inputs(split, cache=False)
    split.add_argument("--registry", required=True, help="same registry prefix as the intended bundles")
    split.add_argument("--max-import-mib", type=int,
                       help="optional limit per transfer for images.tar plus unique expanded layer streams")
    split.add_argument("--max-mib", type=int, required=True, help="maximum MiB per images.tar, excluding the JSON files")
    split.add_argument("--max-jobs", type=int, help="maximum projects per selection")
    split.add_argument("--output", type=Path, required=True, help="new external directory for studies and index")
    assembly = add("assemble", "Merge study inputs, optionally change projects and write a new study.",
                   projects=False)
    assembly.add_argument("--source", type=Path, required=True, action="append", help="repeat for each input study")
    assembly.add_argument("--add", action="append", metavar="PROJECT", help="include another project or all")
    assembly.add_argument("--drop", action="append", metavar="PROJECT", help="remove one project from the union")
    assembly.add_argument("--fill", choices=("standard", "alternate"), default="standard",
                          help="example set for fields absent from every source")
    assembly.add_argument("--review", action="store_true", help="show sources, field changes and links instead")
    subset = add("subset", "Project a parent study onto an independent selection.")
    subset.add_argument("--study", type=Path, required=True, help="original study to divide into smaller studies")
    from . import samples
    for action, formats, help_text in (
            ("export-sample", sorted(samples.WRITERS), "Verify JSON lines on stdin and emit one synthetic JSON sample."),
            ("import-sample", samples.READERS, "Use one synthetic JSON sample on stdin to update numeric inputs.")):
        sample = add(action, help_text, projects=False)
        sample.add_argument("format", choices=formats)
        sample.add_argument("--study", type=Path, required=True, help="original study to read")
    changes = add("changes", "Compare two fully checked studies without merging them.", projects=False)
    for side in ("--before", "--after"):
        changes.add_argument(side, metavar=("STUDY", "RECORDS"), nargs=2, required=True, type=Path,
                             help="study and its own complete set of JSON lines")
    changes.add_argument("--format", choices=("json", "markdown"), default="json")
    union = add("combine", "Reconcile separate studies and their original JSON lines.", projects=False)
    union.add_argument("--input", metavar=("STUDY", "RECORDS"), action="append", nargs=2, type=Path,
                       required=True, help="repeat for every fully verified selection")
    union.add_argument("--shared", metavar="PROJECT", action="append",
                       help="name each project that must be present in more than one distinct study")
    export_inputs(union, "verify one signed export per input in order. Use with --expect")
    union.add_argument("--expect", type=Path, help="require the exact selection and inputs of this parent study")
    union.add_argument("--format", choices=("json", "study", "markdown"), default="json",
                       help="return a comparison, a proposed study, or a readable summary")
    add("compare", "Read worker receipts as JSON lines on stdin and verify the entire selection.")
    add("report", "Read worker JSON lines, verify and write a Markdown study summary.")
    queue = add("enqueue", "Verify JSON lines and store a comparison atomically in a SQLite outbox.")
    pending = add("pending", "Show pending comparisons in an existing SQLite outbox.", projects=False)
    measures = add("measurements", "Read verified project fields from a stored comparison.", projects=False)
    measures.add_argument("--event", required=True, help="event ID from enqueue or pending")
    measures.add_argument("--project", help="one project in this event")
    measures.add_argument("--pointer", help="JSON Pointer relative to the result, including all child fields")
    measures.add_argument("--format", choices=("json", "csv"), default="json")
    for cmd in (queue, pending, measures):
        cmd.add_argument("--database", required=True, type=Path, help="file in an owner-only external folder")
    pending.add_argument("--limit", type=int, default=10, help="number of events, from 1 to 100")
    return parser


def plan(names, doc=None, arch=ARCH):
    rows = catalog(labs=True)
    components = [dict(rows[n], image=release.release(n, arch)) for n in names]
    objects = supply.inputs(names, arch)
    report = dict(revision="mog.lfe-plan/v1", mode="synthetic", operational_authority=False,
                  components=components, input_files_excluding_bases=len(objects),
                  input_bytes_excluding_bases=sum(obj["size"] for obj in objects.values()),
                  archive_bytes=sum(row["image"]["bytes"] for row in components))
    if doc is not None:
        report["study_sha256"] = sha(encode(doc))
        report["order"] = study.ordered(names)
    return dict(report, plan_sha256=sha(encode(report)))


def record_review(result, database, names, rows, doc):
    """Keep signatures outside the outbox. Store the exact verified comparison once."""
    if database is None:
        return result
    from . import approval
    require(result.get("verified_roles") == list(approval.COLLECTION_ROLES), "three-signatures-required")
    key = result.get("request", result)["comparison_sha256"]
    require(events.pack(names, rows, study=doc)[0] == key, "different-comparison")
    with events.local(database) as journal:
        outbox = journal.enqueue(names, rows, study=doc)
    return dict(result, outbox=outbox)


@contextmanager
def image_options(args, names):
    if args.portable is None:
        require(args.media_scope is None and args.media_study is None, "media-scope-needs-portable")
        options = dict(images=args.images)
        if hasattr(args, "cache"):
            options["cache"] = args.cache
        yield options
    else:
        from . import portable
        scope = args.media_scope or "selection"
        if args.media_study is not None:
            scope = study.read_study(args.media_study)["projects"]
        with portable.source(names, args.portable, scope) as image:
            yield dict(images=None, media=image)


@contextmanager
def local_options(args, names):
    with image_options(args, names) as options:
        yield dict(engine=args.engine, **options)


def run(args, stream):
    if args.action.startswith("trust-"):
        from . import trust
        return trust.manage(args.action[6:], args.store, source=getattr(args, "policy", None),
                            previous=getattr(args, "previous", None))
    store = getattr(args, "trust_store", None)
    proofs = getattr(args, "store_proof", None)
    if store is None and proofs is None:
        return dispatch(args, stream)
    from . import trust
    with ExitStack() as stack:
        options = argparse.Namespace(**vars(args))
        if store is not None:
            options.trust = stack.enter_context(trust.active(store))
        else:
            if args.action == "parity":
                require(len(proofs) == len(PYTHON), "one-proof-per-platform")
            else:
                require(len(proofs) == len(args.input) <= len(catalog()), "one-proof-per-study")
            options.proof = [(pack, stack.enter_context(trust.active(path)), signatures)
                             for pack, path, signatures in proofs]
        return dispatch(options, stream)


def dispatch(args, stream):
    action = args.action
    if action == "list":
        rows = list(catalog(labs=args.labs).values())
        if args.json:
            return rows
        return "\n".join(f"{row['id']:<26} {row['scope']:<14} {row['operation']}" for row in rows)
    if action in ("experiment", "verify-experiment"):
        from . import experiment
        doc = study.read_study(args.study)
        options = experiment.selection(doc, quarters=args.quarters, with_cdf=args.with_cdf,
                                       sessions=args.sessions, feeders=args.feeders)
        if action == "verify-experiment":
            return experiment.review(doc, options, args, stream)
        with local_options(args, doc["projects"]) as inputs:
            return experiment.execute(doc, options, **inputs)
    if action in ("export-sample", "import-sample"):
        from . import samples
        doc = study.read_study(args.study)
        if action == "import-sample":
            return samples.read(args.format, doc, stream)
        return samples.export(args.format, doc, evidence.read_records(stream))
    if action == "charging":
        from . import charging
        return charging.review(args, stream)
    if action == "storage-flow":
        from . import storage_flow
        return storage_flow.review(args, stream)
    if action == "intervals":
        from . import intervals
        return intervals.review(args, stream)
    if action == "partition":
        from . import partition
        doc = study.read_study(args.study)
        with image_options(args, doc["projects"]) as options:
            return partition.partition(doc, args.registry, output=args.output, arch=args.arch,
                                       max_mib=args.max_mib, max_jobs=args.max_jobs,
                                       max_import_mib=args.max_import_mib, **options)
    if action == "assemble":
        from .assemble import assemble
        require(len(args.source) <= len(catalog()), "study-count")
        return assemble([study.read_study(path) for path in args.source],
                        add=args.add, drop=args.drop, fill=args.fill, review=args.review)
    if action == "changes":
        from . import changes
        return changes.render(args.before, args.after, args.format)
    if action in ("subset", "combine"):
        from . import combine
        if action == "subset":
            return combine.subset(study.read_study(args.study), args.projects)
        return combine.render(args.input, args.format, expect=args.expect, proofs=args.proof, shared=args.shared)
    if action == "picker":
        from . import picker
        return picker.write(args.output, study.read_study(args.study) if args.study else None)
    if action == "task":
        return study.task(study.read_study(args.study), args.project)
    if action == "verify-image":
        return release.verify_image(args.project, args.archive, args.arch)
    if action in ("qualify", "verify-qualification"):
        from . import qualification
        names = qualification.selection(args.projects, args.labs)
        if action == "qualify":
            with local_options(args, names) as options:
                return qualification.execute(names, **options)
        return qualification.review(names, args.arch, stream, other=args.other)
    if action == "replay":
        from .runtime import replay
        from .depot import LAB
        with local_options(args, [LAB]) as options:
            return replay(args.database, args.event, **options)
    if action == "measurements":
        from . import measurements
        with events.local(args.database, existing=True) as journal:
            return measurements.report(journal, args.event, project=args.project,
                                       pointer=args.pointer, output=args.format)
    if action == "pending":
        require(args.database.is_file(), "missing-database")
        with events.local(args.database, existing=True) as journal:
            return [dict(event_id=key, comparison=decode(data)["comparison"])
                    for key, data in journal.pending(args.limit)]
    path = getattr(args, "study", None)
    if path is not None:
        doc = study.read_study(path, args.projects or None)
        names = doc["projects"]
    else:
        require(args.projects, "provide-projects-or-study")
        names = select(args.projects, labs=action not in (
            "kubernetes", "preflight", "verify-plan", "verify-guards", "verify-run", "bundle", "verify-bundle", "batches", "parameters", "template", "connections", *APPROVAL))
        doc = None
    if action == "batches":
        from . import batches
        return batches.schedule(names, args.parallelism, doc)
    if action == "template":
        if args.edge is not None:
            from .assemble import edge_template
            return edge_template(names, args.edge)
        return study.template(names, alternate=args.alternate)
    if action == "parameters":
        return study.describe(names)
    if action == "connections":
        from .compatibility import connections
        return connections(doc or study.template(names))
    if action == "parity":
        from .compatibility import parity
        datasets = {}
        for arch in sorted(PYTHON):
            with getattr(args, arch).open("rb") as src:
                datasets[arch] = list(evidence.read_records(src))
        return parity(names, datasets, doc=doc, proofs=args.proof)
    if action == "plan":
        return plan(names, doc, args.arch)
    if action in ("portable", "verify-portable"):
        from . import portable
        if action == "portable":
            sources = {a: getattr(args, a) for a in PYTHON if getattr(args, a) is not None}
            return portable.create(names, args.output, cache=args.cache, images=sources or None, media=args.from_media)
        only = study.read_study(args.only_study)["projects"] if args.only_study else args.only
        return portable.verify(names, args.archive, output=args.output, arch=args.arch, only=only)
    if action == "inventory":
        if args.cache is not None:
            from .contents import expanded
            return expanded(names, args.arch, args.cache)
        return inventory(names, args.arch)
    if action in ("notices", "verify-notices"):
        from . import notices
        if action == "notices":
            return notices.create(names, args.cache, args.output, arch=args.arch)
        return notices.verify(names, args.directory, arch=args.arch)
    if action in ("fetch", "audit"):
        result = supply.prepare(names, args.cache, fetch=action == "fetch", arch=args.arch)
        if args.with_notices:
            from . import notices
            result["project_notices"] = notices.prepare(names, args.cache, fetch=action == "fetch", arch=args.arch)
        return result
    if action == "review-build":
        return release.review(names, arch=args.arch, cache=args.cache)
    if action == "build":
        plan(names, arch=args.arch)
        supply.prepare(names, args.cache, arch=args.arch)
        folder = supply.directory(args.output, create=True)
        for name in names:
            path = folder / (name + ".tar")
            require(not path.exists() and not path.is_symlink(), "output-exists")
        return [release.package(name, args.cache, folder, arch=args.arch) for name in names]
    if action in ("bundle", "verify-bundle"):
        from . import bundle
        options = dict(arch=args.arch, study=doc, parallelism=args.parallelism)
        if action == "verify-bundle":
            return bundle.verify(names, args.registry, args.directory, **options)
        with image_options(args, names) as inputs:
            return bundle.create(names, args.registry, args.output, **inputs, **options)
    if action == "preflight":
        from . import observed, preflight
        return preflight.check(names, args.registry, observed.read(args.nodes), study=doc, arch=args.arch,
                               parallelism=args.parallelism, pull="IfNotPresent" if args.pull_if_missing else "Never")
    if action in ("verify-guards", *RELEASE):
        from . import guards, observed
        if action == "next-job":
            require(args.parallelism == 1, "serial-review-only")
        maps = observed.read(args.configmaps) if args.configmaps is not None else None
        if args.configmaps is not None:
            require(type(maps) is dict, "configmap-list")
        review = guards.verify(names, args.registry, observed.read(args.guards), observed.read(args.access),
                               configmaps=maps,
                               parallelism=args.parallelism, study=doc, arch=args.arch,
                               pull="IfNotPresent" if getattr(args, "pull_if_missing", False) else "Never")
        if action == "verify-guards":
            return review
    if action in APPROVAL:
        from . import approval, observed
        signatures = None
        if action != "approval-request":
            signatures = {"build": args.build_signature, "review": args.review_signature}
        if action == "verify-export":
            from . import attestation
            policy = attestation.policy(args.trust)
            rows = list(evidence.read_records(stream))
            result = attestation.verify(names, args.registry, args.directory, policy, signatures, args.statement,
                                        args.collect_signature, rows, arch=args.arch,
                                        parallelism=args.parallelism, study=doc)
            return record_review(result, args.enqueue, names, rows, doc)
        nodes = None
        if action in (*RELEASE, *COLLECTION) and args.nodes is not None:
            nodes = observed.read(args.nodes)
            require(type(nodes) is dict, "node-list")
        if action in COLLECTION:
            rows = list(evidence.read_records(stream))
            result = approval.collection(
                names, args.registry, args.directory, args.trust, signatures,
                observed.read(args.guards), observed.read(args.access), observed.read(args.snapshot),
                rows, arch=args.arch, parallelism=args.parallelism, study=doc,
                configmaps=observed.read(args.configmaps), signed=getattr(args, "collect_signature", None), nodes=nodes)
            if action == "collection-request":
                return result
            return record_review(result, args.enqueue, names, rows, doc)
        decision = approval.review(names, args.registry, args.directory, args.trust, signatures=signatures,
                                   arch=args.arch, parallelism=args.parallelism, study=doc)
        if action not in RELEASE:
            return decision
        from . import preflight
        snapshot = observed.read(args.snapshot)
        receipts = evidence.read_records(stream)
        if action == "next-job":
            patch = observed.resume_patch(names, args.registry, snapshot, receipts, args.job, study=doc, arch=args.arch)
        else:
            from . import batches
            patch = batches.patches(names, args.registry, snapshot, receipts, args.batch, args.parallelism,
                                    doc=doc, arch=args.arch)
            patch["approval_sha256"] = decision["statement_sha256"]
        preflight.placement(names, args.registry, snapshot, nodes, decision["request"].get("node_set_sha256"),
                            study=doc, arch=args.arch, parallelism=args.parallelism)
        return patch
    if action == "verify-run":
        from . import observed
        return observed.verify(names, args.registry, observed.read(args.snapshot), evidence.read_records(stream),
                               parallelism=args.parallelism, arch=args.arch, study=doc,
                               pull="IfNotPresent" if args.pull_if_missing else "Never")
    if action in ("kubernetes", "verify-plan"):
        doc = kubernetes.render(names, args.registry, args.parallelism, study=doc, arch=args.arch,
                                pull="IfNotPresent" if args.pull_if_missing else "Never")
        if action == "kubernetes":
            return doc
        limit = 4 * 1024 * 1024
        require(encode(decode(stream.read(limit + 1), limit)) == encode(doc), "plan-mismatch")
        return dict(plan_sha256=sha(encode(doc)), jobs=len(names), verified=True)
    if action == "run":
        from .runtime import run as execute
        with local_options(args, names) as options:
            records = execute(names, study=doc, only=args.only, resume=args.resume, **options)
        return "\n".join(encode(row).decode("ascii") for row in records)
    records = list(evidence.read_records(stream))
    if action == "flexibility":
        from . import flexibility
        return flexibility.compare(doc, records)
    if action == "harbor":
        from . import harbor
        return harbor.compare(doc, records, source=args.transfer)
    if action == "compare":
        return evidence.compose(names, records, study=doc)
    if action == "report":
        from . import report
        return report.render(names, records, doc=doc)
    if action == "enqueue":
        evidence.compose(names, records, study=doc)  # Reject malformed input before creating a database.
        with events.local(args.database) as journal:
            return journal.enqueue(names, records, study=doc)
    raise ValueError("unknown-action")


def main(argv=None):
    args = arguments().parse_args(argv)
    try:
        result = run(args, sys.stdin.buffer)
        output = result if type(result) is str else encode(result).decode("ascii")
        print(output)
    except (ValueError, OSError, TypeError, KeyError, sqlite3.Error, HTTPException,
            tarfile.TarError, zipfile.BadZipFile) as exc:
        message = str(exc) if type(exc) is ValueError else ""
        code = message if re.fullmatch(r"[a-z0-9-]{1,100}", message) else type(exc).__name__
        print(encode(dict(status="withheld", error=code)).decode("ascii"), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
