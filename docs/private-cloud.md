# A private cloud for synthetic grid studies

A small team can run the transfer and energy planning tools in **one process with a
local volume**. Teams that need a second application instance can move the transaction
boundary to PostgreSQL. The browser, study inputs, calculations and human review
contract stay the same. No cloud account, broker, cache, GPU or cluster is required
to study a site. See [how to run and recover the service](private-operations.md).

This is decision support for invented data. Keep the service outside protection,
dispatch and equipment networks. It has no field telemetry, command, bid, automatic
approval or switching interface. No availability, regulatory or safety qualification
follows from running the software. Keep the existing [offline tools](energy.md)
available when there is no trusted server.

## Request and evidence paths

~~~mermaid
flowchart LR
    H[Analyst or reader] -->|Client TLS| G[Optional private passthrough gateway]
    H -->|Client TLS on a physical host| S
    G -->|Optional outer Istio mTLS| S[Private endpoint]
    S --> T[Transfer and planning API]
    T --> C[Deterministic CPU calculations]
    C --> R[Checked scenario, result and human review]
    R -->|One transaction| D[(SQLite or PostgreSQL)]
    T -->|Sessions, budget and audit| D
    D -->|Replay on read| T
    T -->|Authenticated review page| I[(Private subscriber)]
    I -. Optional relay .-> K[Kafka]
    W[Separate numerical workers] -->|Detached result and receipt| R
    O[Local operator] -->|Owner socket| S
    D -->|Fenced backup| B[Detached recovery copy]
~~~

The gateway can route by server name. The inner client certificate is verified by
[the application endpoint](../gridcore/http.py). A supervisor uses an owner-only
Unix socket. Numerical workers consume explicitly transferred inputs and exit.
A reviewer imports their output. The web process has no scheduler, broker client,
container socket, Kubernetes API token requirement or connection to a solver service.

