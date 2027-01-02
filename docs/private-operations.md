# Run and recover a private MOG service

Read the [system boundaries](private-cloud.md) first. Only use synthetic data.
There is no automatic installer, migration, cluster client or release. The program
reads local files. A server starts only on `serve`. Database commands can open the
configured PostgreSQL connection. The isolated test labs require a separate opt-in.

## Try the durable path without a listener

Use a trusted checkout on a POSIX host with maintained CPython and SQLite.
The example creates its own new directory. It contains **no certificate or key**.
The repeated hex strings are synthetic identifiers for this offline exercise.
Do not deploy this configuration. Keep the printed directory to inspect the result.

~~~sh
umask 077
work=$(mktemp -d "$HOME/mog-evaluation.XXXXXXXX")
work=$(cd "$work" && pwd -P)
printf '%s\n' "$work"
mkdir "$work/config"
cat > "$work/config/settings.json" <<'JSON'
{
  "revision": "mog.private-settings/v1",
  "backend": "sqlite",
  "tenant": "north",
  "generation": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "origin": "https://grid.example.invalid:8443",
  "case_limit": 256,
  "database": null,
  "clients": [
    {
      "subject": "analyst-1",
      "role": "analyst",
      "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    }
  ]
}
JSON
python3 -B -S -m gridcore version
python3 -B -S -m gridcore settings --bundle "$work/config"
python3 -B -S -m gridcore init --bundle "$work/config" --data "$work/original"
python3 -B -S -m gridcore backup --bundle "$work/config" --data "$work/original" \
  --new "$work/detached.db" > "$work/proof.json"
receipt=$(python3 -IBS -c 'import json,sys; print(json.load(sys.stdin)["receipt"])' < "$work/proof.json")
python3 -B -S -m gridcore restore --bundle "$work/config" --data "$work/rehearsal" \
  --copy "$work/detached.db" --receipt "$receipt"
~~~

Expect an initialized workspace, a `mog.private-copy/v1` result with zero sessions
and a restored directory with the same identity digest. Repeating initialization,
overwriting a destination or using the wrong receipt must fail. This exercise only
demonstrates the commands. A real copy and its receipt need independent protection.

## Prepare identity and configuration

Provision an immutable, read-only bundle outside the checkout. Trust the entire
directory and its ancestors. The server accepts bounded nonempty files owned by
root or the service user. Use 0400 or 0600 for owner access or 0440 with a dedicated
service group. No group write, other access or external symlink targets. The
Kubernetes renderer projects only needed keys. All files, including plans, hashes,
captures, backups and logs, stay on the private side of the deployment.

* Set `tenant` to a lowercase DNS label beginning with a letter, at most 40
  characters for deployment plans. Give each new workspace a unique random
  128-bit `generation` in lowercase hex. Keep that generation when recovering
  the same verified history. Use a distinct generation and subscriber database
  for an unrelated history. The origin is an exact lowercase HTTPS DNS name
  with an implicit port 443 or explicit port 8443. Use a dedicated name per tenant.
* Set a case ceiling from 1 to 2048. Treat tenant, origin, generation and case
  limit as an immutable registration. Provision 1 to 128 client leaf pins, each
  the lowercase SHA-256 hex of the leaf's **DER bytes**. Use unique, non-recycled
  subjects with at most 64 ASCII letters, digits, underscores, dots or hyphens,
  starting with a letter or digit. Two pins may temporarily map to one subject
  with a consistent role. A subject is the person for review separation.
* Provide the server certificate chain `server.pem` with the origin's DNS SAN,
  protected unencrypted `server.key`, and the dedicated client issuer bundle
  `clients.pem`. Never put client keys in this directory. The endpoint requires
  TLS 1.3 and a valid client chain **and** an exact pin. It ignores forwarded
  identity. Enforce enrollment, individual key custody, revocation, clock
  discipline and a second factor at the site. No live revocation lookup or
  automatic certificate refresh is implemented.
* For SQLite, every client has role `analyst` or `reader`. For PostgreSQL,
  remove `role` from every client, set `backend` to `postgres` and supply the
  database object described [below](#postgresql). Add `database.pem` for the
  database server CA and `database.password` containing the dedicated login
  password with an optional trailing newline. Never supply a DSN, command-line
  password or libpq environment settings. Reserve these credentials for MOG.
* Run `python3 -B -S -m gridcore settings --bundle "$BUNDLE"`. Record the
  canonical `settings_sha256` as `SETTINGS_PIN` and independently record the
  review `stream`. A settings digest covers the JSON only. Verify the keys,
  issuer chains, roles, validity and server name separately. Use a new, immutable
  bundle and credential slot for each rotation. Treat old grants as live until
  all old processes have drained and exited. For urgent revocation, fence access
  first. Test the old and replacement credentials, then retire superseded keys.

## Physical server and one container

A dedicated non-root service account owns local data and the private runtime
directory. Create each parent directory ahead of time. The service creates its
own private runtime child. Keep that child separate from the data. Use local
durable POSIX filesystems with functioning directory locks, directory fsync,
hard links and SQLite rollback journals. Do not place SQLite on NFS, SMB,
a shared file service or a read-only volume. Fence the old writer even after a
node disappears. A file lock alone cannot do this.

The direct host command uses an existing reviewed Python environment with
[h11](https://pypi.org/project/h11/0.16.0/) 0.16.0. The PostgreSQL variant also
needs the reviewed Psycopg dependencies. No client libraries are installed by
MOG. Bind the private DNS name to the correct loopback interface for local use.
A remote physical installation requires a separately constrained TCP passthrough
edge on the same host. Keep end-client TLS intact. Never proxy the demo listener.

~~~sh
python3 -B -m gridcore serve --bundle "$BUNDLE" --expect "$SETTINGS_PIN" \
  --data "$DATA" --runtime "$RUNTIME"
~~~

Use `init` first for a new SQLite workspace. Omit `--data` entirely on PostgreSQL.
This command listens on 127.0.0.1 port 8443. With the explicit `--inside-container`
option it requires the settings pin and binds all IPv4 interfaces in the container.
Restrict the published port and ingress before using that option. Open the
configured origin at `/` for transfer, `/energy` for planning, `/hardware`
for [offline hardware studies](hardware.md) or `/twin` for [facilities](twin.md).
The hardware and facility APIs require a direct analyst session. Protect
exported files separately from the workspace backup. Use the [application
check](twin-operations.md#check-the-platform-itself) before and after a release.

### Build from reviewed local bytes

Use a private content-addressed cache outside the checkout. The [builder](../gridcore/image.py)
uses the existing [base definitions](../lfe/bases.py) and [layer checks](../lfe/layers.py).
The `inputs` command identifies the platform base manifest and wheel inputs. Supply
the verified manifest, its config, compressed layers and required wheels under
their bare SHA-256 names. Validate the original source, signatures, current
maintenance, advisories and redistribution rights separately. There is no implicit
fetch. The builder does not need Docker, root, credentials or a package installer.

~~~sh
ARCH=arm64
BACKEND=sqlite
python3 -B -S -m gridcore.image inputs --arch "$ARCH" --backend "$BACKEND"
python3 -B -S -m gridcore.image build --arch "$ARCH" --backend "$BACKEND" \
  --cache "$CACHE" --archive "$OUT/core.tar" > "$OUT/build.json"
~~~

Use a new output directory per build. Select `arm64` or `amd64` and `sqlite` or
`postgres`. Review `build.json`. Set `IMAGE` to the fully qualified private
registry path with `@sha256:` and the **platform manifest** digest. Do not use the
archive digest, index digest, configuration digest or a mutable tag. Confirm the
exact reference again before preparing a deployment.

~~~sh
python3 -B -S -m gridcore.image verify --arch "$ARCH" --backend "$BACKEND" \
  --cache "$CACHE" --archive "$OUT/core.tar" --image "$IMAGE"
~~~

Verification rebuilds in a temporary sibling directory. Allow room for both
archives. The inventory records the code hashes, wheel hashes and base. This is
a byte comparison. It does not authenticate the publisher or inventory every
system library. Retain the approved source revision, base records, license files,
complete site SBOM, signed digests and prior release in independent custody.

For a combined comparison, add `--cache "$CACHE" --archive "$OUT/core.tar"`
to a Kubernetes application, Compose or maintenance `--check` command. It also
works on the Kubernetes application `--observe` path. This first checks the plan
or selected records, then rebuilds the service for the **same** architecture,
settings backend and API manifest. A wrong platform, lab image, wrong database
driver profile or divergent archive withholds the entire result. Inspect
`application_image` and `image_checked`. That flag covers the MOG image only.
Check the database, gateway, sidecar, operator and actual loaded images
independently. No flags authenticate a registry or a supply chain.

The default command prints the version and exits. Use the supplied entrypoint
with `serve` and the same arguments as the host plus `--inside-container`. Use
UID and GID 65532, a read-only root, dropped capabilities, no privilege
escalation, no devices or runtime socket, a private writable runtime tmpfs and
read-only identity mount. The [Compose plan](#compose) supplies a single-container
example. Preload the exact reference on each eligible machine. Check the resolved
platform manifest in the runtime. No module publishes images.

## Compose

Render one plan at a time with a tenant-specific working directory. The example
uses a local SQLite workspace. A distinct external volume named
`mog-north-workspace` must already exist with a writable root for UID 65532.
Backup and restore also use `mog-north-copies`. Use a dedicated directory
`./mog-private-r01` beside the plan for the read-only bundle. Ensure the JSON
used at render time is the one mounted at runtime.

~~~sh
python3 -B -S -m gridcore.deploy compose --arch "$ARCH" --bundle "$BUNDLE" \
  --slot r01 --image "$IMAGE" --action init > "$OUT/initialize.json"
python3 -B -S -m gridcore.deploy compose --arch "$ARCH" --bundle "$BUNDLE" \
  --slot r01 --image "$IMAGE" > "$OUT/serve.json"
python3 -B -S -m gridcore.deploy compose --arch "$ARCH" --bundle "$BUNDLE" \
  --slot r01 --image "$IMAGE" --check < "$OUT/serve.json"
~~~

All renderers write JSON. `--check` compares the exact regenerated plan with
stdin including the credentials slot, settings pin and image where present.
Unknown fields, duplicate keys, repeated options and changed values fail. Check
the original plan before Compose interpolation or Kubernetes defaulting. Reject
empty output and check command exit statuses. For an authorized rehearsal, review
`docker compose -f "$OUT/serve.json" config`, then run the one-shot
`docker compose -f "$OUT/initialize.json" run --rm maintenance` only on a new
volume. After verifying its result, `docker compose -f "$OUT/serve.json" up -d`
starts the serving plan. Never run initialization at every start. No handoff
command performs these actions on its own.

The API publishes only on host 127.0.0.1 port 8443. Enforce host firewall and
egress policy, including isolation from other containers. The front bridge is
not an egress firewall. Maintenance has no network, receives only settings,
has no listener and cannot restart itself. For a detached restore or backup use
`--action restore --copy-id drill --receipt "$RECEIPT"` or
`--action backup --copy-id drill`. Keep an offline encrypted copy elsewhere.

For PostgreSQL select `durability` equal to `single`, use a private dotted
DNS alias such as `writer.example.invalid` and add `--database-image "$PG_IMAGE"`.
The digest must match the [Bookworm platform pin](../lfe/catalog.py).
The included Compose service starts PostgreSQL directly as 999:999 from a
pre-initialized `mog-north-database` volume. It never initializes or migrates a
cluster. Mount `./database` with a corresponding `server.pem`, private `server.key`
and reviewed `pg_hba.conf`. Restrict login to TLS and SCRAM for the approved
database and service network. Keep PostgreSQL keys owner-only for UID 999.
The internal storage bridge has no published database port. The database
health check only establishes that the server responds. API readiness verifies
the writer, settings and privileges. Test the [actual Compose engine](https://docs.docker.com/reference/compose-file/services/),
native platform, mounts, IPC, shutdown, recovery and absence of unauthorized
reachability before trusting this file.

## PostgreSQL

Use PostgreSQL 17 with a currently maintained, independently verified patch
release. The synthetic integration baseline is 17.12. One private database and
application credential per tenant is the recommended isolation boundary. The
Kubernetes database shape for tenant `north` is shown here.

~~~json
{
  "host": "grid-rw.mog-north-storage.svc.cluster.local",
  "name": "planning",
  "durability": "synchronous"
}
~~~

On a physical machine, supply a reviewed DNS writer endpoint or `localhost`
with a matching SAN. Use `single` only if accepting the loss of the single
database host. The service requests a fresh read-write connection to port 5432,
TLS 1.3 with full chain and hostname verification, SCRAM channel binding,
a three-second connection timeout and bounded statements. DNS, network,
synchronous flush and host stalls can outlast a request budget. Test them.

1. Use a separate administrator to prepare a dedicated empty UTF-8 database
   and non-owner `mog_api` login with no elevated attributes or role memberships.
   Restrict public schema creation, database connectivity and network peers.
   Isolate the migration owner, replication, backup and service identities.
2. Drain traffic. For a fresh database run [transfer v2](../postgres/schema.sql)
   once as the schema owner, then [planning v1](../gridcore/planning.sql).
   For a verified existing transfer v2 database, back up and apply only the
   planning extension. Each script owns its transaction. Use a client configured
   to stop on SQL errors. No application path runs DDL on PostgreSQL.
3. As owner insert a row in `mog_planning.workspaces(tenant,origin,generation,case_limit)`
   using the approved settings and named parameters in a trusted provisioning
   tool. Insert the matching `mog.members(tenant,actor,role)` rows with roles
   `analyst` or `reader`. Change membership transactionally. Updates and deletions
   invalidate affected sessions. Never disable the triggers or bypass the
   reviewed scope. No management HTTP endpoint can grant a role.
4. Prove that the application role has row security enabled and cannot update,
   delete or truncate stored cases, revisions or audits. Test another tenant's
   cookie, ID and review cursor. Scope is set by trusted application code.
   Row filters alone cannot isolate arbitrary SQL executed by a compromised login.
   Review policies, ownership, function security, grants and membership changes
   independently of the subset checked by [the application](../gridcore/workspace.py).

### Logical recovery

Fence traffic independently of the service and record the release. Run
`baseline` on the original, take a consistent private backup, and run it again
before lifting the fence. Require matching row receipts and separately verify
the backup bytes. Protect the receipt away from the dump. The reconciliation
reader uses the ordinary application role in a read-only, repeatable snapshot.
It streams and hashes all scoped membership, budget, workspace, study, outbox,
case, revision and audit rows, replaying every stored transfer and energy case.
It counts active session rows separately. The scan is bounded to 15 minutes.

~~~sh
python3 -B -m gridcore baseline --bundle "$BUNDLE" --expect "$SETTINGS_PIN"
python3 -B -m gridcore reconcile --bundle "$RECOVERY_BUNDLE" \
  --expect "$RECOVERY_PIN" --receipt "$ROW_RECEIPT"
~~~

Use a fresh isolated target with a separately pinned connection and the
same registration, release and clock tables. A logical example uses
[pg_dump](https://www.postgresql.org/docs/17/app-pgdump.html)
`--format=custom --exclude-table-data=mog.sessions` and
[pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html)
`--exit-on-error --single-transaction` into an empty database with required
roles prepared separately. Use trusted backups only. Treat restore input
as privileged code. Keep network access closed. For a physical disaster
restore, invalidate browser sessions administratively on the isolated copy
before comparing. Require zero sessions and a matched receipt. Resolve role
revocations after the recovery point against an independent current register
before exposing clients.

The receipt omits sessions, sequence generators, configuration, object definitions,
grants and other tenants. Keep all writers fenced. As migration owner, run
[the read-only sequence check](../gridcore/verify_sequences.sql) on the recovered
writer with stop-on-error. It checks the five identity generators for the expected
increment and cache, forward progress past committed rows and remaining range.
A transaction cannot freeze a sequence. Do not run this check under load.
On failure, keep the copy isolated for investigation. Do not reset counters
automatically. Check row policies, extensions, constraints, triggers, TLS,
connections and grants separately.
Test a fresh write and a retry in a disposable copy *after* the comparison.
A receipt is useful only for the exact recovery point. For point-in-time recovery
between recorded receipts, reconcile the missing interval using independently
retained events and source records. Preserve evidence of possible loss.

## Kubernetes

These modules produce plans for an operator. They do not discover, install or
change cluster resources. Use compatible Linux nodes and a maintained Kubernetes
release supporting [ReadWriteOncePod](https://kubernetes.io/docs/concepts/storage/persistent-volumes/),
strict [supplemental group handling](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/),
Pod Security Admission, quotas, network policy and the requested topology spread.
Review native and third-party controller version skew. Validate with the actual
admission chain, CNI, CSI, runtime and hardware in an isolated environment.

### Application and volumes

`base` prepares the namespace, default deny, API service account and quota. It
also prepares the SQLite claims if selected. `kubernetes` contains the same base,
an allow policy, ClusterIP Service, PodDisruptionBudget and Deployment, plus
optional mesh objects. Keep the same field owner for repeated base objects.
Separate cluster-scoped and edge-owned changes for the responsible administrators.

~~~sh
python3 -B -S -m gridcore.deploy base --bundle "$BUNDLE" --arch "$ARCH" \
  --storage-class "$CSI_CLASS" > "$OUT/base.json"
python3 -B -S -m gridcore.deploy maintenance --bundle "$BUNDLE" --arch "$ARCH" \
  --slot r01 --image "$IMAGE" --action init > "$OUT/initialize-job.json"
python3 -B -S -m gridcore.deploy kubernetes --bundle "$BUNDLE" --arch "$ARCH" \
  --slot r01 --image "$IMAGE" --storage-class "$CSI_CLASS" > "$OUT/service.json"
~~~

1. Verify the base for a dedicated namespace `mog-<tenant>`. Preserve restricted
   admission and deny all unmatched traffic. Limit RBAC to operators for changing
   workloads, Secrets, policies, labels, ports and exec access. Enforce approved
   image digests and signed inputs at admission. The generator grants no RBAC.
   Pre-create an immutable `mog-private-r01` Secret with the exact bundle keys
   in this namespace. Use encrypted secret storage and controlled rotation.
2. Require an encrypted CSI class with reliable POSIX behavior, **Retain** reclaim
   policy, working node fencing and backup access. Workspace is 2 GiB, copy staging
   8 GiB. The 12 GiB quota allows a second 2 GiB workspace for rehearsal. Ensure
   both claims can attach to the same maintenance node. Check topology before
   binding. ReadWriteOncePod enforces one Pod mount on supporting CSI stacks.
   Different volume handles do not prove independent storage hardware.
3. Prepare a writable volume root for group 65532. With kubelet-managed fsGroup,
   ensure the root already meets `OnRootMismatch` requirements, including setgid
   and group access, so remounts do not recursively broaden owner-only files.
   Verify the effective behavior of the driver, including read-only restores.
   The program requires 0700 workspace children and private regular files.
   Refuse a driver that changes those permissions. Do not relax file checks.
4. A maintenance Job is suspended, with one attempt, no API token, no service
   listener, no mesh injection, no key material beyond settings, a 900-second
   deadline and no retry. Review the selected volume and job status. Release
   one Job only after independent authorization and fencing. A new workspace
   requires successful initialization before the Deployment starts.
5. Provision the external gateway and policy prerequisites. Check image
   resolution and admission on **every** eligible node. Start the Deployment
   only after the previous steps. Keep external access fenced until application,
   storage, authorization and recovery checks pass. Never delete the namespace
   as an upgrade or use automatic pruning on retained claims.

For PostgreSQL, omit `--storage-class` on the API's `base` and `kubernetes`
plans. Use a registered synchronous writer as described below. No local
maintenance Job or API data claim is generated. Two API replicas use a strict
two-host topology constraint, a rollout surge of one, zero requested unavailability
and 15 seconds minimum readiness. The PDB asks for one available Pod. A PDB
covers voluntary evictions and can intentionally block a singleton drain. It
does not protect against storage loss, node failure or a direct deletion.

Each API requests 250 millicores, 256 MiB and 32 MiB ephemeral storage with
limits of one CPU, 512 MiB and 128 MiB. The private runtime tmpfs is 8 MiB.
The namespace quota includes rollout headroom. Recalculate it for admission
defaults and sidecars. These are starting budgets. Size to measured working sets,
including TLS, large reports, Python, checkpoints, recovery, log growth, the
kernel and concurrent request limits. Scale across independent sites before
increasing contention within a single tenant.

### Database module

The optional [CloudNativePG](https://github.com/cloudnative-pg/cloudnative-pg)
plan assumes its reviewed operator, CRDs, RBAC, storage and webhook infrastructure
already exist. The operand must be an operator-compatible PostgreSQL 17 image
with an explicit version tag of 17.12 or a later 17.x patch and an approved
platform digest, such as the form `registry.example.invalid/team/pg:17.12@sha256:<digest>`.
The tag check alone cannot prove compatibility. The stock Compose image and
this operand have different contracts.

~~~sh
python3 -B -S -m gridcore.deploy database --bundle "$PG_BUNDLE" --arch "$ARCH" \
  --database-image "$OPERAND" --storage-class "$PG_CLASS" \
  --snapshot-class "$SNAPSHOT_CLASS" > "$OUT/database.json"
python3 -B -S -m gridcore.deploy snapshot --bundle "$PG_BUNDLE" --arch "$ARCH" \
  --copy-id drill > "$OUT/snapshot.json"
~~~

The cluster name is `grid` in a separate `mog-<tenant>-storage` namespace.
The plan includes ingress restrictions for the API, peer instances and
the operator. Operator selectors, API-server access, node health traffic,
replication, monitoring and egress allowlists are site-specific. Prepare
the namespace and the `mog-api-database` basic-auth Secret first. Its
`username` is `mog_api`. Sync the password to the separate API bundle using
an approved secret process. The database TLS CA must reach that bundle
independently. Check the writer SAN, TLS chain, SCRAM, operator network
requirements and actual HBA order. Run migrations as `mog_owner` through
a separately authorized administration path.

Plan for three separate hosts with 32 GiB per instance and additional capacity
for WAL, snapshots, repair and migration. Each instance requests 500 millicores
and 1 GiB, with limits of two CPUs and 2 GiB. The configuration requests one
synchronous acknowledgement from eligible standbys with required durability,
failover quorum, checksums, supervised primary upgrades and no remote superuser
access. Keep the [primary lease and isolation check](https://github.com/cloudnative-pg/cloudnative-pg/blob/v1.31.0/docs/src/failover.md)
enabled. The plan records the 1.31 lease defaults of 15 seconds duration, a
10-second renewal deadline, a two-second retry and one second after release.
These are coordination settings. They do not predict recovery time.
Verify the actual [replication configuration](https://github.com/cloudnative-pg/cloudnative-pg/blob/v1.31.0/docs/src/replication.md)
and operator behavior after bootstrap, during repair and after promotion.
A synchronous writer can block without a confirming replica. The application
checks durable settings and the presence of a replication sender. Only independent
privileged monitoring can confirm quorum, replay lag, fault domains and fencing.
Do not grant those privileges to the API.

The optional `snapshot` output is a separate, **active if applied** Backup
request. Use only with a configured cold snapshot profile, installed snapshot
controller and tested CSI snapshot class. It prefers a standby. A fallback to the
primary could interrupt service. Require explicit approval, healthy redundancy
and an outage budget. Keep snapshot ownership independent of the cluster.
Define site-managed encrypted offsite retention, continuous WAL archival and
[point-in-time recovery](https://www.postgresql.org/docs/17/continuous-archiving.html).
Neither the snapshot request nor a replica protects against every shared fault.
There is no automatic backup schedule, offsite store or continuous archive in MOG.

### Network and Istio

The default application ingress permits only Pods labeled
`app.kubernetes.io/name=mog-ingress` in `mog-edge` on TCP 8443. A plain private
L4 gateway must pass through the original TLS connection. There is no NodePort,
load balancer, public DNS or external gateway deployment. Egress is limited to
the required database Pods on 5432, cluster DNS on UDP/TCP 53 when needed,
and Istiod on TCP 15012 when mesh is selected. Verify all selectors, service
translation, NodeLocal DNS behavior and proxy ports with the actual CNI.
Policies are additive. Additional grants, host traffic and nodes require
separate controls. The database namespace needs its own site egress policy.

For the [Istio profile](../gridcore/mesh.py) add `--mesh-revision "$REVISION"`
to both `base` and `kubernetes`. Use a compatible, supported revision with a
[CNI installation](https://istio.io/latest/docs/setup/additional-setup/cni/),
revision-aware injection, `cluster.local` trust domain and the expected
`istio-system` selectors. Do not give the application network administration
capabilities. Keep the database and maintenance outside this mesh profile.

* The gateway service account is `mog-ingress` in `mog-edge`. The separate
  administrator owns both its deployment and the generated Gateway,
  VirtualService and DestinationRule. Preserve host uniqueness and SNI.
* [TLS passthrough](https://istio.io/latest/docs/tasks/traffic-management/ingress/ingress-sni-passthrough/)
  preserves the client's certificate exchange to the API. DestinationRule
  requests `ISTIO_MUTUAL` for the outer connection, and the API port is opaque
  TCP. Strict PeerAuthentication and an ALLOW policy restrict the workload
  identity to the gateway on 8443. Do not terminate the inner TLS at the gateway.
* Preload and verify the proxy image. Require injection at admission and test
  absence of a direct path. Mesh identity can require a separately projected,
  audience-bound token for the sidecar. The application may never mount it.
  The annotations request 100 millicores and 128 MiB per proxy, limited to
  500 millicores and 256 MiB. Budget for additional controllers and validators.
* Test denial for incorrect SNI, missing client certificates, unauthorized
  workloads and a missing proxy. Exercise rotation, stale trust, control-plane
  outage and sidecar shutdown. Neither namespace labels nor a ready API socket
  establish that mesh policy is effective.

### Compare an observed rollout offline

Keep two separate inputs. Regenerate the **intended** plan from approved settings,
source, architecture, slots and digests. Collect a private `v1/List` containing
the **observed** objects with their actual identities and statuses. Use a separate
authorized collector. Do not include secrets, keys or unrelated resources.

Include each resource named by the `kubernetes` service plan, the one active
ReplicaSet, all its serving Pods and every
[EndpointSlice](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/)
for the API Service. Include the two bound PersistentVolumes for SQLite and
the edge-owned mesh objects when selected. For delayed-binding
storage, rehearse a backup to bind the copies claim first. Omit obsolete scaled-down
ReplicaSets. Reject active leftovers independently. Use a complete, consistent
selection with no continuation marker, at most 4 MiB, from a settled rollout.
Capture time, resource versions, provenance, signature and independent verification
of completeness belong to the collector. Multiple API reads are not atomic.

~~~sh
python3 -B -S -m gridcore.deploy kubernetes --bundle "$BUNDLE" --arch "$ARCH" \
  --slot r01 --image "$IMAGE" --storage-class "$CSI_CLASS" \
  --observe --csi-driver "$CSI_DRIVER" < "$OUT/observed.json"
~~~

For PostgreSQL omit both storage flags. For mesh include the same revision and
`--proxy-image "$PROXY_IMAGE"`, an independently reviewed, digest-pinned image.
The [checker](../gridcore/observed.py) compares selected fields, including
controller UIDs, replica counts, Pod readiness, distinct node names, application
command, mounts and security settings, principal policies, image IDs and bound
claim references. The service and database checks require a single IPv4 ClusterIP,
cluster-wide internal traffic and the default EndpointSlice controller. They
match ready, serving, non-terminating destinations against Pod UIDs, addresses
and ports. A Pod repeated across slices counts once. An inconsistent duplicate
or incomplete set fails the check. Confirm the actual network routes separately.
The checker expects exact unit spellings, manifest IDs and a narrow CNI sidecar
shape. Unknown mutations or alternate runtime representations may require
a separate mapping. It rejects a missing proxy or a sidecar mounting application
volumes. It does not contact the cluster, verify the operator, inspect Envoy state,
validate a physical disk or attest the capture. Test effective behavior separately.

### Check a settled database capture

For the optional three-instance module use a **different** private List and
an independently recorded UTC capture time. Capture every selected object
including UIDs, ownership, status, resource references and the complete
writer endpoint list. Keep the relevant resource versions, collector identity
and acquisition window separately. Never include Secret objects or raw
credentials. Protect captures as sensitive infrastructure records.

* Include the database Namespace, ingress NetworkPolicy and Cluster. Include
  the three PostgreSQL Pods, their PGDATA PVCs and bound PVs, the `grid`
  coordination Lease, the `grid-rw` Service and all its EndpointSlices.
* For a completed cold backup include its Backup, VolumeSnapshot,
  VolumeSnapshotContent and VolumeSnapshotClass. Supply the original
  `--snapshot-class` and `--copy-id`. Omit the copy ID and those four records
  to check only the settled database. Preserve the class option if the
  reviewed database plan included it.
* Obtain the CSI driver name and capture instant from trusted site records.
  Use a UTC timestamp ending in `Z`, for example `2027-01-01T00:00:12Z`.
  Repeat the capture if a rollout or a primary change crossed the acquisition
  window. Do not adjust a timestamp to make the comparison pass.

~~~sh
python3 -B -S -m gridcore.deploy database --bundle "$PG_BUNDLE" --arch "$ARCH" \
  --database-image "$OPERAND" --storage-class "$PG_CLASS" \
  --snapshot-class "$SNAPSHOT_CLASS" --copy-id drill --observe \
  --csi-driver "$DRIVER" --observed-at "$CAPTURE_UTC" < "$DATABASE_LIST"
~~~

The [comparison](../gridcore/storage_records.py) checks selected plan fields,
one reported primary, agreement with the renewable lease and one ready
IPv4 destination, distinct node names and three separate retained CSI
handles. It expects a stable capture within the renewal deadline, one database
container per Pod, ReadWriteOnce storage, PGDATA only, exact capacity units
and no pooler in the writer path. It can also compare the source handle,
object UIDs, completion and retention of a single
[CSI snapshot](https://kubernetes.io/docs/concepts/storage/volume-snapshots/).
Other configurations need independent qualification. Operator defaults can add
fields, and only the selected ones are checked. A matching report cannot
verify the clock, collector, absence of omitted objects, actual disk independence,
database replication, fencing, network traffic or recoverability. Inspect the
effective server configuration and WAL flush positions as a separate operator.
Run a real restore before relying on any backup.

## Health and incident response

A supervisor probes the service through a private Unix socket. It does not use
the HTTPS listener, depend on a browser session or consume the tenant's API budget.
Use the account that owns the private runtime directory.

~~~sh
python3 -B -S -m gridcore probe live --runtime "$RUNTIME"
python3 -B -S -m gridcore probe ready --runtime "$RUNTIME"
python3 -B -S -m gridcore probe metrics --runtime "$RUNTIME"
python3 -B -S -m gridcore probe prometheus --runtime "$RUNTIME"
~~~

* `live` tests a responsive event loop. `ready` additionally requires a recent
  successful storage check and open admission. `metrics` returns
  `mog.service-status/v1`, including active work, requests, cumulative duration,
  client and server errors, response delivery errors, storage failures, check age,
  hold and backend details. Counters reset on process replacement. Count deltas
  and measure tail latency independently. No public scrape endpoint is exposed.
* `probe sample` adds process identity and latency counts for [bounded offline
  trials](service-review.md). A trusted supervisor can collect samples while
  admission is closed. Keep the socket owner-only. The reviewer and any
  assistant use saved data in a separate context.
* `probe prometheus` writes one sample in the
  [Prometheus text format](https://prometheus.io/docs/instrumenting/exposition_formats/).
  No monitoring package runs inside MOG. A private supervisor may collect
  successful output for a site-owned monitoring system. Never share the
  socket with an untrusted collector. It can request a drain. Check exit
  status, enforce a freshness deadline and alert on missing samples.
  `mog_service_capacity_refusals_total` counts full admission slots.
  `mog_service_storage_failures_total` counts storage holds.
  `mog_service_request_duration_seconds_total` is cumulative elapsed time
  after handshake, including refused requests. It cannot give percentiles.
  Storage age and SQLite file and free space are omitted when unknown.
  Protect the aggregate metrics with the same network and custody controls as logs.
* Storage checks usually run every six to seven seconds. Failure retries use
  one, two, four and eight seconds plus jitter. At a check age of 30 seconds
  admission closes. A responsive process can recover without being restarted.
  If the check itself hangs, isolate the host and investigate storage and DNS.
  Kubernetes probes use the in-image entrypoint with `/run/mog/health`.
* TLS handshakes have a five-second timeout. The HTTP/1.1 adapter admits at most
  four requests after authentication. Each connection handles one GET or POST,
  up to 64 headers and a 16 KiB header limit. It rejects transfer encoding,
  compressed bodies and unrecognized request forms. It allows eight seconds
  for request input and five for response drain. Bound concurrent handshakes,
  file descriptors, clients and rates at the site edge. The admission count
  does not cap unfinished TLS handshakes or provide general flood protection.
* A transition or periodic summary is a small JSON line. Aggregate by instance
  and release in a private log sink. Do not log bodies, cookies, tokens, URL
  identifiers, request headers, database errors containing data or peer subjects.
  Collect transport denials and privileged actions separately under local policy.
  Protect logs, backups and audit exports from the application administrator.
* `probe drain` closes new admission until restart. SIGTERM also stops the
  listener and lets accepted work finish. Both deployment plans allow a
  45-second grace interval. Measure slow requests, sidecar drain and shutdown.
  Treat a lost acknowledgement as uncertain and retry the *same* idempotent
  operation only after readiness and session checks. Do not generate a new key.

| Condition | Built-in behavior | Operator action |
|---|---|---|
| No ready instances, repeated 503s, storage failures or stale check | Refuse admission. Keep liveness independent of a database outage. | Page the responsible team. Check network, clock, credentials, disk, role drift and writer availability. Do not start another writer to clear an alarm. |
| Dropped response, timeout or ambiguous commit | The client may not know whether a write committed. The database retains the key if it did. | Retry with the same identity, key and body after bounded backoff with jitter. Inspect the acknowledged head. Do not automatically retry a changed body or a non-idempotent operation. |
| 401, 403, 409, 422 or 429 | Authorization, conflict, semantic or rate checks can reject work. | Reauthenticate on session loss. Check permissions, source and head. Correct invalid input. Respect the request budget and Retry-After. Investigate an unverifiable case independently. |
| SQLite space exhausted or file replaced | Hold below 256 MiB free or at 384 MiB workspace size. Identity and inode checks reject replacement. | Alert earlier, for example at 512 MiB free or 300 MiB used. Preserve the volume, stop admission, add space or archive a verified generation. The offline copy limit is 512 MiB. Enlarging a disk does not raise the file limit. |
| Server, process or node loss | A supervisor can restart a failed process. A volume replacement requires fencing. | Inspect restart counts, pressure and storage attachment. Check active writer uniqueness and confirm a known receipt after replacement. |
| Writer, quorum or control plane lost | The service has no local fallback writes. In-flight commits may wait. | Fence the former writer, verify WAL positions, restore replicas under the approved operator and verify the endpoint before release. Avoid independent promotion systems. |
| Relay or consumer unavailable | The source keeps committed revisions. Delivery can be duplicated or delayed. | Alert on oldest unprocessed age, offset failures and remaining retention. Reconcile the prefix and rebuild from source in a fresh inbox if needed. |
| Mesh or trust failure | A healthy application probe can coexist with a broken route. | Check outer authorization and inner TLS independently from an authorized synthetic client. Keep access closed until direct-path denial and certificate checks pass. |

For a site service-level objective record the fraction of successful **eligible**
requests, p95 and p99 latency, age of the last verified recovery copy, replication
lag and time to recover verified service. Track error budgets separately for
the API, storage and optional subscriptions. Define thresholds and on-call
ownership before any uptime promise. Measure end-to-end from the client,
including DNS, the gateway and TLS. Silence from a failed collector is an alarm.

## SQLite recovery and release changes

1. Record the last trusted review head, prefix receipt, release and configuration.
   Drain and stop the API. For Kubernetes obtain a maintenance window, pause
   reconciliation of the old deployment, scale to zero and confirm termination
   and storage fencing. Preserve all journals and files. The application opens
   existing files only and lets SQLite recover an interrupted transaction.
   External storage-level fencing is still mandatory.
2. Use `backup` or the separate backup Job. Only a temporary copy has its
   sessions scrubbed. The tool checks integrity, replays stored reports and
   reviews and requires matching write-audit counts. Record both the file digest
   and the outer identity-bound `receipt` separately. Keep an encrypted
   offsite copy and independently test readability. A staging PVC shares the
   cluster's failure risk.
3. Restore to an **absent** directory. In either renderer `--volume-slot green`
   selects a distinct `workspace-green` claim or `mog-north-workspace-green`
   volume. Use that same suffix for the new base, restore and serving plans.
   It is independent of the credential `--slot`. The backup staging claim stays
   the same. Do not run both generations against a shared identity or accept
   concurrent writes while comparing. Preserve the old volume throughout.
4. Test a fresh login, rejection of the old session, a known export, a retry and
   the review cursor. Investigate any gap after the restore point. Client retries
   that postdate the last durable copy can lose their idempotency rows. Resolve
   them from independent evidence before resubmission. A new history must use
   a new generation. Never truncate audits to create space.
5. For an upgrade, preserve the source, base, wheels, database scripts, previous
   reader, protected receipts and exact release digest. Rehearse on a restored
   copy. Compare storage, browser, TLS and evidence behavior. Verify that
   credentials still map to the intended person across old and new releases.
   SQLite requires replacement under the single-writer lease. PostgreSQL permits
   rolling API changes only with proven schema, replay, role and event compatibility.
6. Halt on divergence. If no incompatible data has been written, roll the
   application back to the previously approved image, secret slot and storage
   target. A Kubernetes rollout rollback alone cannot undo schema or data
   changes. After new writes, preserve both histories, fence traffic and use an
   approved forward migration or separately reconciled restore. Require human
   release. Avoid destructive down-migrations and unsupervised failback.

The recovery point is the last independently verified durable state. The downtime
budget includes detection, fencing, provisioning, restore, verification, fresh
identity checks and traffic cutover. Set a site-specific maximum data loss and
maximum interruption, then exercise both. Local copies alone do not cover site
loss. Protect storage keys, DNS and time configuration, release artifacts,
namespace policies, identity configuration and the independent backup catalog.

## Acceptance drills

From the trusted source, run the complete suite and the operator command checks.

~~~sh
python3 -B -S -m unittest discover -s tests -v
python3 -B -S -m gridcore version
python3 -B -S -m gridcore.qualification
python3 -B -S -m gridcore.replication_lab
python3 -B -S -m gridcore.transport_lab
python3 -B -S -m gridcore.kafka_lab
~~~

Without the explicit flag the four labs print a disabled status. A disabled
result is not a qualification. The [browser workflow](../tests/browser/energy.cjs)
accepts `--gridcore` and uses leased SQLite workspaces through a test pipe.
Follow the [existing browser prerequisites](energy-operations.md#credits-and-tests).
That path uses real browser code and WSGI responses, without a TLS listener.

For authorized isolated tests use disposable Linux guests, loopback only, no
published ports, host credentials, external mounts, service tokens or equipment
access. Require a read-only root, unprivileged UID/GID 65532, dropped capabilities,
one CPU and a private writable `/tmp`. Run one lab at a time from a reviewed
source tree with its approved test dependencies on the guest import path. The TLS
labs use the image entrypoint at `/opt/mog/gridcore/entry.py`, wheels under
`/opt/lfe/python` and guest OpenSSL. The test harness belongs outside the serving
image. Use `--run-disposable-lab` with the corresponding module only inside
that environment. Require exit 0 and a matched status. Confirm cleanup separately.

### Reproduce the isolated labs

The [lab builder](../gridcore/lab_image.py) creates separate, finite archives
with no automatic start. The service and lab inventories are different. Use
`transport` for the SQLite TLS test, `postgres` for both logical and replicated
recovery, or `kafka` for the isolated broker. Only the PostgreSQL profile
combines the matching Python and database bases. The Kafka profile takes
a JDK, broker and client from the existing data-services lock. Nothing here
requires putting test certificates, a broker or database tools in the API image.

~~~sh
PROFILE=transport
python3 -B -S -m gridcore.lab_image inputs --arch "$ARCH" --profile "$PROFILE"
python3 -B -S -m gridcore.lab_image build --arch "$ARCH" --profile "$PROFILE" \
  --cache "$CACHE" --archive "$OUT/$PROFILE.tar" > "$OUT/$PROFILE.json"
python3 -B -S -m gridcore.lab_image verify --arch "$ARCH" --profile "$PROFILE" \
  --cache "$CACHE" --archive "$OUT/$PROFILE.tar"
~~~

First verify the loaded lab reference and platform manifest against the private
receipt. Use a host with no other workloads or mounted secrets. An example
for a separately authorized, preloaded copy on a Linux container engine follows.
Replace `LAB_IMAGE` with the exact local lab reference. Do not mount the data
volume, bundle or cache. Confirm host and runtime policy independently.

~~~sh
docker run --rm --pull=never --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user 65532:65532 --cpus 1 --memory 512m \
  --pids-limit 128 --tmpfs /tmp:rw,nosuid,nodev,size=384m,mode=1777 \
  "$LAB_IMAGE" transport --run-disposable-lab
~~~

The PostgreSQL image accepts `postgres` or `replication` in place of `transport`.
Select the Kafka image and `kafka` for the broker test, allowing 768 MiB of memory.
The default command lists the supported exercises and exits disabled. The
[lab entrypoint](../gridcore/lab_entry.py) checks read-only root, loopback-only
networking, capabilities, UID, GID and no new privileges. These checks are
necessary but cannot verify container isolation on their own. Temporary keys
and lab-only database settings are unsuitable for serving. Treat all results
as unauthenticated synthetic observations.

### Browser through the isolated service

Use the same local browser prerequisites and detached synthetic reports as
the [planning test](energy-operations.md#credits-and-tests). The optional
`--guest` path requires a trusted, executable launcher supplied by the operator
outside the repository. Each invocation must start a **new** isolated lab,
forward only stdin and stdout, preserve stderr separately, check its exit
code and confirm removal. Use the launcher with the matching lab reference.
For example, place the following in an owner-only script with an absolute path
on an already approved Docker host. Set `LAB_IMAGE` and `MOG_TEST_BACKEND`
in the environment before running the test.

~~~sh
#!/bin/sh
set -eu
exec docker run --rm -i --pull=never --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user 65532:65532 --cpus 1 --memory 512m \
  --pids-limit 128 --tmpfs /tmp:rw,nosuid,nodev,size=384m,mode=1777 \
  "$LAB_IMAGE" "browser-$MOG_TEST_BACKEND" --run-disposable-lab
~~~

Set `MOG_TEST_GUEST` to that absolute path. Use `MOG_TEST_BACKEND=sqlite` with
the transport image or `MOG_TEST_BACKEND=postgres` with the PostgreSQL lab.
Run `node tests/browser/energy.cjs --guest` once per profile. Compare calculation
digests for the same fixed inputs with the original run. Confirm both guest
receipts, including the request counts. The launcher example needs independent
runtime qualification. No container engine access is given to MOG or the guest.

The [test bridge](../gridcore/browser_lab.py) binds contexts to disposable
certificates and two synthetic tenants. A browser intercept relays requests
over the pipe. A loopback HTTPS client inside the guest verifies the server
and presents the appropriate certificate. The service uses real TLS, HTTP,
authorization, transactions and replay, with a fixed study clock. The database
profile uses a private Unix socket. This exercise cannot validate a browser's
certificate picker, a network gateway, DNS, real users or cluster failover.
Never connect this test bridge to a serving installation.

### Acceptance matrix

| Exercise | What the exercise can establish | Additional site evidence |
|---|---|---|
| [Volume tests](../tests/test_gridcore_volume.py) and [transport](../gridcore/transport_lab.py) | Actual SQLite crash rollback, role changes, mTLS, session, request refusal, withdrawal and return of readiness, bounded admission, drain, restart, client leaf rotation and restore. Allow more than 256 MiB free **in the temporary filesystem**. | Power loss, torn writes, low disk, remount, issuer rotation, operator recovery and end-to-end browser certificates |
| [PostgreSQL qualification](../gridcore/qualification.py) | PostgreSQL 17.12 and Psycopg 3.3.11, concurrent retry, row scope, privilege drift, non-superuser migration, forced write and commit failures, restart, logical restore and deliberate sequence drift | Separate hosts, realistic concurrency, credential and operator changes, protected scheduled backups, sequence and restore-point checks |
| [Replication](../gridcore/replication_lab.py) | Two server processes in one guest, checked base backups, streaming quorum, confirmed stop, manual promotion, replacement standby, TLS reconnect and idempotent retry | Automated election, partition and fencing, zone failure, DNS convergence, resumable WAL archive, failback and real RTO/RPO |
| [Relay](../gridcore/kafka_lab.py) | Single Kafka 4.4.0 KRaft broker, synthetic review pages, duplicate delivery and consumer restart with confluent-kafka 2.16.2 | Broker authentication, independent nodes and storage, ACLs, ISR loss, network splits, capacity, retention and group reassignment |
| [Plans](../tests/test_gridcore_deploy.py) and [saved records](../tests/test_gridcore_observed.py) | Deterministic generation, drift, claim ownership, proxy checks and rejection using synthetic records | Compose engine, server-side validation, admission mutations, actual Pods, CSI, snapshot restore, quorum, policy reachability, real proxy identities and workload latency |

Test each supported architecture natively before release. Measure resident and
peak memory, CPU throttling, file descriptor use, fsync latency, log growth and
storage capacity at normal load, maximum accepted input and during maintenance.
Include long-running soak tests, faults under load, renewal, restart loops,
backup restoration to a different site and operator handover. Keep a signed
and independently protected record of passes, misses, timestamps and versions.

## Software and maintenance

The [MOG source](../LICENSE) is Apache-2.0. The service reuses existing pinned
components. No package manager, registry or install script runs during service
startup. Review all transitive notices and obligations before redistributing an
image. The source license does not change third-party terms.

| Component | Boundary and terms |
|---|---|
| [CPython](https://www.python.org/psf/license/) and [SQLite](https://www.sqlite.org/copyright.html) | Python license and public-domain SQLite. The physical host supplies SQLite. The Linux service uses the locked Python Bookworm base, with separately licensed OS and TLS libraries. |
| [h11 0.16.0](https://pypi.org/project/h11/0.16.0/) | MIT HTTP/1.1 parser. The endpoint supplies TLS, connection bounds and scheduling. Include its notice. |
| [PostgreSQL](https://www.postgresql.org/about/licence/) and [Psycopg](https://pypi.org/project/psycopg/3.3.11/) | PostgreSQL License. The additional Python driver and binary wheel are LGPL-3.0-only. [typing-extensions](https://pypi.org/project/typing-extensions/4.16.0/) uses PSF-2.0. Review bundled libpq, crypto and other libraries, notices, corresponding source and replacement rights. A binary wheel needs its own patch cycle. |
| [Apache Kafka](https://github.com/apache/kafka/blob/trunk/LICENSE) and [confluent-kafka-python](https://github.com/confluentinc/confluent-kafka-python) | Apache-2.0 client and broker, with separate native [librdkafka](https://github.com/confluentinc/librdkafka/blob/master/LICENSE) and JDK terms. These belong to a separate subscriber or lab. |
| [Kubernetes](https://github.com/kubernetes/kubernetes/blob/v1.36.0/LICENSE), [Istio](https://github.com/istio/istio/blob/1.32.0/LICENSE), [CloudNativePG](https://github.com/cloudnative-pg/cloudnative-pg/blob/v1.31.0/LICENSE) and [Compose](https://github.com/docker/compose/blob/main/LICENSE) | Apache-2.0 projects. Bring a reviewed Linux container engine, CNI, CSI, registry or offline image transfer, ingress, PKI, backup and monitoring stack. Separate distributions and plugins have their own terms. No proprietary desktop runtime is required. |

The offline schema references are Kubernetes 1.36, Istio 1.32 and CloudNativePG
1.31. Choose supported patches at deployment time and recheck the
[Kubernetes lifecycle](https://kubernetes.io/releases/),
[Istio support table](https://istio.io/latest/docs/releases/supported-releases/)
and [operator matrix](https://github.com/cloudnative-pg/cloudnative-pg/blob/v1.31.0/docs/src/supported_releases.md).
Version overlap is a starting point for a compatibility test. Rebuild and requalify
pinned images when any upstream component changes. Budget for physical servers,
storage, standby capacity, network isolation, security maintenance and operators.
