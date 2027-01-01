# Operate the synthetic planning lab

Choose a path. They use the same validated input and CPU planner.

| Need | Minimum path | Boundary |
|---|---|---|
| Offline studies and portable evidence | [Python command](energy.md) from a trusted checkout | Reads local input, writes standard streams, runs no service |
| Editable site, saved designs and human review | [Opt-in workspace](energy.md#browser-walkthrough) with SQLite | Single instance. The local development listener gives every local caller one demo identity |
| Private team access | [Hosted workspace](private-operations.md) with enforced client certificates | One tenant per service. SQLite volume or PostgreSQL extension. Separate operator credentials and infrastructure required |
| Isolated computation | [Finite Linux worker](#one-offline-worker), optionally a [suspended Job](#kubernetes-handoff) | No web listener, database, installer, remote input, equipment access or registry client in the study command |

All data must be synthetic. Keep files, archives and databases outside the source tree.
A worker accepts data with a fixed shape. It cannot select a new model executable. The
workspace never launches a container or reaches a cluster. No live integration, cluster
admission, security certification, operating clearance or engineering signoff is implied.

## Threat model and host responsibilities

Expect malformed inputs, replayed requests, stale evidence, simultaneous reviewers,
untrusted worker output and accidental data disclosure. Protect tenant data, session
secrets, assessment clocks, record history and worker identity. Trust the reviewed
checkout, host administrator, filesystem, OS, Python runtime, browser, local clock and
external identity provider. SQLite and hashes cannot defeat a compromised host, prove
the origin of an uploaded statement, detect deletion of a complete history and its
anchors, or supply immutable external retention.

* Use a dedicated unprivileged account, local private directory owned by that account
  (0700), umask 077 and a fresh database. Require trusted ancestors, local filesystem
  locking, adequate space, owner-only access and protected backups. Reject unrecognized
  schemas and ambiguous database links. Never open an arbitrary uploaded SQLite file.
* The example server uses [wsgiref](https://docs.python.org/3/library/wsgiref.html)
  on 127.0.0.1 only. It is for a trusted user on an isolated machine. Do not share
  or proxy this listener. The transfer-only command remains the default.
* A custom embedded host can instantiate [energy.api.Application](../energy/api.py)
  once with `path`, one HTTPS `origin`, server-owned `grants` and an optional
  `case_limit`. The host must authenticate each request, set `REMOTE_USER` from
  trusted server context and supply `subject -> (tenant, role)`. Strip untrusted
  identity metadata. Validate host, scheme, TLS, body size, timeouts and permitted
  origins at the boundary. HTTP identity headers cannot supply the principal.
* Use unique, non-recycled subjects. Call `replace_grant` to invalidate sessions
  before removing or changing a grant. Session secrets are opaque. Cookies are
  HttpOnly and SameSite Strict, with Secure on the HTTPS path. Idle timeout is
  900 seconds and lifetime is 28,800 seconds. Successful authentication touches
  the session. The shared per-tenant, per-actor limit is 60 requests per UTC minute
  with logout available separately. This is no substitute for host admission,
  concurrency and resource controls.
* The SQLite writer and grant changes share one process lock. Reads also write
  audit or session state. Use a single application instance and bound the request
  queue outside it. Multi-process authorization, high availability, encrypted
  storage, external audit custody and production identity services are separate
  work for this embedded profile. The [private service](private-cloud.md) adds a
  PostgreSQL planning path and a separate [review feed](private-cloud.md#review-notifications).
* Reader access includes the tenant's history IDs, creation times, checked summary
  facts, paths, evidence state, review count, pending status and digests. In the
  reader view, **Recheck brief** loads the latest verified revision and current
  holds. Refreshing the history alone only updates the list. A prior challenge
  can exist with no pending response. Readers cannot see who responded or how.
  Analysts can see **all** planning cases in their tenant, add annotations and
  export sensitive records. Advisors have no planning access. Use separate
  workspaces for independent security domains.
  There is no finer per-asset policy. Pseudonymous actor hashes can be linkable.
  Authorize and protect every export and offline copy as carefully as the source.

## Planning API

Enable the extension explicitly. Reuse the [transfer session protocol](transfer.md).
Send `POST /v1/session` with `{}`, exact Origin and Host, `Content-Type: application/json`
and a bounded Content-Length. Keep the returned cookie and check `energy` and `role`.
For subsequent POSTs also send `X-CSRF-Token` from `csrf`. No query string, transfer
encoding, cross-origin access or redirects are needed. End with `POST /v1/logout` and `{}`.
The public shell at `/energy` contains no saved data.

Paths below are relative to `/v1/energy`. IDs are 32 lowercase hex characters. The
default body limit is 2,048 bytes. Send a unique `Idempotency-Key` of 16–80 ASCII
letters, digits, underscores or hyphens for **create and review**. Reuse the same key
only for the identical operation after an uncertain response.

| Method and path | Grant | Request and result |
|---|---|---|
| GET `/examples`, `/schema` | Analyst | Editable examples, trusted time, calendar directory, limits and support tiers, or the input JSON Schema |
| POST `/calendar` | Analyst | `time` plus `count` returns the selected UTC and local periods |
| POST `/validate` | Analyst | Up to 60 KiB of v1 request. Returns checked request, missing fields and current source holds without saving a study |
| POST `/cases` | Analyst | Same input. Captures a study, including valid held results, and returns ID, artifact, case, graph, checked brief and acknowledged head |
| GET `/cases` or `/cases/before/{id}` | Analyst or reader | Up to 20 history rows and next `before` cursor or null. Only analysts get tenant usage totals. Listing does no study replay |
| GET `/cases/{id}` | Analyst | Recomputes study and verifies every annotation, write audit and stored notification before returning the current case |
| GET `/cases/{id}/brief` | Analyst or reader | Limited replayed facts and citations, holds at capture and now, current head and review counts |
| POST `/cases/{id}/reviews` | Analyst | `head`, `action` and `reason` from the [review contract](review.md). Requires a current head and rejects self-response |
| POST `/cases/{id}/compare` | Analyst | Candidate `head`, `reference_id` and `reference_head`. Returns `comparison` and separately retainable `receipt`. Rechecks both cases under one lock |
| POST `/cases/{id}/economic-check` or `/ac-check` | Analyst | Compact detached worker report up to 96 KiB plus mandatory `X-MOG-Head` and `X-MOG-Receipt`. Replays the file and records the digest in audit without saving the uploaded report |
| POST `/cases/{id}/packet` | Analyst | With `X-MOG-Head`, recheck and link an economic report, AC report or both to this exact revision. Download a separate [review file](review.md#link-checked-reports) |
| GET `/cases/{id}/export` | Analyst | Portable full case. Usable with `python3 -B -S -m review read` and an independently retained head |
| GET `/cases/{id}/events` or `/lineage` | Analyst | Arrays of CloudEvents or OpenLineage records. No transmission or receiver |
| GET `/cases/{id}/intervals.csv` | Analyst | Rounded dispatch intervals if available. Includes units in column names. JSON is the complete record |

Send `X-MOG-Head` on individual GETs to require a specific revision. An initial write
returns 201. An identical retry returns 200 with the current case and the originally
acknowledged head. A newer review can change the current head. Recheck both before
continuing. Comparison audit entries link the two local case IDs by the shared comparison
digest. Capture and annotation audit, case and notification writes commit together.
There is no broker or external delivery guarantee.

### Link worker evidence

Clients send an object with one or both keys `ac` and `economic` to the packet endpoint.
For each key supply exactly `content` (the UTF-8 worker JSON as a string) and `receipt`
(the corresponding retained SHA-256). For example, use `JSON.stringify({ac: {content,
receipt}})` with the original file text. Keep numerical tokens intact. Each file is
limited to 96 KiB. The enclosing request allows 385 KiB including JSON string escapes.
The usual session, origin and CSRF requirements apply.

The application replays both the study and the submitted reports in the same transaction.
It withholds the whole file on stale heads, held sources, failed checks or failed audit.
A successful request records `energy-packet.` followed by the linked head against the
original case. It returns a portable case with that head at `case.head`. Save the
response bytes directly. The database retains no new case or uploaded file. Each request
is a new export, including its assessment time, with no idempotency key. Capturing an
export in audit does not establish its delivery.

Treat the file as sensitive. It contains the original case and all its review history.
Protect the original, worker reports and independently retained heads from replacement.
Check authorization, the current original head and any source withdrawals separately
each time the file is used. The exported history cannot observe later changes. The
standalone review does not update the workspace.

### Failures and monitoring

* On 401 or 403 close sensitive views and resolve the session, grant, origin or CSRF
  issue. A different tenant's ID behaves like a missing case. Reads of held evidence
  remain historical. Confirm current holds before considering any reuse.
* On 409 resolve the exact cause. Reopen a stale revision. Never retry a changed
  operation with the previous key. Preserve unverifiable cases and recover on the
  original source revision. A full workspace needs a verified archive and an explicit
  capacity or retention decision. No automatic deletion takes place.
* On 413, 415 or 422 inspect the size, JSON shape, clock, constraints, source windows
  and worker receipt. On 429 honor Retry-After. On 503 stop new writes and investigate
  the clock, SQLite locking, storage, permissions and free space. Ambiguous responses
  require history inspection and an identical retry with the original key.
* Monitor response codes, latency, worker exit status, evidence holds, unexpected
  denials, last verified backup, free space and changes in artifact bytes and revisions.
  Record request counts without payloads, credentials or URL identifiers. Inspect
  protected SQLite audit rows locally. Pre-authentication and host failures can occur
  outside the database audit transaction. No remote telemetry is enabled.
* The tenant default is 256 cases, configurable from 1 to 2,048, with at most 24
  annotations each. Quotas cover case counts only. Plan separately for audit growth,
  other tenants, transfer records, journals and copies. The recovery tool accepts a
  database file up to 512 MiB. Reserve space for working copies and journals and
  archive well before this bound. Soft limits and usage counts cannot reserve disk.

## Upgrade and recovery

Use a fresh path for first use. Enabling planning on an exact recognized transfer v1
database adds the energy v1 tables. Preserve a quiescent verified copy separately
**before** first enabling it. The recovery command below requires a workspace with
the extension already present. A failed open must not be repaired by hand-editing
schema versions. Keep the old executable, clock data and pins alongside protected
receipts. Existing studies bind method code and can require the original revision
even when the input schema name is unchanged.

Stop writes and close the app. Choose fresh paths under protected directories on a
filesystem with hard links. Set `lab` to the existing absolute workspace directory.
Keep the original, capture the backup SHA-256 separately, then use that trusted value
as `receipt` when restoring. Verify the reported counts against independent records.

~~~sh
umask 077
python3 -B -S -m energy.recovery backup --source "$lab/plan.sqlite3" --new "$lab/copy.db"
# After independently retaining and checking the SHA-256, set receipt to it.
python3 -B -S -m energy.recovery restore --source "$lab/copy.db" \
  --new "$lab/recovered.db" --receipt "$receipt"
~~~

The [copy tool](../energy/recovery.py) uses the [SQLite backup API](https://www.sqlite.org/backup.html),
removes active session rows in the copy, checks schema, integrity and foreign keys,
replays transfer and planning studies, checks write counts and publishes to a new
file. Restoration checks the detached digest and requires a standalone copy without
sidecars. Neither mode overwrites a destination. Treat copies as sensitive even after
session removal. Reopen the recovered path with the same source and fresh identity
grants. Check external heads and a known case before admitting users.

For an incompatible upgrade, replay on the prior revision, export old cases, then
validate reviewed input JSON in a new workspace and compare the results. Record new
heads. No automatic transformation, re-signing of history or cross-version replay is
promised. Rollback means returning to the prior executable and its verified data copy.
Preserve newer records separately for reconciliation.

## One offline worker

Use CPython 3.12 and a reviewed local [cache](lfe.md) on a trusted physical machine.
No network access is needed once inputs are available. Use `arm64` or `amd64` for the
Linux target. Select a separate engine for each archive.

| Engine | Cache inputs | Limited function |
|---|---|---|
| `planner` | Existing pinned [Python base](../lfe/bases.json) | Default home study, other planning requests, reference outage and loop connectivity |
| `highs` | Base plus highspy 1.15.1 and NumPy 2.4.6 from the [FlexMeasures lock](../lfe/locks/flexmeasures.json) | Default home economic solve. One or two stores and at most 12 intervals |
| `pgm` | Base plus Power Grid Model 1.13.262 and NumPy 2.3.5 from the [electrical lock](../lfe/locks/power-grid-model.json) | Default four-bus loop with numerical checks. Optional meter study with at most 12 intervals and complete connected inputs |

Use the existing [platform substitutions](../lfe/amd64/inputs.json) for AMD64.
Review the exact [base and wheel acquisition workflow](lfe.md) on an authorized staging
machine. The planner needs the Python cache only. The other two workers use separate
NumPy versions. The economic worker reuses locked solver inputs without running a
FlexMeasures service. No dependency is installed on the host by the image builder.

~~~sh
set -eu
umask 077
work=$(mktemp -d)
work=$(cd "$work" && pwd -P)
arch=arm64
engine=planner
# Set cache to an absolute, trusted, already populated directory.
python3 -B -S -m energy.deploy image --arch "$arch" --engine "$engine" \
  --cache "$cache" --output "$work/study.tar" > "$work/receipt.json"
python3 -B -S -m energy.deploy check-image --arch "$arch" --engine "$engine" \
  --cache "$cache" --archive "$work/study.tar" > "$work/check.json"
~~~

Keep the source revision and receipt. Check the platform, file inventory, wheel and
manifest digests against separately trusted values. Byte comparison requires room for
a second build. Separately verify origin, permissions and applicable redistribution
terms. Use a reviewed disposable image store and a Linux host that enforces resource
limits. Example for rootless Podman after verifying the imported tag and platform
manifest, with `tag` set to that local reference and no network access.

~~~sh
podman run --rm --pull=never --network=none --read-only --read-only-tmpfs=false \
  --cap-drop=all --security-opt=no-new-privileges --user=65532:65532 \
  --cpus=1 --memory=256m --pids-limit=64 "$tag" run --example compute --output json
~~~

The command runs once and exits. Retain the runtime's syscall filter and an external
wall-time limit. Use no credentials, published ports, mounts, devices or extra groups.
The worker checks its architecture, isolated Python, user and group, read-only root,
loopback-only local networking and empty capability sets, and sets no-new-privileges.
See the [runtime checks](runtime-check.md) for evidence limitations.

For custom input add `-i` before the tag, pipe the saved input to stdin and replace
everything after the tag with the arguments displayed under **Compare** in the
workspace. The `highs` worker uses `optimize --input` and the `pgm` worker uses
`check-ac --input`. Include `--expect` with the canonical input SHA-256, the exact
`--as-of` second and `--output json`. Keep stdout separate from stderr. A matching
result digest cannot establish that a particular process ran. Recheck observations
and constraints using the original saved case. Other finite commands include `loop`,
`loop --pgm` and `outage run --method pgm --format events`. Numerical checks require
the correct isolated worker. There are no background retries.

The economic solve limits search to one thread, 2,000 nodes and eight solver seconds.
It withholds an infeasible, incomplete, nonintegral or inconsistent result. The worker
checks the solver status and bound against a recomputed objective. Offline replay
checks only the submitted schedule's feasibility and arithmetic. A disagreement
between an AC observation and a reference or flag withholds the entire AC check.
Keep an interrupted result separate, diagnose and submit a new bounded run with an
explicit input receipt. Never treat partial output as a completed study.

## Kubernetes handoff

Set `image` to a preloaded, trusted registry path with the exact **platform manifest**
`@sha256:…` from the verified build. Retain the same arch and engine. The following
renders and checks files only. Use `--example compute` for any of the three engines,
or a protected absolute `--input` JSON file. A `pgm` Job with neither runs the fixed
loop. Specify matching `--as-of` arguments when reproducing a captured dispatch.

~~~sh
python3 -B -S -m energy.deploy check-image --arch "$arch" --engine "$engine" \
  --cache "$cache" --archive "$work/study.tar" --image "$image"
python3 -B -S -m energy.deploy job --arch "$arch" --engine "$engine" \
  --image "$image" --example compute > "$work/job.json"
python3 -B -S -m energy.deploy check-job --arch "$arch" --engine "$engine" \
  --image "$image" --example compute < "$work/job.json"
~~~

The [renderer](../energy/deploy.py) reuses the existing namespace, restricted Pod
Security labels, deny-all network policy, tokenless service account, unbound observer
Role, limits and quota. The immutable scenario ConfigMap, when present, is readable
by authorized cluster principals. The suspended Job has one completion, no retry,
a 60-second active deadline, a read-only root, RuntimeDefault seccomp, strict
supplemental groups, no capabilities and no image pull. It requests and caps one CPU,
256 MiB memory and 256 MiB ephemeral storage. Study inputs and results can appear in
cluster objects and logs. Use synthetic data only.

Before any real launch independently check release authorization, qualified native
nodes, image provenance and availability, namespace ownership, admission, quotas,
RBAC, strict group support, actual CNI isolation and log access. Deny-all manifests
alone cannot demonstrate enforcement. Verify all resources against the original
reviewed bundle. Hold on mutations, unexpected mounts, timeouts or lost observations.
Collect streams and their status separately with an authorized observer and check
them offline. The workspace cannot unsuspend, watch or cancel a Job. No cluster or
operator is required by the CLI. See [cluster controls](lfe-controls.md).

## Credits and tests

MOG retains its [Apache-2.0 license](../LICENSE). The optional engines use
[HiGHS](https://ergo-code.github.io/HiGHS/stable/) (MIT),
[Power Grid Model](https://power-grid-model.readthedocs.io/en/stable/user_manual/calculations.html)
(MPL-2.0) and [NumPy](https://numpy.org/doc/2.3/license.html) (BSD with additional
bundled notices). SQLite is [public domain](https://sqlite.org/copyright.html).
The [review guide](review.md) credits the event specifications. No numerical package
source, wheel, container layer, browser or data cache is checked into this feature.
Retain license and notice files and satisfy applicable source availability obligations
before redistributing an image. Recheck the actual base, transitive packages and
architecture-specific wheels on every update.

~~~sh
python3 -B -S -m unittest discover -s tests -p 'test_energy*.py'
python3 -B -S -m unittest discover -s tests -p 'test_review.py'
python3 -B -S -m unittest discover -s tests -p 'test_continuity.py'
~~~

The [independent tiny reference](../tests/test_energy_reference.py) enumerates feasible
schedules with rational arithmetic. Its explicit `check_native()` entry point requires
an isolated test environment with the locked HiGHS versions. The standard library
tests never install them. The [browser check](../tests/browser/energy.cjs) uses an
already available [Playwright](https://github.com/microsoft/playwright) (Apache-2.0),
Node and a local Chromium-family browser. Run `node tests/browser/energy.cjs` with
`MOG_TEST_BROWSER` set to the executable and `MOG_TEST_PYTHON` to the Python
interpreter. Optionally provide `MOG_ECONOMIC_FILE` and `MOG_ECONOMIC_RECEIPT` or
`MOG_AC_FILE` and `MOG_AC_RECEIPT` paths for the matching default home economic and
compute AC outputs. With AC enabled, supply `MOG_COMPUTE_FILE` and `MOG_COMPUTE_RECEIPT`
from the compute economic worker to exercise the combined download and offline reader.
The test intercepts application requests and passes them to the real WSGI app
over a pipe. It needs no listening service. A second temporary database exercises
four isolated browser contexts with synthetic server-assigned grants. It checks
a second reviewer, stale writes, reader visibility after a withdrawal, tenant
separation, session loss and logout. Expected denials are part of this flow.
This test does not authenticate a user against an external provider.
