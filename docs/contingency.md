# Single-outage study

Run this from a trusted MOG checkout on a physical server or workstation with Python 3.10+. The standard-library path runs on CPU. No account, agent, database or network connection is required.

~~~sh
python3 -B -S -m contingency
~~~

The command prints a table and exits. For a [single container](#one-container), use either the reference image or the image with a numerical check. Both use the same command and study. There is also a [Kubernetes handoff](#kubernetes-handoff).

**Planning exercise only.** This is a fixed, invented two-node system. No field data, controls, real site identifiers or untrusted models are accepted. No result or human response represents engineering approval, reliable operation or compliance.

## Reading the result

Source 21 feeds node 11. Circuits 31 and 32 connect that node in parallel to node 12. Load 41 at node 12 combines compute, cooling and auxiliary demand. Each of three profiles starts intact, then separately omits circuit 31, circuit 32 or source 21. The three auxiliary samples make 36 snapshots. Omissions never accumulate.

For the default 100% profile, compute draws 1,200 kW. Cooling adds 300 kW and base auxiliary demand adds 300 kW. The reactive demand stays at 650 kvar. Omit circuit 31 and look at the remaining 110 A circuit.

| Auxiliary kW | Requested kW | Transport gap kW | Circuit 32 current A | Comparison to rating |
|---:|---:|---:|---:|---|
| 250 | 1,750 | 0 | 109.630 | Below |
| 300 | 1,800 | 0 | 112.430 | Above |
| 350 | 1,850 | 0 | 115.241 | Above |

The screen has the same answer in all three cases. The current flag changes. A flag invites review of the input, rating and model. An unflagged sample supplies no assurance of safety. For the 120% profile at base auxiliary demand the same omission gives a 200 kW gap. The AC calculation still evaluates the full 2,100 kW request. It makes no choice about which loads could be served.

The table shows peak line loading at low, base and high auxiliary demand. The voltage, load and gap columns refer to the base sample. A star marks a change in any flag across samples. Losing source 21 leaves the entire demand unsupplied under the screen assumptions. Voltage, current and losses are unavailable. No island solve is attempted.

Use a new owner-only directory **outside the checkout** on a trusted single-user machine. The following examples use a POSIX shell. Keep every output, including truncated or failed attempts, in a different file. Check exit status before interpreting redirected output.

~~~sh
umask 077
work=$(mktemp -d)
work=$(cd "$work" && pwd -P)
python3 -B -S -m contingency plan > "$work/inputs.json"
python3 -B -S -m contingency run --format html > "$work/comparison.html"
python3 -B -S -m contingency run --format json > "$work/result.json"
python3 -B -S -m contingency run --compute-kw 1400 --spread-kw 100
~~~

Open the HTML file locally. It contains a current plot, all comparisons and a disclosure with all 36 samples. It has no script or external assets. JSON includes the scenario, assumptions, input digests, cuts, line margins, receiving voltages, flags and changes relative to the intact and 100% compute cases. The plan includes the actual directed arcs and electrical input documents, including source-loss snapshots explicitly excluded from the solver. No supplied file is interpreted as a solver model.

## One container

Use a verified OCI archive preloaded on matching Linux. For local assembly, use CPython 3.12 and a reviewed cache. `arch` is `arm64` or `amd64`. Use separate working directories for different targets. Set `method=reference` for the small CPU image. Set `method=pgm` to include the two locked numerical wheels.

~~~sh
arch=arm64
method=reference
cache="$work/cache"
~~~

If preparing a cache on a separate authorized networked machine, first review [the pinned inputs](lfe.md), the [Python bases](../lfe/bases.json), [AMD64 substitutions](../lfe/amd64/inputs.json), [two wheel pins](../lfe/locks/power-grid-model.json) and their licenses. Only the following optional acquisition commands need network access. Choose one and skip both if the cache already exists.

~~~sh
# Python base only, reusing the existing base acquisition tool
python3 -B -S -m agents.deploy fetch-base --arch "$arch" --cache "$cache"

# Or the Python base plus both numerical wheels
python3 -B -S -m lfe fetch power-grid-model --arch "$arch" --cache "$cache"
~~~

On the offline machine, use a cache path under the same trusted owner's control. These commands assemble an image and independently rebuild it for a byte comparison. The checker needs temporary space beside the archive. The builder refuses an existing destination. Keep the receipt, source revision and license review outside Git.

~~~sh
python3 -B -S -m contingency.deploy image --arch "$arch" --method "$method" \
  --cache "$cache" --output "$work/study.tar" > "$work/image.json"
python3 -B -S -m contingency.deploy check-image --arch "$arch" --method "$method" \
  --cache "$cache" --archive "$work/study.tar" > "$work/verified.json"
~~~

The receipt lists the platform, base, application files, wheel digests, archive, index, manifest and local transport tag. Inspect it against separately trusted inputs. A matching rebuild cannot authenticate its supplier. Use approved offline transfer and a dedicated disposable image store. After import, confirm that the tag resolves to the expected platform manifest in that store. Set `tag` to that verified local reference.

~~~sh
podman load -i "$work/study.tar"
# Inspect the imported image identity before proceeding with the verified tag.
podman run --rm --pull=never --network=none --read-only --read-only-tmpfs=false \
  --cap-drop=all --security-opt=no-new-privileges --user=65532:65532 \
  --cpus=1 --memory=256m --pids-limit=64 "$tag"
~~~

This is an example for rootless Podman with working cgroup delegation. Keep the runtime's syscall filter enabled. Require independently enforced CPU, memory, process, time and storage limits. Use no host mounts, credentials, devices or published ports. Confirm the actual runtime settings and group membership. See [runtime evidence boundaries](runtime-check.md). The local entry point checks the nonroot UID and GID, a read-only root, loopback-only networking and empty capability masks, and sets no-new-privileges. The launcher, runtime, kernel and physical host remain trusted. The local check does not verify a syscall policy or the absence of mounts.

With no arguments the image uses the built method. Supplying new arguments replaces its default command. For example, append `run --method pgm --format events` after the verified tag to capture numerical observations from the solver image. Use the explicit method on every new run or submission. Requesting `pgm` in the reference image or through the host CLI withholds the computation. The isolated worker alone supplies the solver. Replaying numerical records on the host needs no numerical libraries.

## What each calculation means

The [model](../contingency/model.py) starts from the [loaded radial fixture](electrical.md). Both nodes are rated at 10 kV line-to-line at 50 Hz. The voltage source has a 1 pu reference and a finite 500 MVA short-circuit level with R/X of 0.75. The second line and site demand are invented additions. No electrical parameters are inferred from Harbor or from an external description.

| ID | Assumption in the screen | Assumption in the AC model |
|---|---|---|
| 21 | 4,000 kW source cap | Finite source impedance of 0.12 + j0.16 Ω |
| 31 | 2,500 kW transfer cap | 0.40 + j0.30 Ω in series, 200 A rating |
| 32 | 1,900 kW transfer cap | 0.60 + j0.45 Ω in series, 110 A rating |
| 41 | One demand sink | Three-phase constant power, minimum receiving voltage 0.95 pu |

Choose central compute demand from 800 through 1,600 kW in steps of 20. The three profiles take 80%, 100% and 120% of that value. Cooling changes with compute at a fixed 1:4 ratio. Only the auxiliary term changes within a profile, by minus, zero and plus the chosen spread of 25, 50 or 100 kW around 300 kW. This is a sensitivity exercise. The spread has no assigned probability, confidence level or guarantee of enclosing field conditions.

1. **Screen.** The [maximum-flow calculation](../capacity/study.py) gives an upper bound on served kW under the independent directed caps. The reported gap is requested demand minus that bound. Each cut certifies the bound within this graph. The caps are independent assumptions, with no conversion from ampacity. The screen omits losses, voltage, phase angles and reactive power.
2. **Reference.** Every connected sample proceeds to the [balanced AC calculation](../contingency/study.py), including any with a gap. For parallel, shunt-free impedances, `1/Zeq = Σ(1/Zi)`. MOG uses the [two-bus high-voltage solution](../electrical/radial.py), restores branch current with `Ii = I × Zeq / Zi` and uses the conjugate of the same ratio for complex power. Line loss covers the circuits only. The omission of 32 at the default base load recovers the existing single-line electrical fixture.
3. **Optional numerical evidence.** The [adapter](../contingency/native.py) uses Power Grid Model 1.13.262 and NumPy 2.3.5 from MOG's existing pins. It validates and round-trips each full connected input, then runs symmetric Newton–Raphson at error tolerance 1e-10, capped at 30 iterations. It checks energized component IDs, both bus voltages, source and load P/Q, and individual terminal currents, loading, signed P/Q and net losses. Absolute comparison tolerances are 0.0001 V, 1e-7 pu, 0.00001 A, 0.02 W and 0.02 var. The flag sets must agree even within tolerance. A failure withholds the whole report. There is no fallback to an unchecked result.
4. **Review.** The report displays the reference results and labels any numerical match. The two methods share the same physical assumptions. Agreement tests implementation consistency. It cannot validate the network, ratings or operation. No phase imbalance, weather, thermal dynamics, protective response, frequency stability, switching sequence, cascading outage or restoration is represented.

Current flags compare against the line rating and voltage flags against the floor, before rounding. Equality does not trip a flag. JSON uses integer mA, W and parts per million of rated current or voltage. The comparisons report changes in peak loading in parts per million, so 10,000 corresponds to one percentage point. Individual rounded losses need not sum to the rounded total.

Power Grid Model uses [MPL 2.0](https://github.com/PowerGridModel/power-grid-model/blob/889ed216b32b4372e2effd56237cfd710a8bb951/LICENSE). Review [NumPy's license](https://github.com/numpy/numpy/blob/v2.3.5/LICENSE.txt), bundled native components, the base and any source and notice obligations before redistribution. This repository includes no numerical wheels or runtime images.

## Submit, observe and replay

`run --format events` emits the same record as a separate submission and execution. It writes compact JSON Lines to stdout and flushes each event. The CLI never launches a persistent queue or resumes abandoned work by itself.

~~~sh
python3 -B -S -m contingency submit > "$work/submission.jsonl"
python3 -B -S -m contingency status < "$work/submission.jsonl"
~~~

Check the request and compare `study_sha256` with the separately retained plan. Keep `head_sha256` from submission as `submitted`. Use the expected digest from a trusted record at each step. Values derived only from an incoming file cannot identify its sender.

~~~sh
python3 -B -S -m contingency execute --head "$submitted" \
  < "$work/submission.jsonl" > "$work/execution.jsonl"
python3 -B -S -m contingency status < "$work/execution.jsonl"
~~~

Use the saved completion head as `completed`. Replay recomputes the input, screen, electrical reference, every reported row and final result. For `pgm` it compares the saved numerical projection with the recomputed reference. Replay makes no inference about which system produced the observations. Use `--expect-study` to require an independently supplied plan digest on any command.

~~~sh
python3 -B -S -m contingency replay --head "$completed" --format html \
  < "$work/execution.jsonl" > "$work/replayed.html"
~~~

After inspecting the report, set `result` to the result digest printed there. An explicitly chosen response appends one event while preserving the calculation. This example requests an independent check.

~~~sh
python3 -B -S -m contingency review --head "$completed" --result "$result" \
  --decision defer --reason independent-check \
  < "$work/execution.jsonl" > "$work/reviewed.jsonl"
python3 -B -S -m contingency status < "$work/reviewed.jsonl"
~~~

| Decision | Permitted reason |
|---|---|
| `acknowledge` | `limitations-read` |
| `challenge` | `assumptions`, `numerical-evidence` or `dependencies` |
| `defer` | `independent-check` or `missing-evidence` |

The actor label is a local placeholder. The decision is visible in `status`. Replaying a reviewed record reproduces the original calculation unchanged. No response grants permission. Different copies of a file can fork. The record has no trusted clock, authenticated reviewer, exclusive lock, protected storage or signature. Protect original bytes and heads separately and retain runtime identity, timestamps and any conflicting attempts outside this tool.

### Interruption and withholding

The normal sequence is `submitted`, `started`, `screened`, 36 ordered `sample` events and `completed`. Only a complete, consistent result can be reviewed. `status` shows the last observed event. Check liveness separately. A valid prefix is useful evidence even if the process died. A handled calculation failure records `withheld`. A killed process may leave no terminal event. Check the process exit code too. A nonzero exit, missing completion, conflicting records or unknown provenance calls for investigation.

If the first attempt is incomplete or withheld, establish separately that it has stopped, inspect the cause and retain the original record. Set `observed` to its verified last complete event digest. A human can request one full rerun against the unchanged snapshot.

~~~sh
python3 -B -S -m contingency retry --head "$observed" \
  < "$work/interrupted.jsonl" > "$work/second-attempt.jsonl"
~~~

Use the corresponding isolated image with interactive stdin for numerical attempts. The second record includes the first attempt and the new events. No intermediate calculation is trusted or reused. An intact submission goes to `execute`. A completed run, two started attempts or a reviewed result cannot be retried in that record. A changed request or code inventory requires a new study. Keep partial final lines as evidence and reject damaged input. Never combine or silently repair different job logs.

Records are bounded to 384 KiB, 4,096 bytes per line and 80 events. The compact canonical form uses the [existing bounded JSON codec](../lfe/catalog.py) and LF endings. Do not pretty-print, normalize, timestamp or merge logs. Each digest covers the sequence, attempt, previous digest, event type and data. Raw floating-point measurements can differ across CPUs even when the reference presentation and all comparisons agree.

## Kubernetes handoff

Use the same build with a preloaded, independently verified Linux platform manifest. There is no registry client, cluster discovery or deployment in these commands. Set `image` to the approved full reference such as `registry.example.org/lab/study@sha256:…` with the actual 64-digit manifest digest. The outer OCI index and local tag identify different objects. Compare against the matching archive first.

~~~sh
python3 -B -S -m contingency.deploy check-image --cache "$cache" \
  --arch "$arch" --method "$method" --archive "$work/study.tar" \
  --image "$image" > "$work/platform.json"
python3 -B -S -m contingency.deploy job --arch "$arch" --method "$method" \
  --image "$image" > "$work/draft.json"
python3 -B -S -m contingency.deploy check-job --arch "$arch" --method "$method" \
  --image "$image" < "$work/draft.json"
~~~

Pass the same `--compute-kw` and `--spread-kw` to both Job commands for a non-default study. The checker reconstructs every object from separately supplied arguments. It rejects any altered object. By itself it checks image reference syntax and does not verify archive contents, admission or cluster state.

The draft contains a Namespace with restricted Pod Security labels, deny-all NetworkPolicy, token-disabled ServiceAccount, unbound read-only review Role, LimitRange, ResourceQuota and one suspended Job. The worker needs no API permissions, volumes or network access. It requests and limits one CPU, 256 MiB memory and 256 MiB ephemeral storage. The Job sets one completion, one parallel worker, a 60-second active deadline and zero retries. It binds the architecture and expected study digest, disables pulling and requires a read-only root, no privilege escalation, dropped capabilities, strict supplementary groups and runtime-default seccomp.

This draft is separate from the [LF Energy release process](lfe-controls.md). It has no automatic approval or admission controller. Before any operator-authorized trial, check actual admission and group handling, default syscall filter, image resolution, permissions and denial of traffic with the selected CNI. Network policy requires an enforcing plugin. The cluster process checks filter mode, groups and absence of the service-account directory. It cannot verify the CNI, actual syscall rules or scheduler policy. See [Kubernetes security context](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/) and [network policy limitations](https://kubernetes.io/docs/concepts/services-networking/network-policies/).

Capture the original stdout of each distinct attempt with its Job and Pod UIDs, image identity, termination state and exit code. Archive each independently. Compare the expected study digest, verify the completed transcript and use the human review path above. A [Kubernetes Job](https://kubernetes.io/docs/concepts/workloads/controllers/job/) can start a program more than once. A line split, missing event, unexpected log text, unknown attempt, conflicting result or collector failure must hold review until resolved. Never infer completion solely from a Job condition.

## Repeatable checks

~~~sh
python3 -B -S -m unittest discover -s tests -p 'test_contingency*.py' -v
~~~

The [study tests](../tests/test_contingency.py) exercise every allowed numerical pair, compare with an independent per-phase iteration and reject unsupported topology. The [journal tests](../tests/test_contingency_journal.py) cover interrupted prefixes, rewritten records, dependency failure, nonconvergence, bounded recovery and human responses. The [packaging tests](../tests/test_contingency_deploy.py) check the application allowlist, isolated invocation, archive verification and drift in the Job. These are offline tests with fabricated numerical observations and a fixture base. Qualification of real packages, runtime enforcement, hardware and any cluster requires separate evidence.
