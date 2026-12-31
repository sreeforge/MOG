# A disconnected Kubernetes study

MOG renders Kubernetes objects and checks files offline. The operator controls the cluster. Start with an empty, disposable Linux lab and a trusted checkout. Use [synthetic studies](lfe.md) only. The two loopback service labs stay outside the cluster.

## Check the environment first

- The API server must support `batch/v1` suspended [Jobs](https://kubernetes.io/docs/concepts/workloads/controllers/job/), immutable ConfigMaps, [Restricted Pod Security](https://kubernetes.io/docs/concepts/security/pod-security-standards/), quotas and stable [ValidatingAdmissionPolicy](https://kubernetes.io/docs/reference/kubernetes-api/extend-resources/validating-admission-policy-v1/). Admission must actually enforce both bindings. Verify policy readiness and denial of an unapproved synthetic change in the disposable namespace.
- Use Linux nodes for the chosen CPU. Require RuntimeDefault seccomp, strict supplemental groups and a container runtime that reports the approved manifest digest. The [process identity](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/) reported in `status.containerStatuses[].user.linux` must be available. Review the runtime if it is absent. Check node capacity, memory-backed scratch space, PID limits, image stores and eviction settings. The selected node must be able to run each individual workload.
- Verify actual ingress **and** egress isolation with the installed CNI in an isolated test. [NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/) rules are additive. A policy object alone proves nothing about enforcement or node-local traffic. Isolate the nodes from operational networks. Review host services, DNS, metadata paths and image distribution separately.
- Use dedicated, separately authorized identities for cluster policy changes, read-only collection and release. The bundle creates a worker [ServiceAccount](https://kubernetes.io/docs/concepts/security/service-accounts/) without token mounting and an unbound review Role. It grants no access. Inspect inherited [RBAC](https://kubernetes.io/docs/reference/access-authn-authz/rbac/), admission exemptions and controller permissions separately. Reserve the generated namespace and cluster policy names. Refuse collisions.

For multiple disconnected clusters, [split one study into disjoint selections](lfe.md#combine-studies-that-already-ran) or [plan by archive size and Job count](lfe.md#size-a-transfer-before-copying-it) and repeat this procedure for each subset with its own target and trust policy.

## Prepare a transfer

Use a fresh external directory for every release. The registry prefix has a DNS hostname and repository path. The example uses a reserved domain for local imports and cannot pull images.

~~~sh
umask 077
work=$(mktemp -d "$HOME/mog-kube.XXXXXXXX")
mog_lfe() { python3 -B -S -m lfe "$@"; }
arch=arm64
registry=registry.invalid/mog
study="$work/study.json"
pack="$work/pack"
mog_lfe template --alternate cds-customer-data cds-power-systems-data > "$study"
mog_lfe fetch --arch "$arch" --cache "$work/cache" --study "$study"
parallelism=1
plan_args() { mog_lfe "$1" --parallelism "$parallelism" --arch "$arch" --registry "$registry" --study "$study" "${@:2}"; }
plan_args kubernetes > "$work/plan.json"
plan_args verify-plan < "$work/plan.json"
plan_args bundle --cache "$work/cache" --output "$pack"
plan_args verify-bundle --directory "$pack"
mog_lfe connections --study "$study" > "$work/connections.json"
~~~

The function above uses Bash. `fetch` runs only on the acquisition host. Move the verified bundle, the independent study and trusted checker to the disconnected environment through your approved transfer process. Verify again on receipt. Provide `--images` in place of `--cache` to bundle existing verified individual archives.

If the [shared project archive](lfe.md#carry-both-linux-platforms-on-one-medium) is available, replace the fetch and bundle steps with the following commands. Here `media` names the file transferred from the acquisition host. Choose a new output directory. For an archive built for this exact study, omit `--media-scope all`. For a subset of a [custom archive](lfe.md#size-a-transfer-before-copying-it), replace the scope option with `--media-study` and the original study path.

~~~sh
media="$HOME/mog-study/projects.tar"
plan_args bundle --portable "$media" --media-scope all --output "$pack"
plan_args verify-bundle --directory "$pack"
~~~

MOG checks the complete archive against both platforms first. It restores and rechecks one temporary image at a time, then writes only the selected platform and projects into the handoff. Keep room for the largest selected image in temporary storage and for the final bundle at its destination. Both input methods produce the same release bytes. The approval and node checks still apply.

| File | Review |
| --- | --- |
| `release.json` | Architecture, selection and hashes of the accompanying files |
| `images.tar` | OCI layout with a single copy of shared content and full image references by manifest digest |
| `policy.json` | Namespace, quotas, LimitRange, NetworkPolicy, ServiceAccount, Role and cluster-level admission policies and bindings |
| `workloads.json` | One immutable ConfigMap and one initially suspended Job per project |
| `inventory.cdx.json` | CycloneDX build inputs for the selected images |
| `study.json` | Canonical synthetic study, present only for a configurable run |

Carry the [selected source notices](lfe.md#carry-the-project-notices) beside the bundle and recheck them separately.

The offline bundle uses `imagePullPolicy: Never`. The default release uses one Pod at a time. For larger studies you can [release independent Jobs together](#release-independent-jobs-together). Changing `--parallelism` changes the plan and signed release. Plans with `--pull-if-missing` are outside this disconnected release flow.

## Review the eligible nodes

Use an authorized read-only collection path in the disposable lab. Keep the raw Node list private. The capture contains infrastructure metadata and must cover the entire selector. The coordinator only reads a file.

~~~sh
capture_nodes() {
  kubectl get nodes -l "kubernetes.io/os=linux,kubernetes.io/arch=$arch" \
    --show-managed-fields=false -o json > "$work/nodes.json"
}
capture_nodes && plan_args preflight --nodes "$work/nodes.json" > "$work/fit.json"
~~~

The report binds the capture to the rendered plan by digest. Each listed node must report the expected OS and CPU, strict supplemental group support, readiness, no pressure, no hard [taints](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/) and enough [allocatable resources](https://kubernetes.io/docs/reference/node/node-status/#capacity-and-allocatable) to fit each individual Job. MOG accepts standard integer kubelet quantities, a maximum of 256 nodes and 4 MiB of JSON. A filtered, stale or incomplete list can misrepresent the cluster.

A node can report Ready while startup taints still prevent scheduling. Wait for initialization to finish before collecting a new list. Keep any tainted capture as a failed check.

Allocatable capacity is an upper bound. Check current occupancy, image storage, placement, concurrent reservations and runtime enforcement independently. A positive result grants no authority to run. Repeat the review after changes.

## Verify two independent approvals

Have the platform owner provision a small local `trust.json` separately from the bundle. Pin the expected target, generation, architecture, registry, UTC validity window of at most seven days and two different Ed25519 public keys. The placeholder values below must be replaced. Use the key type and Base64 body only.

~~~json
{
  "revision": "mog.lfe-trust/v1",
  "target": "isolated-lab",
  "generation": 1,
  "registry": "registry.invalid/mog",
  "architecture": "arm64",
  "valid_from": "YYYY-MM-DDT00:00:00Z",
  "valid_until": "YYYY-MM-DDT00:00:00Z",
  "build": "ssh-ed25519 BUILD_PUBLIC_KEY",
  "review": "ssh-ed25519 REVIEW_PUBLIC_KEY"
}
~~~

To require a signed collection of the final results, use `"revision": "mog.lfe-trust/v2"` and add `"collect": "ssh-ed25519 COLLECTOR_PUBLIC_KEY"` with a third, independently provisioned key. Choose this before requesting either approval. Both release signatures bind the trust policy, including the collector. Changing any key requires new approvals.

For a dedicated node pool, use `"revision": "mog.lfe-trust/v3"` with all three keys and a `node_set_sha256` field. Have the platform owner independently check the full membership and pin the corresponding value from `fit.json` before signing. The value covers the sorted name and UID pairs. Ordering and changing status timestamps do not affect it. Adding, removing, renaming or replacing a node changes it and requires a new review. The separate `nodes_sha256` covers the exact captured JSON after canonical encoding.

Trust v3 requires a fresh Node list with each `next-job`, `next-batch` and `collection-request`. Keep the final list to verify the collection. These commands repeat the capacity and readiness checks, compare membership and check all completed Pod assignments by node name. This does not attest to the hardware, constrain the scheduler or detect a change between snapshots. Protect scheduling and cluster membership independently.

The builder and reviewer independently verify the package and statement. Sign the exact `request.json` bytes including the final newline, using [detached OpenSSH signatures](https://man.openbsd.org/ssh-keygen) in namespaces `mog-lfe-build-v1@mog.sreeforge.org` and `mog-lfe-review-v1@mog.sreeforge.org` respectively. Keep the private keys on the separate signers. The coordinator uses a trusted system `/usr/bin/ssh-keygen` for verification only.

~~~sh
request_args() { plan_args "$1" --directory "$pack" --trust "$work/trust.json" "${@:2}"; }
request_args approval-request > "$work/request.json"
~~~

After both signatures have been returned, verify their scope and time window before preparing any cluster changes.

~~~sh
approved() {
  request_args "$1" --build-signature "$work/build.sig" --review-signature "$work/review.sig" "${@:2}"
}
approved verify-approval > "$work/decision.json"
~~~

Check the clock, current generation, revocations, actual cluster identity and signer independence outside MOG. Protect the keys, checker, bundle and snapshots throughout. Signatures bind the statement. They cannot prevent someone with direct cluster privileges from bypassing the local release procedure.

### Rotate or withdraw a policy locally

For a reviewer that must remember the latest generation between offline runs, maintain one private SQLite store per target. Provision it through a trusted local administrator. The store contains public policies and a digest for each transition. Keep it outside the transfer, in a directory accessible only to its owner.

~~~sh
owner=$(mktemp -d "$HOME/mog-reviewer.XXXXXXXX")
store="$owner/policies.sqlite"
mog_lfe trust-init --store "$store" --policy "$work/trust.json"
mog_lfe trust-history --store "$store"
request_args() { plan_args "$1" --directory "$pack" --trust-store "$store" "${@:2}"; }
approved verify-approval
~~~

Use `--trust-store` in place of `--trust` for every request, review, release, collection and export check on this path. For a signed combination use `--store-proof BUNDLE STORE SIGNATURES` for each input. The checker reads only the latest policy, holds a shared SQLite transaction during review and still verifies the required signatures and time window. Finish or close outstanding reviews before changing the store. If SQLite reports contention, confirm the current state with `trust-history` before retrying.

For a planned rotation, independently review the replacement, compare `head` with your separately retained last entry digest and supply that digest explicitly. The replacement must keep the target, increase the generation and preserve or increase the policy version. Rotation takes effect immediately. A future start time can leave a period without a usable approval.

~~~sh
mog_lfe trust-rotate --store "$store" --policy "$owner/replacement.json" --previous "$reviewed_head"
~~~

To stop accepting the current policy at this reviewer, use the independently confirmed digest of that entry.

~~~sh
mog_lfe trust-withdraw --store "$store" --previous "$reviewed_head"
~~~

Withdrawal blocks further reviews through this store until a newer policy is installed. It cannot stop running workloads, cancel a patch already issued or notify other reviewers. Distribute revocations to all reviewers independently. A direct `--trust` file has no local history. Restrict who can select the checker, file and mode. Anyone able to replace the database can restore a previous state. Compare the head against a protected record after recovery and before relying on a restored store.

## Install and inspect the policy

Confirm the operator's cluster context out of band. Import the approved `images.tar` on every eligible lab node through its existing runtime. Check the exact `repository/project@sha256:…` references through CRI. The lab used containerd's `k8s.io` namespace with digest-preserving import. A matching short tag is insufficient. Keep the namespace empty until the controls are active.

The following `kubectl` steps change the selected cluster and require separate authorization. Review each file before use. Create the policy first and wait for the default ServiceAccount, quota status and admission policies to be ready.

~~~sh
ns=$(python3 -I -B -S -c 'import json,sys; print(json.load(sys.stdin)["items"][0]["metadata"]["name"])' < "$pack/policy.json")
kubectl create --validate=strict -f "$pack/policy.json"
~~~

Capture both sets through a trusted collector. An unexpected namespace RoleBinding, extra network allow policy or unresolved admission expression stops review. The check compares the exact submitted set plus a bounded set of observed API defaults. It cannot establish effective permissions or detect later changes.

~~~sh
collect_guards() {
  kubectl -n "$ns" get -f "$pack/policy.json" --show-managed-fields=false -o json > "$work/guards.json" &&
  kubectl -n "$ns" get networkpolicies.networking.k8s.io,rolebindings.rbac.authorization.k8s.io,roles.rbac.authorization.k8s.io,limitranges,resourcequotas,serviceaccounts --show-managed-fields=false -o json > "$work/access.json"
}
collect_guards && plan_args verify-guards --guards "$work/guards.json" --access "$work/access.json"
~~~

Only after confirming admission, isolation, image availability and the correct namespace, create the suspended Jobs.

~~~sh
kubectl create --validate=strict -f "$pack/workloads.json"
~~~

## Release one Job at a time

Initialize a **new** receipt file once. Read `order` in `connections.json`. Start with `cds-customer-data` for this example. Collect fresh state before each release and retain earlier captures privately. The collector needs access to all selected resources, including the cluster-level policies. List the immutable ConfigMaps after installing the workloads. Exclude only the automatically generated root CA from that list. The release check compares the literal projected data for every selected Job. A missing, extra, mutable or changed input blocks the release. Workers also check the files they receive at startup.

~~~sh
: > "$work/records.jsonl"
job=cds-customer-data
node_args=()
# When using the three-key v3 policy, set node_args=(--nodes "$work/nodes.json")
capture_run() {
  if (( ${#node_args[@]} )); then capture_nodes || return 1; fi
  kubectl -n "$ns" get configmaps --field-selector='metadata.name!=kube-root-ca.crt' \
    --show-managed-fields=false -o json > "$work/configmaps.json" &&
  kubectl -n "$ns" get jobs,pods --show-managed-fields=false -o json > "$work/snapshot.json"
}
review_job() {
  collect_guards && capture_run &&
  approved next-job "${node_args[@]}" --job "$job" --guards "$work/guards.json" --access "$work/access.json" \
    --configmaps "$work/configmaps.json" --snapshot "$work/snapshot.json" < "$work/records.jsonl" > "$work/$job.patch.json"
}
review_job
~~~

Review the emitted JSON Patch. It tests namespace, name, UID, resource version, generation and suspension before changing one field. Only apply a newly verified patch while the authorization remains current. If the [resource version](https://kubernetes.io/docs/reference/using-api/api-concepts/) changed, collect fresh state and repeat review. Never remove failed tests.

~~~sh
kubectl -n "$ns" patch job "mog-$job" --type=json --patch-file "$work/$job.patch.json"
kubectl -n "$ns" wait --for=condition=complete --timeout=12m "job/mog-$job"
kubectl -n "$ns" logs "job/mog-$job" -c "$job" > "$work/$job.jsonl"
~~~

Check completion and the single output line before appending it once. Keep completed Jobs and Pods until the final review.

~~~sh
cat "$work/$job.jsonl" >> "$work/records.jsonl"
job=cds-power-systems-data
review_job
~~~

Apply the second reviewed patch, wait, collect its logs and append its single receipt using the same commands. After every selected project has completed, capture the final objects and verify the full set.

~~~sh
capture_run && plan_args verify-run --snapshot "$work/snapshot.json" < "$work/records.jsonl"
mog_lfe report --study "$study" < "$work/records.jsonl" > "$work/summary.md"
~~~

The verifier expects a single resume transition from generation 1 to 2 and the approved labels, with no added annotations on the captured workloads or controls. It checks the saved Job and Pod state, ownership, runtime settings, reported images, task identities, completeness and results. Snapshots and log files require independent provenance. A matching comparison cannot establish that these bytes came from the intended cluster.

## Release independent Jobs together

Select the concurrency limit **before** building the bundle or obtaining signatures. Use a new working directory. In the transfer example use the following template and set `parallelism=2`. Keep that value through approval, release, collection and export verification.

~~~sh
mog_lfe template --alternate cds-customer-data geisa rtdip > "$study"
mog_lfe batches --study "$study" --parallelism "$parallelism" > "$work/batches.json"
~~~

The first group contains CDS Customer Data and GEISA. RTDIP consumes customer data and runs in the second group. Grouping preserves the recorded order and ends a group before any consumer of a member. A group can be smaller than the quota. With concurrency above one, preflight also lists each group’s total CPU, memory, storage and Pod requests. It tries to fit each whole Pod on one node. The result `fits` means an assignment exists within advertised allocatable capacity. The result `insufficient` means the group cannot run simultaneously even on empty nodes. The result `unknown` means the bounded placement search ended without a decision. This estimate does not account for current occupancy or guarantee parallel execution. Check load and placement rules before release. A group can queue within Kubernetes even when each Job fits individually.

Follow the same transfer, approval, capture and installation steps through the creation of suspended Jobs. Initialize the receipt file once and define `node_args` and `capture_run` as above. For a concurrent bundle use `next-batch` in place of `next-job`.

~~~sh
review_batch() {
  collect_guards && capture_run &&
  approved next-batch "${node_args[@]}" --batch "$1" \
    --guards "$work/guards.json" --access "$work/access.json" \
    --configmaps "$work/configmaps.json" --snapshot "$work/snapshot.json" \
    < "$work/records.jsonl" > "$work/batch-$1.json"
}
review_batch 1
~~~

Check the namespace, batch number, plan and approval digests. The `patches` object maps project identifiers to individual JSON Patch arrays. For each approved member, extract its array before using the patch command above. For example, extract the CDS Customer Data patch with the following command.

~~~sh
job=cds-customer-data
python3 -I -B -S -c 'import json,sys
print(json.dumps(json.load(sys.stdin)["patches"][sys.argv[1]]))' "$job" \
  < "$work/batch-1.json" > "$work/$job.patch.json"
~~~

Each patch has its own preconditions. Kubernetes applies these changes individually. If only some patches succeed, stop, wait for the released Jobs to complete, collect their single receipts, then review the same group with fresh captures. The response omits completed members. A running Job, failed Job, unverified result or changed input blocks the next release. Keep the receipt file in study order for the final review, regardless of completion order.

After collecting the complete first group, run `review_batch 2` for RTDIP. Collect its result and perform the final review and independent signature checks below. These checks cover the captured states and results. Retain the intermediate snapshots and patch history for an audit of actual release order.

## Bind the final evidence to an independent collector

With the three-role policy, have the trusted collector take fresh, complete snapshots and collect the original worker log lines from the approved cluster. Keep exact copies. Regenerate the following statement only after verifying the approvals, controls, completed Jobs and results.

~~~sh
collection_args() {
  approved "$1" "${node_args[@]}" --snapshot "$work/snapshot.json" --guards "$work/guards.json" --access "$work/access.json" \
    --configmaps "$work/configmaps.json" "${@:2}" < "$work/records.jsonl"
}
collect_guards && capture_run && collection_args collection-request > "$work/collection.json"
~~~

The collector signs the exact output bytes, including the final newline, in namespace `mog-lfe-collect-v1@mog.sreeforge.org`. Transfer the detached signature separately and verify it before the trust window closes.

~~~sh
collection_args verify-collection --collect-signature "$work/collect.sig"
~~~

The signed statement includes the approval, release, plan, guard, access, ConfigMap, runtime snapshot and comparison digests. The comparison covers the digest of each result. A fresh API read can have a different resource version or order. Retain the same captured files for verification. The signature identifies the key that endorsed this evidence. The operator must still establish how the collector obtained it, protect the acquisition path and preserve an independent audit record. Use `verify-run` for an unsigned consistency check of Jobs, Pods and receipts. Use `verify-guards` with `--configmaps` to check the installed inputs and controls together.

## Verify a result without transferring raw cluster metadata

Have the collector complete `verify-collection` at the source. Keep the raw API captures there. A recipient can verify the separately approved bundle, the study and original receipt lines, and the three signatures with a separately provisioned current trust policy. Transfer only the approved material, including `build.sig`, `review.sig`, `collection.json` and `collect.sig`. Each environment needs a trusted checkout and the appropriate verifier. No private key belongs in the transfer.

~~~sh
approved verify-export --statement "$work/collection.json" --collect-signature "$work/collect.sig" \
  < "$work/records.jsonl"
~~~

This verifies the exact signed statement, recomputes the plan and comparison, and checks the approval scope and validity window. The collector attests to the four private capture hashes and, for trust v3, the final Node list hash. The recipient cannot independently inspect those captures. The report sets `raw_cluster_captures_checked` to false.

For [separate subsets](lfe.md#combine-studies-that-already-ran), pass one `--proof` per `--input` in the same order. The three arguments are the corresponding verified bundle directory, independently trusted policy file and directory containing the four signed exchange files named above. The example uses serial releases. Define the two site directories and trust paths separately, and keep the expected parent study under your control.

~~~sh
mog_lfe combine --expect "$work/study.json" \
  --input "$readers/study.json" "$readers/records.jsonl" \
  --proof "$readers/pack" "$reader_trust" "$readers/signatures" \
  --input "$solvers/study.json" "$solvers/records.jsonl" \
  --proof "$solvers/pack" "$solver_trust" "$solvers/signatures"
~~~

The union of the signed subsets must match the requested parent exactly, with consistent values and time windows valid together at review. For overlapping selections, [name every shared project](lfe.md#reuse-a-project-across-studies) with `--shared`. Each source still needs its own complete proof. The returned comparison includes the signed statement digest for every input. It is a new, unsigned calculation. Neither the statements nor the combined calculation authorize field action.

### Compare two signed platform runs

Use `parity` when two releases ran the **same** selection and inputs on different architectures. Set `arm` and `x86` to the separate export directories. Set `arm_trust` and `x86_trust` to the independently provisioned policy files. Keep the expected study under local control.

~~~sh
mog_lfe parity --study "$work/study.json" \
  --arm64 "$arm/records.jsonl" --amd64 "$x86/records.jsonl" \
  --proof "$arm/pack" "$arm_trust" "$arm/signatures" \
  --proof "$x86/pack" "$x86_trust" "$x86/signatures"
~~~

Each policy identifies its architecture, so either proof may come first. Use `--store-proof` twice with local trust stores in place of policy files to check the active policies. Each export must pass its own bundle, plan, signature and receipt checks. Both approval windows must be valid at the end of review. The result includes both collection digests and the digest of the common values. The comparison itself is unsigned. Raw cluster captures stay at their sources.

### Record a verified comparison

Both `verify-export` and `verify-collection` accept `--enqueue DATABASE`. This option verifies all three signatures and the comparison before opening the private [SQLite outbox](lfe.md#record-and-replay-a-comparison). It stores the exact study, results and comparison just checked. The event ID is the comparison digest in the signed statement. Retrying the same input leaves a single event.

~~~sh
approved verify-export --statement "$work/collection.json" --collect-signature "$work/collect.sig" \
  --enqueue "$work/verified.db" < "$work/records.jsonl" > "$work/accepted.json"
mog_lfe pending --database "$work/verified.db"
~~~

Keep the acceptance report, policy, signatures and approved bundle separately. The SQL event intentionally omits cluster metadata and proof files. An outbox entry alone does not establish provenance. If you require signed intake, restrict writing to the verification path and use a separate database for local unsigned runs. The isolated PostgreSQL and Kafka replay uses `outbox.event_id` from the acceptance report and does not acknowledge the source event.

## Stop and clean up

On failure, stop issuing patches. Preserve the relevant events, statuses and logs privately. Use the operator's incident procedure for unexpected execution. After review, remove only the study Jobs and ConfigMaps, wait for their Pods to terminate, then retire the dedicated namespace and its matching cluster-scoped bindings and policies. Confirm that nothing else was added to the namespace before removing it. Remove imported image references only when unshared. Rebuild a fresh study for changes to inputs, code, policy or image pins.

See the [control review](lfe-controls.md) for additional responsibilities.
