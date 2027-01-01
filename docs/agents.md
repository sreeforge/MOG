# Two sites, one feeder

**Synthetic studies only.** This experiment asks when two sites could move small blocks of demand within one hour. It has no equipment interface, settlement path or operational authority. It needs no model account, hosted API, GPU, broker or cluster. Use CPython 3.10 or newer with SQLite. Build the pinned Linux archives with CPython 3.12.

## See the conflict

~~~sh
python3 -B -S -m agents run --advisor coincident --table
python3 -B -S -m agents run --advisor neighbor --table
python3 -B -S -m agents run --advisor tree --table
python3 -B -S -m agents run --profile withdrawn --table
~~~

The starting meter values are 420, 450, 480 and 450 kWh in consecutive quarter-hours. East and West each have 20 kWh in Q3. Each site chooses one quarter for its block. Q3 leaves that block in place. Moving both blocks conserves the hour's 1,800 kWh. The worst interval still matters.

| East | West | Worst current margin | Interpretation |
|---|---|---:|---|
| Q3 | Q3 | −0.838 A | Unchanged demand exceeds the modeled limit |
| Q2 | Q3 | +1.407 A | East alone fits |
| Q3 | Q2 | +1.407 A | West alone fits |
| Q2 | Q2 | −3.089 A | Both favor Q2 and fail together |
| Q1 | Q3 | +3.647 A | First in the deterministic ranking |

Thirteen pairs fit this example. The preferred pair has a peak bound of 116.353 A against a 120 A limit. These are computed values at fixed study assumptions. No field measurements or control instructions are involved.

## Preserve and inspect a review

Work in the repository root. Use a fresh private directory outside the checkout for each exercise.

~~~sh
umask 077
work=$(mktemp -d)
python3 -B -S -m agents nominate --east 2 > "$work/east.json"
python3 -B -S -m agents nominate --west 2 > "$work/west.json"
python3 -B -S -m agents review --west-file "$work/west.json" \
  < "$work/east.json" > "$work/review.json"
python3 -B -S -m agents report < "$work/review.json" > "$work/pairs.html"
~~~

Open `pairs.html` locally. Choose a cell for the load and the four worst margins in each interval. The page uses local links and CSS. It has no scripts, remote assets or approval button. The JSON includes the proposed and unchanged cases, the reference, every alternative and envelopes indexed by demand. The HTML and table are views. Retain the JSON for replay.

For a single planner, use `nominate --east 2 --west 2` and omit `--west-file`. For two sites supply East on stdin and West in its own file. Missing, reversed, duplicated or inconsistent nominations fail. Nothing is silently filled in. An opted-out site cannot participate by filing a nomination for its original slot.

~~~sh
expected=$(python3 -I -B -S -c 'import json,sys; print(json.load(sys.stdin)["review_sha256"])' < "$work/review.json")
python3 -B -S -m agents replay --expect "$expected" < "$work/review.json"
python3 -B -S -m agents note --expect "$expected" --outcome request-evidence \
  < "$work/review.json" > "$work/note.json"
~~~

The example extracts a digest for convenience. For an independent check retain it through a separate trusted channel at review time. Pass `--expect` to `report` or `replay` to check that copy too. Replaying reconstructs the entire result using the original inputs, including the policy and any model trace. A changed field fails even if the sender recalculates the digest. An attacker who can replace both inputs and the expected value can still substitute a different valid study. No identity or signature is inferred.

An operator can choose `dismiss`, `request-evidence` or `retain-for-study`. The annotation includes the replayed review and cannot alter its status. No response authorizes an operation. A successfully computed hold or rejection exits with status zero. Inspect `outcome` in the JSON. Invalid evidence or a failed replay exits nonzero.

## Use an existing LF Energy study

Use the [configurable study path](lfe.md) with at least one quarter-hour meter (`cds-customer-data` or `rtdip`), an AC solver (`arras`, `power-grid-model`, `powsybl` or `sogno`) and `trolie`. Other projects can be present, including the full catalog. Every supplied receipt must pass the original selection, calculation, architecture and routing checks. Only the reconciled quantities relevant to this decision enter its electrical model. Additional projects contribute to the comparison identity. The agent layer does not run the selected upstream software.

