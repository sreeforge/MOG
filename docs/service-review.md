# Review a private service change offline

Use two separate rehearsals of the same synthetic work to check an API image
replacement. The [reviewer](../gridcore/advisor.py) reports capacity, request
outcomes, timing bounds, holds and follow-up checks. It can also inspect one
physical host. It has no release, drain, repair, database or equipment interface.
Use the [operator guide](private-operations.md) for the separate service lifecycle.

## Try a slowdown

Use a trusted checkout with Python 3.10 or later on POSIX. No server, browser,
account, model, package installation or network is needed.

~~~sh
python3 -B -S -m gridcore.advisor example |
  python3 -B -S -m gridcore.advisor review --text
~~~

The invented baseline completes 40 requests in 20 seconds. The candidate takes
28 seconds. Both have a p95 upper bound of 50 ms. The successful response rate
falls from 2 to about 1.43 per second, a 28.57% drop against a 10% allowance.
The decision is `hold`. A slow workload driver could produce this result too.
The comparison cannot attribute a cause.

Try `example --case capacity`, `fragmented`, `storage`, `restart`, `plan` or
`steady`. All are illustrations. Even the steady example needs independent evidence. To keep
an input and view the same result as text, JSON and a printable, script-free
page, use a new private directory outside the checkout.

~~~sh
umask 077
work=$(mktemp -d)
work=$(cd "$work" && pwd -P)
python3 -B -S -m gridcore.advisor example --case capacity > "$work/example.json"
python3 -B -S -m gridcore.advisor review < "$work/example.json" > "$work/result.json"
python3 -B -S -m gridcore.advisor review --html < "$work/example.json" > "$work/review.html"
~~~

Open `review.html` locally. Choose **Response time counts** for both histograms.
Keep the original JSON input. The page and the summary are projections.
A valid assessment exits zero even on a hold. Check `outcome` and `holds`.
Malformed input, a failed replay or a mismatched expected digest exits 2.

## Inspect one process

A trusted operator runs the first three commands in the appropriate release
environment. Only `probe sample` needs the owner socket of an already running
service. The same socket also accepts a drain request. **Never give an assistant,
browser or monitoring sidecar the socket, service identity or private bundle.**
Keep serving and analysis processes in separate security contexts. Use only
approved synthetic workspaces and dedicated trials.

~~~sh
python3 -B -S -m gridcore inventory
python3 -B -S -m gridcore settings --bundle "$BUNDLE"
python3 -B -S -m gridcore probe sample --runtime "$CONTROL" >> "$work/samples.jsonl"
~~~

Retain `code_sha256` and `settings_sha256` independently from the approved
release and configuration. Repeat the sample command before the trial,
every 5–10 seconds during it and after requests have finished. Use a new file
for each process and check every command's exit status. A missed probe matters.
Transfer only the aggregate lines to the offline reviewer.

~~~sh
python3 -B -S -m gridcore.advisor window --storage sqlite \
  --settings-sha256 "$SETTINGS_SHA256" --code-sha256 "$CODE_SHA256" \
  --min-successes 20 --max-p95-ms 250 < "$work/samples.jsonl"
~~~

Choose `sqlite`, `postgres-single` or `postgres-synchronous` to match the
approved storage profile. The PostgreSQL flag describes the required readiness
check. It cannot establish replica health on its own. `mog.service-window/v1`
reports `hold` or `within-sample-limits`. For historical replay pass the original
`--as-of-ms` in Unix milliseconds. This explicitly evaluates the past.

### Measurement contract

* [`mog.service-sample/v1`](../gridcore/server.py) adds a random process ID,
  wall time, monotonic uptime, settings and serving source digests, and success
  counts to the existing status snapshot. The service computes the
  [same source inventory](../gridcore/inventory.py) as the image builder at
  startup. This assumes immutable trusted files. A source match says nothing
  about the running kernel, base image, interpreter, libraries or operator.
* The [window checker](../gridcore/trials.py) accepts 2–64 ordered samples over
  10–600 seconds. Adjacent samples must advance both clocks by at most 30 seconds.
  Wall time and uptime deltas must agree within one second, including from the
  start. The last sample may be at most 30 minutes old at evaluation and cannot
  be in the future. These are comparison rules for short trials. They are
  insufficient for long-term monitoring or clock authentication.
* A restart, counter regression, inconsistent histogram delta, changed identity,
  expired data, time gap or clock jump withholds deltas. A busy endpoint at the
  beginning or end, failed storage checks, stale readiness, draining, too few
  successful responses, capacity refusals, delivery failures and any 4xx or 5xx
  hold the comparison. Keep deliberate denial tests separate. Empty or partial
  evidence cannot establish health. Brief faults between observations can go
  unseen. Test user-visible availability independently.
* Only 2xx and 3xx responses enter timing bins. Timing starts after TLS and
  includes request input, processing and response drain. The bins are
  disjoint with inclusive upper bounds of 10, 25, 50, 100, 250, 500, 1000,
  2000 and 5000 ms, then overflow. Counts accumulate for the process lifetime.
  Subtract consecutive samples. The nearest-rank p95 is bounded by its bin.
  Overflow or no successes yields a null bound. `duration_ms` includes failures
  and truncates each duration to whole milliseconds. Delivery errors can
  overlap response statuses. Inspect them separately.
