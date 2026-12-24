# MOG · Modular Open Grid

**Local-first, cooperative infrastructure for energy communities.**

MOG is an open-source research project exploring how communities can understand and coordinate resources locally, while cooperating on their own terms. The long-term aim is a self-hosted microgrid platform: small enough to run as a single container, with a path toward Kubernetes for larger installations.

> **Current public status: offline research preview.** This repository currently contains a synthetic household-scheduling experiment, not a deployed microgrid or a production grid controller. The direction below is an aspiration, not a claim that these integrations or deployment modes are available in this public release.

[Quickstart](#quickstart) · [What works today](#what-works-today) · [Direction](#direction) · [Contributing](CONTRIBUTING.md)

## Quickstart

Use Python 3.10 or later. From the repository directory:

```sh
python3 mog.py
python3 mog.py --disconnect 0 1 0 --trace
python3 -m unittest discover -s tests -v
```

The first run compares local execution with voluntary sharing. The second simulates a disconnect after one simulated second. Both are bounded, offline runs; no server, account, package installation or network connection is required.

## What works today

The preview models three households with local budgets and a simple scheduling rule. It shows unfinished jobs, exhausted capacity, simulated disconnects and per-home energy accounting. A separate 1,000-case synthetic recovery exercise recomputes missing results, counts duplicates and checks against a serial baseline.

In the example, A has 12 jobs and B and C have spare capacity. Each home protects its own reserve. If B disconnects after accepting three jobs, it finishes those jobs locally; the simulation can see this outcome, but a real network would still need confirmation.

![Simulated results: A alone completes 12 jobs in 12 ticks. Sharing splits work 6, 4 and 2 in 6 ticks. After B disconnects, A completes 9 and B completes 3 in 9 ticks.](docs/experiment.svg)

| Scenario | Jobs completed by A / B / C | Simulated seconds | Modeled energy |
| --- | --- | ---: | ---: |
| Local baseline | 12 / 0 / 0 | 12 | 120 J |
| All share | 6 / 4 / 2 | 6 | 120 J |
| B disconnects after tick 1 | 9 / 3 / 0 | 9 | 120 J |

Each job costs 10 modeled joules. The model omits idle power, communication and coordination costs; these numbers are not measured electricity savings or hardware speed.

Change the scenario with `python3 mog.py --modes local shared offline`, `python3 mog.py --reserve 50 200 50 --json`, or `python3 mog.py --help`. See [the model and CLI](docs/households.md) for assumptions and limits.

## Direction

MOG's intended direction is a locally controlled platform for studying microgrids, with transparent evidence and voluntary cooperation rather than a dependency on a central service.

| Area | Intended direction |
| --- | --- |
| Deployment | Self-hosted operation, from a single container to a more complex Kubernetes platform. |
| Energy interoperability | Explore integration with LF Energy projects and open energy models. |
| Orchestration | Explore optional OpenClaw-assisted coordination with clear boundaries and human oversight. |
| Trust | Make assumptions, results and limits visible; keep local control and consent central. |

These are goals for ongoing work. This preview has no live device connection, peer network, distributed execution, credential management or deployable infrastructure. It does not control equipment, validate physical-grid behavior or provide production readiness.

## Explore and contribute

Read the [roadmap](ROADMAP.md), [model documentation](docs/households.md), [contribution guide](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md) and [governance](GOVERNANCE.md). For sensitive reports, follow the [security policy](SECURITY.md). MOG is licensed under [Apache 2.0](LICENSE).