The following commands assume a configured study and its completed JSON Lines receipts. For a first exercise without those files, continue with the built-in inputs.

~~~sh
python3 -B -S -m agents context --study "$study" --records "$records"
python3 -B -S -m agents event --study "$study" --records "$records" > "$work/event.json"
python3 -B -S -m agents run --event-file "$work/event.json" --event-id "$comparison" \
  --advisor retry > "$work/from-event.json"
~~~

Use the original comparison's independently retained `comparison_sha256` for `comparison`. The event is the canonical payload used by the [outbox](lfe.md). Preserve bytes exactly. Reformatting it or adding a newline invalidates the payload. Use the same source and scenario arguments on all later commands, including review, note, report and replay. For a study without an event, use `--study` and `--records` throughout. The default `example-inputs` path and the checked `study-match` path have different identities even if their numbers agree. Neither authenticates a meter or a worker.

## Understand a decision

1. **Freeze the problem.** A trusted caller chooses the source, simulated age and consent profile. The digest binds the study, comparison where present, numeric inputs, policy version, role eligibility and any hold. No model supplies paths, freshness or permissions.
2. **Propose.** A joint planner names two slots, or each site names one. Proposals can come from local classifiers, manual files or a host. Provenance labels are untrusted. A proposal confers no decision authority.
3. **Check independently.** The reviewer considers all 16 pairs, conserves energy, respects opt-outs and checks the four intervals against all 21 integral offsets from −10 to +10 kWh. Bounds apply independently to each interval, so checking each interval covers the full Cartesian uncertainty set for these separable constraints. This shortcut would not generally hold for storage dynamics or correlated ramp limits.
4. **Compare.** Rank feasible pairs by worst current in mA, then fewest changes, then East and West slot numbers. Report every veto and the unchanged case. `review` means an exact match, `alternative` a lower-ranked feasible proposal, `rejected` a specific veto with another feasible pair, and `hold` an unmet prerequisite, abstention or no feasible pair. A reference shown alongside a hold is never substituted for the proposal.
5. **Replay.** Reconstruct the result outside the agent session from the same evidence. Keep the source, review, human response and model inventory separately. Refresh expired inputs by starting a new study.

Test `--profile east-only` to restrict West to Q3. `withdrawn`, `manual`, `unreconciled` and `revoked` withhold all comparisons. `--age-s 301` exceeds the simulated 300 s limit. The clock never advances within a session. An operator must retire the session when the actual context changes. No real-time revocation service or consent registry runs here. `--alternate` uses a stressed fixture. `--advisor unavailable` exercises an unavailable model.

The [independent calculation](../agents/screen.py) assumes a balanced radial two-bus system with positive demand, fixed reactive power, source impedance of 120 + j160 mΩ and a 200 A line rating. The effective current limit is the lower of the line and study limits. The solution uses the higher-voltage root, rounding voltage down and current up using integer square roots. Compare the result to the 0.95–1.05 per-unit band. For these loads and impedances the receiving voltage cannot exceed the nominal sending voltage. Active and reactive limits apply to the receiving load. Values outside the supported meter range, a missing root and negative margins veto a choice. The check omits phase imbalance, losses in flexible devices, protection, stability, topology changes, uncertainty in the feeder itself and contingencies. No general grid feasibility claim follows.

## Compare models

`neighbor` is 1-nearest-neighbor with Manhattan distance. `tree` uses a depth-three classification tree with rational Gini costs, a minimum of four examples per leaf and fixed tie breaks. Both learn low-peak labels on 64 generated shapes. Their features are the differences between Q1, Q2, Q4 and Q3. Neither training label accounts for feeder limits or permissions. Both abstain beyond 60 kWh total distance to the closest training example. `retry` checks a neighbor nomination and allows one replacement after a veto. The replacement minimizes peak demand among the remaining consent-compatible choices. It still faces the full independent check. No external nomination is rewritten.

~~~sh
python3 -B -S -m agents evaluate > "$work/evaluation.json"
python3 -B -S -m agents run --trial 14 --advisor retry --table
~~~

