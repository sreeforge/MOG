# Control review for the synthetic study lab

MOG has no NERC CIP certification or field authorization. A software package cannot determine the responsible entity, applicable jurisdiction, BES Cyber System impact, operator practices or effective controls. Keep this lab isolated from operational networks and data. Use the requirements and implementation dates applicable to the entity when assessing any proposed use.

## Trust decisions

[NIST SP 800-207](https://csrc.nist.gov/pubs/sp/800/207/final) describes a zero trust architecture. In this lab, every transition has an explicit check. Administrative access to a host, runtime, source tree, trust policy or Kubernetes control plane can subvert those checks. Assess those systems separately.

| Transition | What MOG checks | Evidence to obtain independently |
| --- | --- | --- |
| Source to build | Allowlisted public origins, source locks, input lengths and digests, per-architecture recipe and image bytes | Source provenance, release authority, upstream integrity, license obligations and reproducible build environment |
| Build to transfer | [CycloneDX](https://cyclonedx.org/specification/overview/) input inventory, manifest and layer hashes, file set and canonical study | Independently protected pins, trusted tools and storage, approved media, transport custody and revocation |
| Transfer to release | Two different OpenSSH public keys, role-specific signing namespaces, target, generation and bounded time window | Identity proofing, separate key custody, trusted time, approved current generation and actual target identity |
| Release to Job | Suspended singleton Jobs, installed guard inventory, exact immutable ConfigMap inputs, expected selection and prior receipts, conditional JSON Patch | Effective authorization, live admission, protected release path, snapshot freshness and audit collection |
| Job to process | Digest-pinned image, numeric non-root identity, read-only root, dropped capabilities, no privilege escalation, no service token, runtime-default seccomp on Kubernetes | Node and runtime trust, kernel updates, quotas and isolation, CNI enforcement in both directions, host networking and DNS |
| Process to result | Only projected numeric fields, bounded output, required receipts and independent reference checks at declared precision | Measured execution provenance, validated physical models, data quality, authentic timing and authorized interpretation |
| Result to storage | Verified canonical envelope, atomic SQL outbox, checked acknowledgements and idempotent inbox | Database identity, availability, authorization, encryption, backup, retention and audit of any persistent deployment |

A reviewer can [rotate or withdraw a policy locally](lfe-kubernetes.md#rotate-or-withdraw-a-policy-locally). Protect the local store, keep a separate record of its latest digest and verify revocations independently on each disconnected system.

For independent collection, provision the three-role policy before approving a transfer. The collector signs the final statement separately from the builder and reviewer. The statement binds the verified results to the approved release without copying raw object metadata. Protect the source, signing path and record of who controlled each key.

When raw cluster metadata must remain private, use the [signed export check](lfe-kubernetes.md#verify-a-result-without-transferring-raw-cluster-metadata). A recipient can check all signatures, bundle bytes and study results. Only the source can check those statements against the retained snapshots. Retain the applicable trust policy and audit history independently.

With trust v3 the platform owner pins the approved node membership. The checker revalidates the eligible node list and completed Pod assignments at release and collection. An approved name and UID do not establish machine integrity or guarantee the scheduler's next choice.

The [Kubernetes workflow](lfe-kubernetes.md) verifies a saved state. Collection is separate from enforcement. Multiple API reads are not an atomic snapshot. A change between collection and release can invalidate the decision. Restrict changes throughout the review, monitor the actual state and stop on divergence. An admission policy does not check detached signatures. Give direct Job update rights only to the independently controlled release path. Namespace access checks deliberately reject additional namespace RoleBindings. Separately assess any cluster-wide permissions.

## Questions for the responsible entity

These published standards illustrate review topics. They are a partial reading list and carry no determination about the versions, exceptions, evidence periods or legal obligations that apply to a particular system.

| Reference | Useful lab artifact | Work the entity still owns |
| --- | --- | --- |
| [CIP-002-5.1a](https://www.nerc.com/globalassets/standards/reliability-standards/cip/cip-002-5.1a.pdf) | Selection and dependency inventory | Determine applicability, identify covered systems and perform categorization. |
| [CIP-005-7](https://www.nerc.com/globalassets/standards/reliability-standards/cip/cip-005-7.pdf) | Deny-all namespace policy and recorded isolation checks | Establish actual perimeters and access points, justify paths and manage remote access. |
| [CIP-007-6](https://www.nerc.com/globalassets/standards/reliability-standards/cip/cip-007-6.pdf) | Workload restrictions, finite lifetime and no exposed application service | Manage system access, ports, patch evaluation, malicious code controls and event monitoring. |
| [CIP-010-4](https://www.nerc.com/globalassets/standards/reliability-standards/cip/cip-010-4.pdf) | Versioned recipes, bundle digests, change approvals and observed-state comparison | Maintain authorized baselines, change records, assessment plans and corrective actions. |
| [CIP-011-3](https://www.nerc.com/globalassets/standards/reliability-standards/cip/cip-011-3.pdf) | Synthetic inputs and local, owner-only journal | Identify and protect sensitive information throughout use, transfer, retention and disposal. |
| [CIP-013-2](https://www.nerc.com/globalassets/standards/reliability-standards/cip/cip-013-2.pdf) | Pinned upstream files, inventories and independently reviewed handoff | Maintain procurement and vendor risk processes, incident coordination and update validation. |

A full program must also address applicable personnel, physical, incident response, recovery, governance and other obligations. Keep raw snapshots, operational details, approvals, infrastructure identifiers and research in the operator's protected evidence store. Publish only reviewed source and synthetic examples. Use [private reporting](../SECURITY.md) for suspected vulnerabilities.

## Conditions that stop this workflow

Stop on an unknown input, changed artifact, expired approval, unexpected subject, unverified CNI, policy drift, stale resource version, duplicate or missing result, solver disagreement or failed cleanup. Retain the failed run and its original inputs privately. Diagnose in a new disposable environment. Rebuild and review a changed release before another run. Do not weaken an expected result or bypass a guard to keep a study moving.
