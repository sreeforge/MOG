# How we will evaluate MOG

These are proposed acceptance criteria. No production, enterprise or field-readiness claim is made.

## Available now

The one-process simulation covers opt-out, disconnection, modeled energy budgets and synthetic receipt reconciliation. No external infrastructure is required.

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