The public benchmark crosses 64 unseen load shapes, three current ratings and two participation profiles. There are 384 cases, of which 181 have a feasible pair. The other 203 cannot be solved by choosing a different pair. Use it for repeatable regression checks. It is public and unsuitable for a blind assessment.

| Advisor | Exact reference | Other feasible | Vetoed | Abstained |
|---|---:|---:|---:|---:|
| Unchanged | 76 | 52 | 53 | 0 |
| Both choose Q2 | 0 | 57 | 124 | 0 |
| Neighbor | 135 | 20 | 24 | 2 |
| Tree | 122 | 34 | 23 | 2 |
| Neighbor with one retry | 159 | 20 | 0 | 2 |

Each row above uses only the 181 feasible cases. Across all 384, the two classifiers picked the same pair 336 times. The checker vetoed 196 of those agreements, including 14 cases in which another pair was feasible. Agreement does not justify skipping the independent check.

For an external planner, generate one fixed configuration per `--trial` from 1 through 384. Use the same `--host` and `--inventory` throughout. Save the structured result of `mog_nominate` for each answered case, one JSON object per line. Do not include a chat transcript or the JSON-RPC envelope.

~~~sh
python3 -B -S -m agents score --host hermes --inventory "$inventory" \
  < "$work/nominations.jsonl" > "$work/score.json"
~~~

The input can be sparse and out of order. Missing responses count as unanswered over the whole suite. A duplicate, foreign context, changed host, mismatched inventory, non-planner or invalid pair fails the entire submission. A model inventory digest is a nonzero 64-character lowercase SHA-256 reference to a record maintained outside MOG. Record client and harness releases, model and weight identity or hosted revision, inference settings, instruction and tool versions, routing, usage rights and test conditions. Keep credentials out of that record. Matching a digest proves no identity or execution history. Use fresh withheld cases and an independent evaluator for a real model selection.

### Compare two planners

Give both hosts the same trials. Keep their nominations in different files. The left submission goes to stdin. Use independently retained host and inventory values for each side.

~~~sh
python3 -B -S -m agents compare --host hermes --inventory "$inventory" \
  --other-host openclaw --other-inventory "$second_inventory" \
  --other-file "$work/second.jsonl" < "$work/nominations.jsonl" > "$work/comparison.json"
~~~

MOG scores both raw submissions again. The output identifies each score by digest and gives two tables, one over all 384 trials and one over the 181 with a feasible choice. In `outcomes` the outer keys identify the left result and the inner keys identify the right. `both_answered` excludes missing responses. `same_pair` counts identical nominations and `same_veto` counts identical nominations that failed. `avoidable_veto_trials` lists those common failures where at least one pair fit. Replay the numbered trials to inspect what the pair missed. Giving both sides the same inventory can also test repeatability.

## Review a service change