* `successes_per_second_milli` is successful statuses per second scaled by 1000
  and rounded down. The comparison uses the exact count and uptime ratio.
  `rate_change_bp` rounds the change to basis points. An unchanged offered load
  can conceal lost capacity. Include independent client times, request mix,
  saturation, memory, throttling, database lag and variance in the release review.

## Compare two releases

Use a trusted operator to choose the synthetic workload, software, hardware,
limits and comparison time. Keep the same architecture, bundle, storage layout,
credential slot, mesh, workload and pacing. Use independent disposable instances
and equivalent isolated data copies. Preserve the original volume and backup.
Never start a second writer on a shared SQLite volume.

1. Use each release's trusted checkout and existing [offline build and
   verification tools](private-operations.md#build-from-reviewed-local-bytes).
   Retain the exact rendered serving plan and application archive. Run this
   command for each version, changing `TRIAL`, `PLAN`, `IMAGE` and `ARCHIVE`.
   Set `TRIAL` to a new private path such as `"$work/baseline.jsonl"` and then
   `"$work/candidate.jsonl"`. Use the exact options from rendering.

~~~sh
python3 -B -S -m gridcore.deploy kubernetes --check --profile \
  --bundle "$BUNDLE" --arch "$ARCH" --slot r01 --image "$IMAGE" \
  --storage-class "$CSI_CLASS" --cache "$CACHE" --archive "$ARCHIVE" \
  < "$PLAN" > "$TRIAL"
~~~

2. For Kubernetes with PostgreSQL omit `--storage-class`. Include any approved
   `--mesh-revision`. For Compose use `compose` in place of `kubernetes`,
   omit storage class and mesh, and supply the Compose database image if needed.
   A [profile](../gridcore/deploy.py) requires an exact serving plan match.
   Omitting both cache and archive allows an early budget check. In this case
   the code digest describes the checkout and the archive remains unchecked.
3. Append the corresponding probe lines after the profile in each file, for
   example `cat "$work/baseline-samples.jsonl" >> "$work/baseline.jsonl"`.
   Profile-only files permit a budget rehearsal. A trial uses one process on
   each side. Rehearse every replica separately. Store each file as an
   owner-only regular file with one link in an owner-only directory outside Git.
4. Record the SHA-256 of each independently retained workload specification.
   Include ordered synthetic inputs, pacing, concurrency, warmup, measurement
   boundaries and expected request counts. Matching labels cannot prove the
   workload ran. Check the client transcript independently.
5. Review the example policy against the site's available CPU and memory,
   maintenance and mesh requirements, sample size and response budgets.
   Use integers. `min_successes` accepts 20–1,000,000. Choose a finite timing
   bound above for `max_p95_ms`. `max_rate_drop_pct` accepts 0–50. A site's
   available budget must already exclude unrelated work and reserved capacity.

~~~sh
python3 -B -S -m gridcore.advisor policy > "$work/policy.json"
# Review and adjust the policy before assembly.
python3 -B -S -m gridcore.advisor assemble \
  --baseline "$work/baseline.jsonl" --baseline-workload "$BEFORE_WORKLOAD_SHA256" \
  --candidate "$work/candidate.jsonl" --candidate-workload "$AFTER_WORKLOAD_SHA256" \
  < "$work/policy.json" > "$work/change.json"
python3 -B -S -m gridcore.advisor review --text < "$work/change.json"
python3 -B -S -m gridcore.advisor review --expect "$REPORT_SHA256" \
  < "$work/change.json" > "$work/replayed.json"
~~~

For a Kubernetes candidate, add `--nodes "$work/nodes.json"` to `assemble`
for the [saved placement check](#check-whole-pods). Without a node capture
Kubernetes comparisons report missing evidence. Compose needs no node record.

`assemble` freezes the operator's clock in `mog.service-change/v1`. Preserve
the record and an independently retained `report_sha256` from a trusted
recomputation. Review replays at the recorded instant. To check current
freshness, assemble a new record from the original files. Limits are 256 KiB
per record or trial file, 4096 bytes per profile or policy and 2048 bytes per
sample line. The digest covers compact sorted JSON using [MOG's encoder](../lfe/catalog.py),
excluding the report digest itself. It provides consistency only. Protect
evidence, clocks and collection provenance separately.

### Interpret a result

| `mog.service-comparison/v1` | Meaning |
|---|---|
| `hold` | A requirement failed or the evidence conflicts. Resolve the recorded reasons. Preserve the prior release, histories and recovery path. |
| `needs-evidence` | No blocking condition was found in the available inputs. Review the missing trials, archive checks, source identity or node inputs. An illustration alone cannot establish a measured result. |
| `human-review` | The supplied observations met the comparison rules. An independent operator must still verify identity, archive and workload provenance, topology, admission, migration compatibility, restoration and rollback. |

The plan hash with only the API image removed binds the remaining configuration.
A change of mesh revision, credential slot, database image, volume or other plan
field falls outside this workflow. Identical serving sources cannot identify a
base-only or dependency-only upgrade. The tool cannot verify the running image,
real cluster, source of a saved record or correctness of a study. Keep the
original renderer and reader for each revision. An incompatible size definition,
unknown revision or old status without a sample requires new evidence.
No result authorizes a release, automatic remediation or a grid action.

### Budget boundaries

[Sizing](../gridcore/sizing.py) shares declarations with both renderers.
It compares CPU and memory **limits** against the policy. One CPU is 1000 mCPU.
Kubernetes requests are reported separately. Values describe declarations
for one change from a settled installation.

| Target | Planning allowance |
|---|---|
| Compose | One API at 1000 mCPU and 512 MiB. Include an equal database allowance for the PostgreSQL profile. Require a maintenance window and stop-before-start replacement. |
| Kubernetes with SQLite | One API, Recreate, maintenance window and storage fencing. |
| Kubernetes with PostgreSQL | Two APIs, one surge Pod and a separate allowance for two retiring Pods. The operator-managed database, backup and recovery capacity are separate. |
| Istio option | Add 500 mCPU and 256 MiB limits per planned proxy. Include 100 mCPU and 128 MiB extra requests per API Pod. |

Terminating Pods can keep consuming resources. The allowance cannot bound a
stuck or repeated rollout. Check actual quota headroom, placement, Pod overhead,
init containers, injected resources, ephemeral and persistent storage, network
policy, ingress and node loss independently. See [deployment and recovery
drills](private-operations.md#acceptance-drills).

### Check whole Pods

A total budget can hide fragmentation. In `example --case fragmented`, three
nodes offer 2500 mCPU and 1280 MiB each. Together they have exactly 7500 mCPU
and 3840 MiB. Each can fit only one API with its proxy at the declared limits.
All three hosts qualify, but only three of the five planned Pods fit. This
triggers `node-capacity`. The report shows the two counts separately and caps
coverage at the planned count.

A trusted administrator supplies one complete, prefiltered v1 `NodeList` or
`List` for the candidate pool. Keep the original in private custody. The file
must meet the trial file permission rules, with a 4 MiB limit and 1–64 entries.
The [projection](../gridcore/placement.py) reuses the [LF Energy node checks](../lfe/preflight.py).
Require unique names, UIDs and `kubernetes.io/hostname` values, matching Linux
architecture and labels, strict supplemental groups support, readiness and
healthy pressure conditions. Check snapshot age and selector completeness
independently. Partial or unsuitable lists stop assembly.

The private input retains a digest, the plan binding and sorted capacity vectors
capped at the full budget. The report exposes aggregate counts. With one slot
per Pod, check CPU and memory limits plus 128 MiB of application ephemeral
storage per Pod. Require enough distinct capable hosts for the steady replicas
and initial surge spread. An inconclusive packing search or insufficient space
holds the comparison. Only the declared application and proxy resources are
covered. Other Pods, admission overhead, proxy scratch space, topology changes,
retiring Pod placement and CSI availability need separate site checks.
Allocatable capacity is an upper bound before occupancy. No scheduler or live
cluster was queried.

## Optional read-only tools

An operator can launch a separate finite stdio session for one prechecked
record. The operator supplies the path and expected digest out of band. Use a
dedicated unprivileged context with a read-only code tree and record. Deny
network access. Keep secrets, other tenants, the runtime socket, kubeconfig
and container access out of that context. No serving image contains this tool.

~~~sh
python3 -B -S -m gridcore.advisor mcp --record "$work/change.json" --expect "$REPORT_SHA256"
~~~

The [three tools](../gridcore/service_tools.py) reuse [MOG's bounded MCP
protocol](agents.md#tool-contract). `mog_change_summary` takes no arguments.
`mog_change_capacity` and `mog_change_trials` require the returned
`report_sha256`. The model cannot set limits, select files, fetch samples,
change the report or invoke a release. Each session reads a fixed projection
with no process IDs, settings digests, workload IDs, image references or raw
requests. Counts, timing and report digests may still be sensitive. Limit
access and retain the record privately. A tool hint cannot enforce OS isolation.

The [CLI and tool tests](../tests/test_gridcore_advisor.py), [trial checks](../tests/test_gridcore_trials.py),
[comparison tests](../tests/test_gridcore_comparison.py) and [placement tests](../tests/test_gridcore_placement.py) run in the normal
unit suite. With the existing [browser prerequisites](energy-operations.md#credits-and-tests),
run `node tests/browser/service.cjs` for the offline report. The opt-in
[transport lab](../gridcore/transport_lab.py) exercises the real socket on
isolated Linux. The [PostgreSQL recovery drill](../gridcore/replication_lab.py)
also checks that samples retain both failed requests and the successful retry
after readiness returns. These three observations test counter retention.
They are too sparse to establish performance. Existing trust, observability
and release obligations still apply.
