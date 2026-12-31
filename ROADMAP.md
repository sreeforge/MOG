# How we will evaluate MOG

These are proposed acceptance criteria. No production, enterprise or field-readiness claim is made.

## Available now

The one-process simulation covers opt-out, disconnection, modeled energy budgets and synthetic receipt reconciliation. No external infrastructure is required.

The [transfer study](docs/transfer.md) adds a standalone CPU calculation, a single-user browser lab, SQLite persistence, an API, offline package checks and suspended workload drafts. The [batch worker](docs/batch.md) remains a separate synthetic exercise.

Linux ARM64 labs verified [two synthetic Power Grid Model cases](docs/electrical.md) and [the PostgreSQL study API](docs/postgres.md) on a single disposable server. The [native exchange checks](docs/native-exchange.md) cover a two-hour Hyphae emulator run, Java APIS inventory collection and cache replay, nine FlexMeasures CSV round trips and two six-hour battery schedules. The [file adapters](docs/exchange.md) remain available without either external runtime. ARM64 process restrictions and a saved runtime evidence checker remain separate from the application tests.

The [LF Energy study path](docs/lfe.md) adds a bounded operation per directory entry, independently pinned Linux images, composable data checks and an offline Kubernetes transfer. The [support matrix](docs/lfe-projects.md) defines the tested unit of work. Multi-node operations, continuous upstream services and site-specific controls need their own qualification.

The [agent study](docs/agents.md) adds synthetic nominations, independent assessment, comparison of deterministic models, manual dispositions and replay. A fixed suite can compare two planners on the same trials and identify shared failures. CLI configuration, SDK interoperability and schema checks leave the full deployment and the performance of any hosted model open.

## Delivery sequence

1. **Reproduce the offline release.** Verify the dependency and base-image inventory, isolated runtime permissions, memory use and failure behavior on each supported architecture. Test offline transfer, restore and rollback before advertising portability.
2. **Qualify electrical data.** Extend FlexMeasures checks to stored schedule revisions, lossy batteries and forecast updates. Extend the two-bus benchmark to larger models with stable asset and terminal identities. Evaluate independently timestamped Hyphae inventories and multiple communities. Withhold incompatible conversions. Add PowSyBl interchange and OpenSTEF forecast evaluation only with suitable models and time series.
3. **Qualify enterprise access and storage.** Test identity provider integration, revocation, tenant isolation, PostgreSQL migration and recovery, audit export and actual policy enforcement in a disposable cluster. Exercise signed rollout, disconnected rollback and recovery without accelerators.
4. **Qualify optional assistance.** Exercise each complete host in a disposable deployment with model and instruction versions pinned. Test revocation during a conversation, operator workload, stale data, model outages and conflicting suggestions on held-back networks. Replay prior results after removing the host. Establish how each participant can challenge the evidence. Keep equipment commands outside the study.

## Future validation

| Goal | Evidence required |
|---|---|
| Easy self-hosting | First-time users can start one offline container, recognize simulation mode, inspect a run and stop it. Publish prerequisites, resource measurements and observed difficulties. |
| Local fidelity | Compare model outputs with consented reference measurements. Document units, freshness, uncertainty, tolerances and behavior when inputs go missing. |
| Household autonomy | Demonstrate useful local work during loss of every peer. Verify explicit opt-in, reserve enforcement and withdrawal. |
| Community studies | Test three independent hosts with late, missing, duplicate and conflicting results. Measure what each participant can learn from a shared job. |
| Accessibility | Validate keyboard-only use, screen readers, zoom and small screens. Test whether users distinguish offline, unknown and simulated states. |
| Reliable operations | Exercise restore, upgrades, rollback and incident handling. Measure load, latency, memory and recovery time under stated conditions. |
| Delivery and security | Verify signed images, a software bill of materials, least privilege, independent security review and a working private reporting process. |
| Optional Kubernetes | Demonstrate a controlled rollout, isolation and recovery using the same image. Verify that household operation has no dependency on a cluster. |

A community of independently operated homes and a replicated server solve different problems. Running more containers alone cannot establish local authority or decentralization.