| Domain | Record and owner | Invariant |
|---|---|---|
| Inventory and limits | The [site request](../energy/model.py) owns typed loads, solar, storage, fleet participation, turbine assumptions, availability and connection options. | Synthetic inputs have units and source declarations. A missing value can hold a calculation. A different site or profile produces a new case. |
| Hardware and asset management | [Hardware twins](hardware.md) connect equipment, components, evidence, sampled signals and human decisions. | An analyst supplies a bounded file or selects a saved study. The host keeps audit receipts. Read-only imports, model output and synthetic exercises have distinct rules. No field connection. |
| Electrical topology | The site balance uses one bus. The optional [feeder](../energy/feeder.py) and [four-bus study](continuity.md) have explicit electrical parameters. | Asset IDs and intervals link inputs and reports. A physical server, a Kubernetes node and an electrical bus have separate identities. No inferred impedance or automatic network model merge. |
| Scenario and calculation | [Planner](../energy/study.py) owns `mog.energy/v1` → `mog.energy-report/v1`, with calculation and clock digests. Transfer studies retain [their own API](openapi.json). | A maximum of 48 intervals, 60 KiB of planning input and a 2 MiB report bound individual work. Price, reserve, outage and island assumptions remain visible. Nothing here establishes AC feasibility, interconnection approval or economic optimality. |
| Evidence and human review | [Review](../review/core.py) binds the calculation, inputs, sources, timestamps and result. Each change cites the previous head. | The original report stays intact. A proposal requires another analyst to respond. Withdrawal and expiry affect later use. A review is never engineering signoff. |
| Access and custody | One configured tenant and origin per service. A [trusted workspace](../gridcore/workspace.py) supplies the actor and role to the original application. | Every API read goes through authorization, session or login checks and a transaction. A failed replay withholds the affected result. No stale replica or cache serves a degraded view. |
| Integration | [Finite LF Energy studies](lfe-kubernetes.md), [file exchange](exchange.md), evidence packets and [review notifications](#review-notifications) have distinct contracts. | A saved notification is a minimal pointer. The recipient needs independent permission to inspect the source. The new service neither starts LF Energy workers nor inherits their release approvals. |

A user can import the same request, compare sites or dispatch policies, and recheck
the exact heads through [the planning API](energy-operations.md#planning-api).
Study data lives in immutable reports. There is no separate mutable asset master,
high-rate telemetry store or geographic network service. Imported records require
their own provenance. A content hash binds bytes. Operators independently establish
who supplied them and which release, generation and time they trust.

## Choose the smallest deployment

| Need | Modules | Failure and scaling boundary |
|---|---|---|
| Disconnected individual | Existing CLI or one finite worker | Retain request and receipt locally. No durable service or identity provider needed. |
| Private workstation or physical server | `gridcore`, h11, SQLite, private volume and a client CA | One owner with local file locking. Backups and upgrades have a maintenance window. No shared database daemon. |
| Small private installation | Compose API with external workspace volume **or** Compose API plus a preprovisioned PostgreSQL 17 service | One host, local published port, operator-provided durable storage and certificates. A restart policy handles process exits. A failing health check alone cannot repair a database. |
| Small Kubernetes site | Namespace, Service, single Recreate Deployment, two retained ReadWriteOncePod claims and separate maintenance Jobs | The scheduler can replace the process. Replacement depends on detach, fencing, working CSI and a suitable node. One writer implies downtime. |
| Replicated private installation | Two API replicas, one dedicated PostgreSQL writer, synchronous standby capacity and optional three-instance CloudNativePG plan | API Pods have no persistent application state. Use separate fault domains and a proven writer endpoint. Loss of quorum can stop progress. The database operator owns election and replication. |
| Workload authentication | Add the [Istio module](../gridcore/mesh.py) to either Kubernetes application plan | The edge and mesh are separately managed. Require injection, narrow ingress and both TLS layers. The direct physical path has no mesh dependency. |
| Asynchronous integration | Pull ordered review pages into private SQLite. Optionally inject Kafka clients in another process. | No broker on the request path. Replay and isolation belong to the subscriber. |

**One tenant is a scaling boundary.** The SQLite process serializes requests under a
private lease and immediate database transaction. PostgreSQL connections serialize
per tenant under the existing transaction advisory lock. This preserves idempotency,
role changes and quotas across hosts. More replicas improve replacement options
and handle TLS and static assets. They cannot multiply the write rate of one
workspace. Measure queue time before adding replicas. Separate independent tenants
by origin, keys, volume or database, deployment and backup custody. A future
multi-writer design needs an explicit conflict model and new tests for causality.

## Service change review

The owner can retain [bounded process samples](service-review.md#inspect-one-process)
outside the service. A separate offline process checks one window or compares
two rehearsals of an API image replacement. It reuses the application inventory
and deployment resource declarations. Text, HTML, JSON and optional stdio tools
share one evaluation. No extra service runs in the request path. Keep operator
access, client identity, release custody and the assistant separate. See the
[scope and evidence limits](service-review.md#interpret-a-result).

## Transactions and compatibility

1. A client presents a trusted, pinned TLS leaf. The service owns the subject.
   The HTTPS origin, secure cookie, CSRF token, role and budget still apply.
   Each application instance accepts up to four concurrent requests and uses
   two request threads. Static assets require a bound client. The API checks
   membership and role independently. No public management port exists.
2. The service validates the typed request and checks the actor's idempotency
   key. A capture stores its immutable artifact, first revision, structured
   notification and audit in the same transaction. A later review appends a
   revision only at the expected head. A failed commit cannot return a success
   object. Treat a broken connection or commit warning as an unknown outcome.
3. After a lost response, send the same operation, subject and key. The original
   accepted head is in `acknowledged_head`. The returned case can have newer notes.
   A new operation needs a new key. Conflicting reuse or a stale head returns 409.
   Check the latest state before deciding whether to compose another review.
4. [Storage replay](../energy/storage.py) recalculates the report and checks the
   artifact, revision sequence, actors, notices and write audits. The app includes
   only the allowed projection. A summary, expired source, withdrawal or challenge
   carries no permission to operate equipment.

The SQLite extension keeps its existing v1 schema and adds a separate
`mog.private-volume/v1` identity file. The [PostgreSQL planning migration](../gridcore/planning.sql)
adds `mog_planning` v1 after [transfer v2](../postgres/schema.sql). Session, membership
and budget tables are shared. The planning audit references planning cases, while
the transfer audit keeps its study foreign key. A transaction-local search path
selects the correct audit. An old transfer reader can still read old transfers.
Running the base adapter alone does not expose the new planning routes.

No automatic migration, fallback to an empty database, dual write or cross-backend
replication is available. Retain old code, clock data and approved images to replay
older versions. Pin new schema and event revisions explicitly. Changes that alter
calculation digests or replay semantics need a parallel reader or a new generation
with separately verified historical access. Test an additive migration before
switching clients. Never rewrite history to make a new reader accept it.

## Review notifications

An analyst with the same [session protocol](transfer.md) can call
`GET /v1/energy/changes`. Omit `X-MOG-Head` for the beginning. To continue, send
the last committed cursor in that header. Obtain the stream from the local
`gridcore settings` command on approved configuration. There are no URL parameters. A malformed
cursor returns 400, an unknown or ambiguous head returns 409 and a reader receives
403. Store the expected stream independently of the first received page.

| `mog.review-page/v1` field | Meaning |
|---|---|
| `revision`, `stream` | Fixed revision and SHA-256 of canonical JSON `["mog.review-stream/v1",tenant,generation]`. No role or credential is encoded. |
| `after`, `cursor` | Exclusive input head or null, then last returned head. An empty page retains the input head. Never advance from an uncommitted page. |
| `events`, `more` | Up to eight [CloudEvents 1.0](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md) objects. A true flag means another row existed in this transaction. More rows can arrive later. |

The JSON page is a MOG envelope, not a CloudEvents batch transport. Each event
carries source `urn:mog:review:v1`, a revision hash as ID, the result digest as
subject, UTC time, action, index and previous head. The data always states synthetic
mode and no operational authority. Study inputs, actor names and review reasons
stay in the source system. Digests and timing can still be sensitive. The service
replays each referenced case, including the cursor case, before returning a page.
The audit binds the page digest. Existing transfer outbox records are separate.

The committed revision table is the outbox. Database row order is internal to a
generation. Preserve that order during recovery. In particular, SQLite
[can change implicit row IDs](https://www.sqlite.org/rowidtable.html) during a
rebuild. Use the supported backup path. Never vacuum, compact, resequence,
merge histories or repoint an old stream at a different source.

[Subscriber storage](../gridcore/changes.py) accepts at most 16 KiB per page.
One private database holds one stream and purpose. A page and its cursor commit
together. Duplicate positions must have identical canonical bytes. A missing
parent, conflicting successor, gap or regressed source withholds advancement.
Full checkpoint inspection replays the local chain and computes a prefix receipt,
independent of page boundaries. Compare against a trusted matching prefix before
recovery. A record cannot authenticate its sender. Use an authorized channel.

~~~sh
python3 -B -S -m gridcore consume --inbox "$INBOX" --stream "$STREAM" --new < "$FIRST_PAGE"
python3 -B -S -m gridcore consume --inbox "$INBOX" --stream "$STREAM" < "$NEXT_PAGE"
python3 -B -S -m gridcore checkpoint --inbox "$INBOX" --stream "$STREAM" --receipt "$PREFIX_RECEIPT"
~~~

Use a private, owner-only, durable directory outside the checkout. `--new` requires
an absent destination and a first page. To establish an initial receipt, omit
`--receipt` and protect the output separately. Rebuild into a new inbox if trusted
history is missing. Do not discard an inconsistent copy before investigating.

### When to add a broker or cache

* **Kafka is optional.** Use [the relay](../gridcore/relay.py) when separate
  subscribers need retained replay. Inject configured clients and separate
  durable SQLite connections for `publish` and `consume`. Use sqlite3's default
  legacy transaction control with rollback journal mode DELETE, a private file,
  no attached databases and no temporary tables. The relay rejects memory
  databases, Python's `autocommit=True` and incompatible journal modes before
  delivery. Use a durable volume with reliable fsync. Assign one exclusive
  publisher per stream, one precreated topic `mog.synthetic.review.v1.<stream>`
  with one partition, and one ordered consumer per independent projection.
  The key is the ASCII stream digest. Use authenticated encrypted connections,
  least-privilege topic and group ACLs, replication, minimum in-sync replicas,
  bounded requests, producer idempotence and `acks=all`. Disable automatic commit
  and automatic offset storage. Start from the confirmed group offset or a
  separately approved rebuild point. Never auto-reset to latest on retention loss.
* The publisher waits up to 15 seconds for its delivery callback while holding
  only the subscriber transaction. The consumer commits locally before synchronously
  committing the next offset. On uncertainty, stop the partition and reopen at
  the last confirmed offset. The same page can arrive twice. No exactly-once
  or cross-partition order guarantee is made. Preserve rejected bytes privately,
  alert and repair from the authoritative feed. A background relay, broker
  installation, group coordination, dead-letter service and broker PKI are outside
  this release. The API has no broker credentials.
* **SQLite or PostgreSQL suffices for current reads.** A Redis-compatible cache
  would add invalidation, memory, failover and stale-authorization risks. No
  cache is deployed. If measurements later justify it, evaluate Valkey for
  immutable public calculation assets keyed by release and content digest.
  Misses must fall through to a checked source. Never cache sessions, grants,
  reviews, withdrawable facts, idempotency, quotas or current authorization.
* **Keep large artifacts independent.** Existing files with independently held
  receipts work offline. If archival scale requires an object store, require
  immutable versions, tenant-local encryption, custody tests and a database-to-file
  reconciliation procedure first. No object store is bundled.

## Trust and remaining work

The assumed trust base includes the host, kernel, time source, administrators,
reviewed code and images, identity and trust bundles, backup custodians, storage,
network isolation and any selected controllers. Bound clients and imported data
can be mistaken or hostile. The service refuses malformed inputs, ignores
forwarded identity, bounds bodies, checks roles and keeps management off the
client network. Trusted migration principals, cluster administrators and a
compromised host can still alter data or policy. Protect audit copies outside
their control. Application audit does not cover every rejected handshake,
administrator action or infrastructure event.

Separate identity enrollment and revocation, migration, service operation,
backup custody and study review. Use dedicated private networks, upstream
connection limits, time monitoring, encrypted disks, independent access logs,
change review and incident response. The Linux process, CSI driver, gateways
and data stores all need separate qualification. Follow the [control
review](lfe-controls.md), including the responsible entity's determination of
applicable standards. No package confers regulatory compliance.

Start with the [operator drills](private-operations.md#acceptance-drills). Require
repeated evidence on the actual site before raising its service tier. A planned
replica count, an offline comparison or a single successful recovery exercise
cannot establish uninterrupted operation.
