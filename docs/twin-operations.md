# Operating the facility workspace

This guide accompanies the [operator walkthrough](twin.md). A facility study
is private, portable evidence. The application processes it in the same
service as planning. It does not need a second data plane, message broker,
GPU server, privileged controller or access to an OT network.

## Deployment and trust

Use the [private service](private-operations.md#physical-server-and-one-container)
on a physical host, the [Compose profile](private-operations.md#compose) or the
[Kubernetes service](private-operations.md#kubernetes). Rebuild from reviewed
local inputs when upgrading. The serving inventory includes the UI, examples,
readers, renderer and self-check. There is no schema migration for this feature.
Keep these boundaries in every deployment.

* Limit access to the protected origin. Use a direct analyst with the reviewed
  certificate and tenant mapping. The API checks initiating identity, role,
  session, request budget and origin with CSRF protection on POST. Readers and
  delegated sessions cannot use it. Protect the client trust store and use
  separate sessions per operator. The shared loopback demo is unsuitable for
  confidential data or establishing identity.
* Deny equipment egress. No discovery, telemetry subscription, flight API,
  remote model retrieval, actuator command, arbitrary plug-in, embedded
  script or credential is needed. Use a private, patched browser without
  untrusted extensions. Decode only authorized, inspected files on an
  isolated workstation. Compressed images can challenge a browser decoder
  even inside the header and pixel limits.
* The supplied record is stateless between requests. The tenant audit stores
  digests of results and action decisions, including modeled refusals.
  A malformed request or failed transaction is a request failure. Do not
  assume a portable denial or an action receipt exists for every HTTP error.
  Never log bodies, cookies, file contents or review references at the edge.
* Export before changing studies, closing the tab, session expiry, upgrades
  or draining a service. Keep the original source, record, receipts, output,
  independent clock and evidence together under access, retention and backup
  policy. Locations, device IDs, images and condition histories can all be
  sensitive. A workspace database restore alone cannot recover operator files.
  Verify private copies by replay with a matching pinned release and compare
  the resulting head and evidence. Test the [database recovery](private-operations.md#sqlite-recovery-and-release-changes)
  separately. Use an isolated test tenant and measured restore objectives.
* Integrity checks detect inconsistency. A party who replaces a complete
  history can recompute it. Keep authenticated originals and independent
  reviewer records. The service does not attest equipment, imported actors,
  wall clocks, site ownership, entitlement, operator qualifications, image
  contents or separation of duties. There is no hidden enable switch for live
  use. Any future device adapter needs a separate trust domain, versioned
  interface, allowlisted scope, independently verified identity and device
  tests, interlocks, commissioning, authorization, supervision, safe failure
  handling and applicable approvals. Acknowledging a simulation grants none
  of these rights.

## Contracts and limits

Use the [planning API](energy-operations.md#planning-api) session. Routes are
under `/v1/energy/twin/`. Inputs are strict UTF-8 JSON with a 144,000-byte
POST limit including envelopes. Reject duplicate keys. Use opaque IDs beginning
with an ASCII letter, up to 32 letters, digits, underscores or hyphens. Keep
hashes as 64 lowercase hexadecimal characters. Use UTC epoch milliseconds
for facility clocks. Check individual readers for their raw time format.

| Method and suffix | Body and result |
| --- | --- |
| GET `directory` or `examples/{key}` | Reader contracts, company catalogue, limits and site keys, or the selected replay. Keys are `ridge`, `warehouse`, `aviation`, `compute` and `station`. |
| POST `replay` | Facility, facility record, hardware site or hardware record → record, report and report digest. Importing Hardware preserves its history and grants no mission profiles. |
| POST `mapping` | `option reader id name family reference authorized file` and optional `listing` → separate inventory and receipt. `file` is JSON text. See [examples](../examples/twin-readers.json) and [binding code](../hardware/twin/connectors.py). |
| POST `incorporate` | `record before mapping expected mode confirmed` → new study and addition receipt. Supply the original mapping request and its receipt digest. Modes are `new-asset` or `additional-point`. |
| POST `actions` | `record action` with `Idempotency-Key` and `X-MOG-Head` → new view. Check the matching audit outcome even on HTTP 200. |
| POST `photo` | `record job photo` with exact photo digest → synthetic intensity bytes as base64 plus display palette. No uploaded images. |
| POST `power` or `trace` | Study → case comparison or canonical ASCII power trace with its digest. |
| POST `distance` or `place` | `record start end` → survey measurement. `record map` → new study with replacement GeoJSON placement. |
| POST `map` or `points` | Study → site-bound GeoJSON with logical lines or just the points. Use the latter to limit import size. |
| POST `tiles` or `hardware` | Study → base64 ZIP with digest or the underlying hardware record. |
| POST `platform` | `baseline` (reviewed digest or null) and optional `reference` (file index JSON text) → local application check and receipt. |

See the [CLI](../hardware/twin/__main__.py) for the corresponding offline
commands. `act` takes `record before key action` together on stdin. `tiles`
requires redirected binary output. The CLI has an unverified offline actor.
A portable record is `mog.facility-record/v1` with `facility`, ordered `steps`
and `head`. The [model](../hardware/twin/model.py) rebuilds all steps from
`mog.facility/v1`, including the exact hardware snapshot, local survey,
optional operations and power plans, fault case and host reference. Report
details are derived and cannot be replayed as a source. Reject unknown versions
and preserve the original on failure. To change a contract or replay rule,
version the engine, transcribe into a new study with a separate reference to
the old record, and keep the old verifier for comparison. Do not rewrite history.

The operation key is unique within the supplied record. Replaying an identical
step there is idempotent. A changed step or stale head returns 409. Two clients
can fork an exported record. There is no central lock or exactly-once delivery
across branches. After an interrupted response retain the last verified record,
reconcile audit evidence and check any saved output before continuing. Never
apply this replay model to physical commands.

### Product attribution

Read `connectors.catalogue` from `GET directory`, or `catalogue` from
`python3 -B -S -m hardware.twin readers`. The [registry](../hardware/twin/companies.py)
supplies stable product IDs, display names, family and role. The optional
company `category` is for display and filtering. It cannot determine a file
reader, authorize a connection or change a receipt. Clients select a single
entry by the three fields below.

~~~json
{"revision":"mog.product/v1","company":"tesla","product":"powerwall"}
~~~

* On `mapping`, supply this object as `listing` for a manufacturer.
  The request still needs a matching family, a file reader, authorization
  and an input file. Set `option` to the reader ID except for `stark-industries`
  and `arc-reactor`, which require `concept` and `unclassified`. Old `concept`
  requests resolve to this entry. The separate-inventory rule remains in
  effect after a hardware-only export with that manufacturer label.
* The service derives the names and binds the selection to the receipt
  digest. The subject carries the labels and remains unverified. Only the
  file monitor has a port. To add a reading to a named product, check
  the existing ID, name, family, manufacturer and product. An unlabelled
  request cannot replace an inventory label. Existing site and history
  constraints still apply.
* On an `index-image` action, optional `capture` uses the same three keys
  with company `dronedeploy` and product `aerial` or `ground`. The selection
  is bound to the evidence and replay. The analysis stores a provider label
  separately from the equipment manufacturer. It never contacts that provider.
* Prior unlabelled records replay unchanged. Keep the meaning of every
  published ID and label stable for a revision. Review old records before
  migrating. Older clients may reject new action fields. Retain the original
  record, receipt and verifier. A file or operator label cannot authenticate
  an affiliation, driver, inspection or equipment identity.

### Safety limits

* The [site limits](hardware.md) include 100 assets, 64 points, 192 samples
  and 72,000 encoded bytes for a hardware site. Reader files allow 32,768
  UTF-8 bytes and 1–96 samples. Simulated and observed exports stay separate.
  The service never treats a new monitor as commissioned.
* A facility accepts up to 16 [mission profiles](../hardware/twin/missions.py),
  32 steps of at most 1,024 bytes each within the total record limit,
  four synthetic inspections and eight observed image references. A JPEG or
  PNG for local preview must fit 6 MiB, 12 million pixels and 8,192 pixels
  per side. Preview edges are at most 968 pixels.
* The planner advances a deterministic clock, checks resource ancestry and
  explicit dependencies, and evaluates expiry through completion. For robots,
  cost and reserve are thousandths of a percentage point. Crewed flight uses
  seconds of endurance and reserve. These are scenario budgets. There is no
  kinematic, mission energy or certified flight performance model.
* `simulate` requires a current proposal digest, applicable fault and
  confirmation. `review`, `maintenance` and `handover` bind to job evidence.
  `index-image` and `assess-image` record metadata in the observed lane.
  `control` and `configure` always yield `no-device-channel` for well-formed
  attempts. The web UI provides no equipment action.
* Edit assumptions and placement before adding steps. There is no mid-job
  retargeting. Repeated resources, stale readings, too little reserve, an
  expired review or an interrupted dependency can withhold a proposal. A
  fault consumes the full assumed duration and cost. Use the [tests](../tests/test_hardware_twin_operations.py)
  for executable examples of accepted, denied and held records.

## Check the platform itself

Distinguish two views. The facility host is an optional software-service
asset in a *modeled* power and cooling graph. **Platform → Check workspace**
reads the running installation's [serving inventory](../gridcore/inventory.py)
and runs a deterministic replay through signal, image and command refusal.
The private HTTP service can also supply startup comparison and a limited
process readiness snapshot. Development mode has no such process proof.
MOG makes no automatic change. It cannot establish host identity, physical
location, database integrity, backup recoverability or the availability of
a real server from this check.

Get `code_sha256` from `python3 -B -S -m gridcore inventory` in an independently
reviewed release. Authenticate it out of band. On that release, set `code`
to that digest and `work` to a protected, empty directory. Keep a receipt
and, optionally, a file index for group comparison.

~~~sh
python3 -B -S -m gridcore self-check --expect "$code" > "$work/check.json"
python3 -B -S -m gridcore self-check --expect "$code" --file-index > "$work/files.json"
~~~

On the installation under review, enter the trusted digest separately.
An optional `mog.platform-files/v1` index must match that digest, fit 65,536
bytes and have at most 512 entries. Its keys are identifiers, never paths
opened by the server. Only grouped counts and digests appear in the result.
Without an independent baseline a successful replay still needs comparison.
Missing files, changed bytes, failed replay, renderer check or readiness
require review. Withhold the release, isolate the affected service by normal
operator procedures, retain evidence, reconcile against independently
trusted media, rehearse a restore and recheck. Do not use a process to
attest itself against a privileged compromise. Monitor the service externally
as well. An unavailable instance cannot report its own failure.

### Optional Kubernetes Job

The [renderer](../gridcore/kubernetes.py) produces a separate suspended Job for
the same serving image. No cluster client, credentials, workspace volume,
Istio sidecar or database is needed by this Job. The running workspace keeps
its [storage and mesh design](private-operations.md#network-and-istio).
Prepare the protected `bundle` as in [configuration](private-operations.md#prepare-identity-and-configuration).
Set `arch` to `arm64` or `amd64`, `image` to the reviewed digest-pinned
serving reference, and `archive` and `cache` to its corresponding local
archive and verified build inputs. Use the independently reviewed code pin.

~~~sh
verify_plan() {
  python3 -B -S -m gridcore.deploy self-check --bundle "$bundle" \
    --arch "$arch" --image "$image" --code "$code" "$@"
}
verify_plan > "$work/plan.json"
verify_plan --check --archive "$archive" --cache "$cache" < "$work/plan.json"
verify_plan --observe --observed-at "$review_utc" --archive "$archive" \
  --cache "$cache" < "$work/run.json"
~~~

The last command requires a separately obtained completed run. Both checks
are offline. Omitting the archive and cache together skips the image rebuild
and cannot bind the claimed image contents. A plan comparison alone never
establishes a matching code baseline on a node.

* Use a dedicated restricted namespace, preloaded digest, compatible Linux
  nodes, Strict supplemental groups, enforcing CNI, reviewed admission
  settings and RBAC that separates preparation, release and evidence
  collection. Validate actual ingress and egress isolation separately.
  Policies can add permissions. Verify that no other policy or injection
  changes the boundary.
* The Job starts suspended. It requests 100m CPU and 96 MiB, caps CPU at
  500m and memory at 192 MiB, sets a 120 s active deadline and permits no
  retries. The non-root read-only container has all capabilities dropped
  and no service account token. Keep it side-effect free. Even a single
  completion cannot guarantee exactly one execution.
* Only an authorized operator can separately approve and release a reviewed
  plan in the target environment. Record that approval externally. Use a
  trusted collector to retain a complete snapshot and the single JSON
  output. Review before garbage collection, with an independent current
  UTC timestamp such as `2027-01-01T12:01:00Z`. Preserve original evidence.
* See the [synthetic capture](../tests/test_gridcore_verification.py).
  `mog.verification-run/v1` contains `snapshot` (a v1 List with Namespace,
  ServiceAccount, NetworkPolicy, Job and its single Pod) and `output`
  (`job_uid`, `pod_uid`, `container` and parsed `record`). The verifier
  requires a settled generation-2 result, matching controller, security,
  image, timing, exit and a reproducible local output within 900 seconds
  of completion. Additional attempts, changed templates, ambiguous evidence
  or missing isolation records withhold the result. Admission defaults and
  site-specific differences may require separate review. A match does not
  authenticate the collector, prove no omitted objects, prove network
  enforcement or indicate that MOG ran the Job.

## Independent arithmetic check

The Python panel result is usable on its own. On a trusted host with a
reviewed C++20 compiler the optional [standalone checker](../hardware/native/panel_check.cpp)
consumes the exact ASCII trace from **Save power trace** or `hardware.twin trace`.
Use a private executable directory outside the repository. For example,
after the [local replay](twin.md#reproduce-locally), run the following.

~~~sh
c++ -std=c++20 -O2 -Wall -Wextra -Wpedantic -Wconversion -Wshadow \
  -fno-exceptions -fno-rtti hardware/native/panel_check.cpp -o "$work/panel-check"
"$work/panel-check" < "$work/panel.txt"
python3 -B -S -m tests.native_panel "$work/panel-check"
~~~

The checker uses bounded storage, a 65,536-byte input cap and integer
recalculation. On failure it withholds output and returns 2. Compare the
reported head and power model digest to the original replay separately.
The checker takes input flags and digest labels as given. It cannot verify
topology, source authenticity or physical accuracy. No compiled binary or
compiler is required in the serving container.

## Renderer and tests

The [third-party lock](../energy/vendor/three.lock.json) pins Three.js r187
under its included [MIT license](../energy/vendor/three.LICENSE). Compressed
copies of the two upstream JavaScript modules add 419,412 bytes. The
[loader](../hardware/twin/renderer.py) checks the lock, compressed bytes,
decoded sizes and SHA-256 values before serving 2,133,699 bytes of modules
from the same origin. No remote dependency, map service, WebGPU or package
manager is needed. For an update review the exact release, license and module
graph, replace both archives and license, refresh the lock and pin, regenerate
the image and release inventory, and rerun browser, failure and restore tests.
Requalify any modified package. Use **Plan** for constrained clients.

### Company directory

The [directory](../energy/twin-catalog.js) filters the open record in the
browser. A manufacturer label can match a company page by exact name.
A provider label can attribute a photo. Neither changes the registry.
Only public company and product keys belong in browser routes. Searches,
site names, private inventory labels and photo references stay out of
directory URLs. Protect browser history, receipts, exports and screenshots.

The eight [local WebP sheets](../energy/companies/) total 918,512 bytes.
The directory initially requests three sheets. Decoding those three at four
bytes per pixel takes about 10.3 MiB, or about 30 MiB for all eight, before
browser, canvas and graphics overhead. This is a size estimate. The browser
reuses the decoded sheets within a record and releases them on record change
or sign-out. Names and actions remain usable without image decoding.

Serve only the exact paths in the [allowlist](../hardware/twin/renderer.py).
The server checks each sheet against its SHA-256 value before serving it.
Keep the hashes, [frame bounds](../energy/twin-brands.js), modules, styles
and release index together across upgrades and rollbacks. Retire the old
`twin-wordmarks.webp` route with the old client. Refresh open workspaces
after saving their records. No database migration is required.

**Artwork credits.** The Tesla, GE Vernova, Siemens Energy, Schneider
Electric and Vertiv tiles use monochrome adaptations of the Wikimedia
Commons files `Tesla_T_symbol.svg`, `GE_Vernova_logo.svg` (monogram),
`Siemens_Energy_logo_white.svg`, `Schneider_Electric_2007.svg` and
`Vertiv_logo.svg` (stacked). The other tiles use illustrative marks.
Names and marks belong to their respective owners. Their use identifies
catalog entries and implies no endorsement or certification. Product and
landscape illustrations cannot identify a device, establish dimensions or
serve as inspection evidence.

### Verification

Use the [browser prerequisites](energy-operations.md#credits-and-tests).
After configuring an existing Chromium-family browser, Playwright and Python,
run each flow serially. Set `MOG_SHOTS` to a different protected directory for
each flow if retaining images. The following uses the in-process test adapter.

~~~sh
for flow in exercise fleet survey photos addition mapping companies resilience fallback
do
  MOG_TWIN_FLOW="$flow" node tests/browser/twin.cjs --gridcore || break
done
python3 -B -S -m unittest discover -s tests -p 'test_gridcore_verification.py'
python3 -B -S -m unittest discover -s tests
~~~

For isolated service tests switch to `--guest` with the [disposable launcher](private-operations.md#browser-through-the-isolated-service).
Repeat for SQLite and PostgreSQL. Test against the identical reviewed source
inventory. Inspect refusal paths, file receipts and session clearing, compare
host and guest replays and confirm cleanup. Browser relay tests cannot
establish hardware acceleration, support across browser engines, assistive
technology compatibility or the security of a deployed cluster.
