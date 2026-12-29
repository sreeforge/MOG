# MOG · Modular Open Grid

**An open platform for the power grid — from local microgrids to enterprise-scale energy systems.**

Local-first · Self-hosted · Built for cooperation

---

MOG aims to give communities, utilities and power-software teams one open, self-hosted platform for the whole grid. The vision is to bring generation, storage, demand and the networks connecting them into a shared workspace — from local microgrids to enterprise-scale deployments.

**Public status: research preview.** The code includes offline experiments in household scheduling and single-link contingency screening. It is not a deployed microgrid, a production grid controller, or an enterprise-ready platform. The architecture and integrations below describe the direction of the project, not capabilities available in this release.

[The vision](#the-vision) · [Run the preview](#run-the-preview) · [Roadmap](ROADMAP.md) · [Contribute](CONTRIBUTING.md)

## The vision

Energy infrastructure should be understandable, adaptable and locally owned. MOG aims to bring an open platform to communities and utilities without requiring a cloud service to be the center of every decision.

Think of MOG as a game engine for the power grid: one adaptable platform for whole-microgrid workflows, bringing models, open energy tools and a modern interface together. LF Energy projects are part of the intended ecosystem, not a claimed integration in this preview.

MOG's long-term vision looks beyond today's generation mix, including a future where portable nuclear microreactors and fusion are commonplace alongside other resources. This preview does not model, connect to, or control these sources.

**Target architecture** · conceptual, not yet implemented as shown

**Communities and utilities** → **MOG platform** → **Open tools · interface · deployment**

The target is a standalone OCI component for individual studies and Kubernetes for enterprise installations. The [batch preview](docs/batch.md) generates a build recipe and a suspended Kubernetes plan for review. Lightweight open-source tools such as SQLite are candidates to evaluate, not dependencies of this preview.

| Direction | What MOG is working toward |
| --- | --- |
| **Local-first** | Keep communities close to their data, choices and infrastructure. |
| **Self-hosted** | Support a small single-container installation and a larger Kubernetes-native deployment using native objects where appropriate. |
| **Open ecosystem** | Explore interoperability with LF Energy projects and other open energy tools. |
| **Optional assistance** | Explore bounded OpenClaw orchestration as an aid to people, not a substitute for accountable control. |

These are goals. The current public preview does not provide these deployment modes, integrations or live-grid operation.

## What is here today

The preview models three synthetic households with local budgets and a simple scheduling rule. It compares local execution with voluntary sharing, reports unfinished work and energy accounting, and can simulate a disconnect. A separate synthetic recovery exercise checks recomputed results against a serial baseline. The examples are for research and learning, not real-world dispatch.

## Screen a synthetic feeder

Compare an intact network with four independent single-link omissions. The [study guide](docs/batch.md) explains the power balance, audit records and deployment limits. Run this from the repository root using Python 3.10 or later.

```sh
python3 -I -B -S batch/worker.py day
python3 -I -B -S batch/worker.py dusk | python3 -I -B -S batch/worker.py verify dusk
```

The second example replays the reported result locally. A match only confirms consistency with this fixture. No field readings, power flow, agent, server or cluster are involved.

## Run the preview

Use Python 3.10 or later. From the repository directory:

```sh
python3 mog.py
python3 mog.py --disconnect 0 1 0 --trace
python3 -m unittest discover -s tests -v
```

The first command compares local execution with voluntary sharing. The second simulates a disconnect after one simulated second. These are bounded, offline runs; no server, account, package installation or network connection is required.

## Build with us

MOG is an evolving research project. See the [roadmap](ROADMAP.md) for direction, [contributing guide](CONTRIBUTING.md) for participation, and [security policy](SECURITY.md) for reporting concerns.

Licensed under [Apache-2.0](LICENSE).