The [service comparison tools](service-review.md#optional-read-only-tools)
use a separate session with one frozen report. They cannot query an active
server or nominate a change. Keep the service socket and identity bundle away
from the host. The synthetic feeder tools below retain their original scope.

## Connect a host

Run the tools only in a clean, disposable host with the MOG files available locally. The default interpreter is `/usr/local/bin/python3` and the script is `/opt/mog/agents/entry.py`. For a local checkout specify absolute paths visible **inside that host**. Use trusted, read-only paths without spaces or shell expansions.

~~~sh
python3 -B -S -m agents config --host openclaw --role east > "$work/openclaw.json"
python3 -B -S -m agents config --host hermes --role west > "$work/hermes.json"
python3 -B -S -m agents config --host hermes --role planner --trial 14 --inventory "$inventory"
~~~

| Host | Registration | How to check the installed host |
|---|---|---|
| [OpenClaw](https://docs.openclaw.ai/tools/mcp) | Merge `mcp.servers.mog` in an isolated profile. The tool filter includes only the selected role's tools. | `openclaw mcp doctor mog --probe` |
| [Hermes](https://hermesagent.com/docs/user-guide/features/mcp) | Merge `mcp_servers.mog` into the lab's `config.yaml`. JSON is a flow-style YAML input. | `hermes mcp test mog` |
| [NemoClaw v1](https://docs.nvidia.com/nemoclaw/v1/agents) | `nemoclaw-openclaw` or `nemoclaw-hermes` prints the sandbox-local `agent.mcp` fragment. Use the matching native harness and prepared image. | Inspect `nemoclaw plan` in an isolated target after independent review. |

Preserve the rest of the host configuration. Do not overwrite a production profile, merge untrusted settings, enable unrelated tools, give the host a cluster credential, expose process secrets or mount the original study directory writable. Keep only synthetic data in this environment. If an approved event is available, add `--event-file /fixed/path/event.json --event-id "$comparison"` to the registration generator and make that exact file readable inside the host. No path enters a tool call.

### Tool contract

Each invocation of `python3 -I -B -S /opt/mog/agents/entry.py mcp --host hermes` serves one [MCP stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio) session. An external client manages process lifetime and deadlines. The server supports discovery with the 2026-07-28 request metadata and negotiated initialization for 2025-11-25, 2025-06-18 and 2025-03-26. Limit each session to 128 messages, 32 calls and 16 KiB per input line. A new process resets those budgets. Enforce aggregate limits at the host boundary.

| Tool | Accepted arguments | Returned evidence |
|---|---|---|
| `mog_context` | Empty object | The frozen projection and role, or a hold without readings |
| `mog_suggest` | `context_sha256`, optional `classifier` of `neighbor` or `tree` | A tentative choice, model description and trace, or abstention |
| `mog_nominate` | `context_sha256` and exactly the role's slot names | Untrusted nomination for offline review |
| `mog_compare` | Planner only, `context_sha256`, `east` and `west` | The joint study row and vetoes for a hypothetical pair |

Only integer slots 1 through 4 are allowed. A site can nominate only itself and receives no other site's proposed slot. West under `east-only` gets a hold. The file reviewer also rejects a separate West nomination, including a request to remain at Q3. A planner can still compare a joint choice with West fixed at Q3. The matrix describes the physical choices and allowed moves. The verdict also checks who participated. The shared input describes aggregate synthetic demand. No tool accepts free text, commands, targets, workload definitions, equipment identifiers or decisions.

For a planner, ask the host to read the context, stop on a hold, get a suggestion, compare it, and return the nomination object only if the comparison and the requested exercise warrant it. Save the structured content separately and pipe it to `agents review` with the original scenario. A separate reviewer must reconstruct the result even if the assistant says it succeeded. Never use model prose as evidence.

### Prepare a NemoClaw v1 lab

NemoClaw manages a selected harness. The configuration here targets the v1 Agent Configs format. A sandbox image needs a compatible Fabric harness, its original startup and metadata, CPython with SQLite and the MOG files. The reviewer image alone cannot serve as a harness.

~~~sh
python3 -B -S -m agents sandbox --host nemoclaw-hermes \
  --uid "$fresh_uuid_v4" --image "$pinned_fabric_image" \
  --endpoint "$approved_https_base" --model "$model_id" > "$work/agent.yaml"
~~~

Use a new canonical UUIDv4 for each isolated deployment. The endpoint must be a reviewed HTTPS base ending in `/v1` without credentials. The provider uses an OpenAI-compatible API. The document names `MOG_LAB_INFERENCE_KEY` by reference. It never reads the credential. The default target is Docker. A native [CLI export](https://github.com/NVIDIA/NemoClaw/blob/v0.1.3/docs/reference/cli.md) for a Docker configuration can be inspected with `nemoclaw export "$work/agent.yaml" --format hcl --output "$work/agent-tofu"`.

For the [managed Kubernetes target](https://docs.nvidia.com/nemoclaw/v1/kubernetes), add `--cluster-context "$lab_context"` to the generator. It emits a development authentication profile with separate references to `MOG_LAB_KUBECONFIG` and `MOG_FABRIC_IMAGE_METADATA` for the operator-side tooling. Check the vendor prerequisites, image metadata for the derived image, node architecture, gateway isolation, provider access and identity in a dedicated lab. Managed Kubernetes does not use the Docker HCL export path. MOG never applies these settings. A configured endpoint does not grant network access or establish inference quality.

## Package the reviewer

The build uses the same digest-checked Linux Python base and OCI layout as the LF Energy recipes. The runtime contains the reviewed Python source, study definitions, recipe and code fingerprints, and license. No hosted model or upstream agent runtime is installed. Use a private, existing directory outside the checkout.

~~~sh
arch=arm64
python3 -B -S -m agents.deploy fetch-base --arch "$arch" --cache "$work/cache"
python3 -B -S -m agents.deploy image --arch "$arch" --cache "$work/cache" \
  --output "$work/reviewer-$arch.tar" > "$work/image-$arch.json"
~~~

`fetch-base` explicitly acquires the pinned public base. Skip it with a previously verified compatible cache. `image` builds offline and refuses to replace an existing file. Repeat with `arch=amd64` for that platform. Retain the metadata, verify the archive digest before import, and confirm the local runtime resolved the expected platform manifest. The label in the archive is for local transport. Use the immutable manifest digest when preparing the cluster reference.

For example, after checking the digest, load the OCI archive with rootless Podman on matching Linux. Use a dedicated disposable storage area. Set `tag` from the verified metadata and check image identity before running.

~~~sh
podman load -i "$work/reviewer-$arch.tar"
podman run --rm --pull=never --network=none --read-only --cap-drop=all \
  --security-opt=no-new-privileges --user=65532:65532 --cpus=1 --memory=256m \
  "$tag" run --advisor coincident --table
~~~

For an optional combined host image, `python3 -B -S -m agents.deploy host-recipe --image "$image" --base "$host_base"` prints a two-stage Containerfile. Use matching platform images already verified and available locally, a clean destination `/opt/mog`, a restricted non-root host with Python 3.10+ and SQLite, and an empty build context. This recipe copies only the study files. It preserves the harness startup. Review the assembled image, generate any required vendor metadata, verify the final digest and use that new image for the host configuration. A host with writable access to its copy cannot be a trusted reviewer.

### Suspended Kubernetes Job

Set `image` to the checked reviewer reference in the form `registry.example.org/lab/reviewer@sha256:<64 lowercase hex digits>`. A name alone cannot prove image identity. The namespace name depends on the image, architecture and plan. Choose a new disposable environment or verify the previous namespace has been retired.

~~~sh
python3 -B -S -m agents.deploy job --image "$image" --arch "$arch" \
  --nomination "$work/east.json" --nomination "$work/west.json" > "$work/job.json"
python3 -B -S -m agents.deploy check-job --image "$image" --arch "$arch" \
  --nomination "$work/east.json" --nomination "$work/west.json" < "$work/job.json"
~~~

Supply `--advisor retry` in place of the two files for a local model, or one `--nomination` for a joint planner. Supply the same input selection, profile and simulated age used during nomination. `check-job` compares the received List against a fresh rendering from independently supplied inputs before admission. Use the original suspended document before any API server defaults are applied.

The List contains a restricted namespace, deny-all network policy, service account without a token, an unbound read-only role, limits, quota, an immutable ConfigMap and a suspended Job. The worker verifies the plan digest, recomputes the expected review and exits. A plan is limited to 384 KiB. ConfigMaps and logs are visible to authorized cluster readers. Never include real grid information or credentials.

Use only an approved disposable cluster with effective network policy, enforced pod security, a matching Linux node, the exact preloaded image and an independent workload admission process. The Job requests one CPU, 256 MiB memory and 256 MiB ephemeral storage. It uses no init container, service, persistent storage or retry. The deadline after release is 60 seconds. Verify the effective Pod and image before trusting results. Review the proposed List with the cluster administrator, use server-side dry run where supported, stage the namespace and restrictions first, then authorize release separately. Capture only the completed worker's JSON output, replay against the original evidence, and verify the expected digest from a trusted copy before removing the test namespace. Neither the reviewer nor its generated manifest grants permission to release a Job.

## What the tests cover

~~~sh
python3 -B -S -m unittest tests.test_agent_decision tests.test_agent_tools tests.test_agent_deploy
~~~

The tests cover model determinism, independent complex-number AC comparisons, consent, conflicting roles, replay, event verification, protocol framing, configuration generation, job reconstruction and negative cases. The public suite uses synthetic fixtures and makes no external requests. Treat live model behavior, agent-host isolation, cluster admission, field validation, regional obligations and operator acceptance as separate qualification tasks.
