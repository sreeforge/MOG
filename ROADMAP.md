# How we will evaluate MOG

These are proposed acceptance criteria. No production, enterprise or field-readiness claim is made.

## Available now

The one-process simulation covers opt-out, disconnection, modeled energy budgets and synthetic receipt reconciliation. No external infrastructure is required.

The [transfer study](docs/transfer.md) adds a standalone CPU calculation, a single-user browser lab, SQLite persistence, an API, offline package checks and suspended workload drafts. The [batch worker](docs/batch.md) remains a separate synthetic exercise.

An independent AC reference, optional Power Grid Model adapter, PostgreSQL backend, ARM64 process restrictions and a saved runtime evidence checker are available for qualification. Require actual native results before marking either integration verified.

## Delivery sequence

1. **Reproduce the offline release.** Verify the dependency and base-image inventory, isolated runtime permissions, memory use and failure behavior on each supported architecture. Test offline transfer, restore and rollback before advertising portability.
2. **Qualify electrical data.** Verify per-sensor CSV round trips in FlexMeasures. Establish a separate, electrically complete fixture for Power Grid Model with stable asset and terminal identities. Withhold incompatible conversions. Add PowSyBl interchange and OpenSTEF forecast evaluation only with suitable models and time series.
3. **Qualify enterprise access and storage.** Test identity provider integration, revocation, tenant isolation, PostgreSQL migration and recovery, audit export and actual policy enforcement in a disposable cluster. Exercise signed rollout, disconnected rollback and recovery without accelerators.
4. **Assess optional assistance.** Compare bounded proposals against manual studies. Exercise bad suggestions, stale context, permission changes, inference failures, responsible review and loss of GPU capacity. No equipment commands.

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
