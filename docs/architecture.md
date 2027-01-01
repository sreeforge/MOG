# Architecture and decision boundaries

![Local browser and disconnected paths with proposed enterprise additions](architecture.svg)

The figure describes the original local and disconnected paths. See the
[private service diagram](private-cloud.md#request-and-evidence-paths) for the
optional listener, stores, recovery boundaries and Kubernetes modules.

## Follow a transfer request

1. **Interface.** The browser starts a same-origin session. The local lab assigns one demo identity to every caller. The private service requires an approved TLS client certificate for each subject. Device posture and interactive user verification remain site responsibilities. Another client such as voice could propose the same typed input after confirming units and scope.
2. **Access.** The local browser calls the Python application directly. The private listener derives identity at the TLS endpoint. It accepts human clients only. Delegation needs a separately trusted host. The application always checks the acting identity, initiator, tenant, role, session, request budget and write requirements. The server supplies the model and limits which assumptions can change.
3. **Study.** The application validates the versioned template, resolves synthetic inputs, and computes a transfer bound on CPU. No agent, accelerator or message bus participates. The [standalone command](transfer.md) runs this pure computation without the web persistence layer.
4. **Evidence.** The web path writes one study, audit event and outbox entry in a single SQLite or PostgreSQL transaction. A storage failure withholds the result. The API recomputes a saved result before returning the report or a CSV series. The browser shows the input snapshot, assumptions and calculation limits.
5. **Review.** A report is a planning artifact. No API endpoint authorizes field action. A human can run a fresh study independently of any proposed result. The browser study has no electronic approval workflow. The separate Kubernetes handoff uses detached release approvals.

The [OpenAPI document](openapi.json) covers the transfer interface. Keep the calculation independent of the browser, the gateway and the deployment substrate. Start with one versioned application whose modules have explicit contracts. Split off computation when runtime isolation, a native dependency or load justifies another service. A distributed transaction across small services would currently add failure modes without improving this study.

## Combine energy planning and evidence

The opt-in [planner](energy.md) adds a second workflow to the same web application. A scenario describes loads, dependent cooling, generators, storage and candidate sites. One explicit meter connects a bus to a site. A frozen market calendar aligns interval starts. An optional feeder maps signed meter exchange and separately declared reactive demand to an invented network. Existing transfer studies keep their own assumptions and units.

* The CLI and the application call [the same planner](../energy/study.py). It enumerates dispatch policies and reports unmet constraints. The loss screen, feeder calculations, forecasts and alternative-site runs answer separate questions. They never feed commands to equipment.
* A numerical worker takes a frozen input and exits. One engine checks a feeder. Another optimizes storage for fixed service and generation. The [workspace](energy-operations.md) verifies a returned file against an exact saved result without loading numerical packages or launching a job. Only the operator can transfer files.
* [Evidence](review.md) connects the scenario, calculation, source declarations and cited quantities. Annotations form a separate history. Comparisons recheck both saved heads. Reader access to the planning API is limited to the local tenant's history index and checked brief. Delegated advisors cannot use the planning routes.
* Keep the offline container and suspended Job finite. The separate [private service](private-cloud.md) hosts the web application. Its [operator guide](private-operations.md) covers private volumes, additive PostgreSQL migration, certificate provisioning and restore drills.

## Additional qualification paths

The [hosted PostgreSQL adapter](postgres.md) places membership, sessions, quotas and study receipts in a dedicated database. The HTTP routes and calculation stay unchanged. SQLite remains the working default. A disposable PostgreSQL server passed the synthetic API suite on Linux ARM64.

A [separate electrical worker](electrical.md) checks a fully specified two-bus case. No topology or impedance is inferred from the transport example. The [runtime evidence checker](runtime-check.md) tracks functional correspondence and the separate launcher controls. The restricted worker can enforce a filter after startup without changing how the host starts other processes.

The [file exchange](exchange.md) reads Hyphae APIS snapshots and complete simulator runs. It also exports electrical inputs and study CSVs. Separate [native checks](native-exchange.md) compare simulator output, exercise the Java APIS inventory path, import CSVs through FlexMeasures and verify synthetic battery schedules. Each runs in its own disposable guest. The inventory check compares the response with a separately supplied roster. The scheduling check uses the built-in battery and invented prices. Neither path changes a study template or grants permission to share power.

## Local contingency studies

The [four-bus example](continuity.md) checks loss of connectivity, signed flows, phasor closure and source balance on a loop with a spur. The [single-outage command](contingency.md) expands a versioned, invented site into bounded cases. The kW screen and AC calculation share one set of equipment IDs and active demands. Only the screen uses the separate assumed kW caps. The electrical reference reduces parallel series impedances. It never assigns impedances to the Harbor model. The isolated solver image can cross-check the original parallel network with Power Grid Model.

The command writes only to its output streams. A caller can retain a transcript and replay it without the numerical libraries. A separate local response refers to both the record and the calculated result. Sequence numbers and checksums provide comparison points. An independent system would have to protect records and establish the reviewer, execution environment and time. The optional Job generator requires separate approval, isolation checks and evidence collection by the operator. There is no connection from the agent tools, local browser, or Job output to equipment.

## Deterministic project studies

The [LF Energy coordinator](lfe.md) compiles a selection into a sorted study, a dependency order and a minimal request for each worker. Individual upstream dependencies never enter the coordinator's Python process. Verified producers can supply downstream fields in explicit units. Workers without a selected producer use the same independent projection from the study. The verifier checks all supplied results and rejects inconsistent shared fields before reporting or storage.

A [Kubernetes transfer](lfe-kubernetes.md) includes the frozen requests, suspended Jobs, admission and namespace rules, content-addressed OCI images and input inventory. The CLI can propose a conditional patch using detached approvals and saved state. There is no in-cluster MOG controller or service credential. Keep raw results and execution provenance separate.

After verification, an optional SQLite journal stores a comparison and its outbox entry together. An isolated replay can check the same event against PostgreSQL and Kafka. The temporary broker has no external listener. See the [control review](lfe-controls.md) for trust boundaries and unresolved deployment responsibilities.

## Enterprise target

The service and deployment generators implement part of this design. The final column describes work for each site. No production installation is included.

| Boundary | Initial choice and reason | Required evidence |
|---|---|---|
| Client and edge | One HTTPS origin, local client certificate verification and server-side sessions. The optional gateway forwards opaque TLS. | Device and human identity, revocation latency, trust rotation, connection limits and off-path denial |
| Application | SQLite has one owner. PostgreSQL shares sessions, budget, evidence and retry decisions across stateless serving processes. | Live rollout, node loss, cross-host retry, queue latency and graceful drain under load |
| Study compute | Bounded Jobs, digest-pinned images, dedicated identities and restricted pods. Keep a CPU path available. | Admission, image resolution, effective isolation, time and memory bounds, duplicate execution and recovery |
| Persistent data | PostgreSQL transactions serialize per tenant. SQLite uses a private local volume. Both have offline recovery checks. | Fencing, recovery time, independent archives, immutable audit, loss tests and retention |
| Messaging | Committed review rows support authenticated pull. An optional Kafka adapter can replay the same pages. | Broker authentication, multiple failures, ordering, retry bounds, retention, lag alarms and replay drills |
| Service identity | Optional Istio gateway and strict workload mTLS. The application separately authenticates the client. | Injection, network enforcement, key rotation, direct-path denial, failure isolation and overhead |
| Energy interfaces | Use explicit formats for Hyphae snapshots, Power Grid Model cases and CSVs for matching FlexMeasures sensors. Keep native checks project-specific. | Native imports, replay against known references, matching dimensions and timestamps, unsupported-state rejection |

### Delegated decisions

The separate [agent study](agents.md) projects a fixed, synthetic LF Energy comparison into typed inputs. Two local classifiers can nominate quarter-hour slots. Optional OpenClaw or Hermes clients can instead use bounded stdio tools, including from a NemoClaw v1 sandbox. A nomination is untrusted input. A second process reconstructs the scenario, applies participant restrictions, enumerates joint choices and reports margins. An operator can record a synthetic response. The browser study and its identity checks remain independent of this experiment.

Keep the host outside the reviewer, database and cluster trust boundaries. Context, model inventory and review digests support comparison. They cannot identify a principal, establish consent or prove a measurement. A deployment needs independently verified delegation with expiry, revocation and a restricted audience. No tool can change its own permissions or communicate with equipment. Preserve a manual path and test recovery without inference before considering a wider scope.

### Kubernetes API and lifecycle

The offline packer emits a draft namespaced TransferProfile definition, one profile per reviewed scenario and separate suspended Job plans. This is small, infrequently changed configuration. The draft uses a reserved example group. No controller watches the objects. The compiler checks the entire local draft, binds the selected template and injects the verified platform digest. A profile cannot choose an image, shell command, credentials or volumes.

Keep physical assets, terminal connectivity, high-rate observations and transactional decisions in domain storage. A future controller could reconcile profile readiness and report observed generation and conditions. A controller must never translate a profile update into equipment operation. Keep physical server identity and accelerator scheduling separate from electrical topology.

Build once per reviewed platform. Record the source revision, base digest, licenses, dependency inventory and artifact hashes before signing in a separate release process. Transfer the verified bundle through an approved offline channel. For a cluster, preload and verify the exact image, validate admission and policy, then test in an isolated namespace. Hold the last compatible image and tested data restore. Shift traffic only after smoke tests and rollback rehearsal. A route change cannot revert a destructive data migration. No signing, delivery automation or cluster changes occur here.
