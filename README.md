# MOG · Modular Open Grid

**Local control. Voluntary cooperation.** MOG explores how applications could run close to the people and systems they serve, even when a central service is unavailable.

**Offline research prototype** · Python 3.10+ · Standard library · [Apache 2.0](LICENSE)

[Run the experiment](#run-the-experiment) · [How it works](docs/households.md) · [Roadmap](ROADMAP.md) · [Contribute](CONTRIBUTING.md)

## What happens when a neighbor goes offline?

Home A has 12 jobs. B and C have spare capacity. Each home protects its own energy reserve. In the third scenario, B takes three jobs and then disconnects. Can it finish them on its own?

![Simulated results. A alone completes 12 jobs in 12 ticks. Sharing splits work 6, 4 and 2 in 6 ticks. After B disconnects, A completes 9 and B completes 3 in 9 ticks.](docs/experiment.svg)

**B finishes its three accepted jobs locally.** The simulation can see that outcome. In a real network, A would still need confirmation. This gap between execution and evidence is one of the questions MOG explores.

## Run the experiment

From the source directory with Python 3.10 or later, run these commands. On Windows, the Python launcher may be available as `py`.

```sh
python3 mog.py
python3 mog.py --disconnect 0 1 0 --trace
python3 -m unittest discover -s tests -v
```

The first command compares local execution with voluntary sharing. The second disconnects B after one simulated second. Both commands exit after a bounded run. No server, account, package installation or network connection is required.

| Scenario | Jobs completed by A / B / C | Simulated seconds | Modeled energy |
|---|---:|---:|---:|
| Local baseline | 12 / 0 / 0 | 12 | 120 J |
| All share | 6 / 4 / 2 | 6 | 120 J |
| B disconnects after tick 1 | 9 / 3 / 0 | 9 | 120 J |

Each job costs 10 modeled joules. The model omits idle power, communication and coordination costs. These numbers do not measure electricity savings or hardware speed.

### Change the rules at home

```sh
python3 mog.py --modes local shared offline
python3 mog.py --reserve 50 200 50 --json
python3 mog.py --help
```

Values follow A, B, C order. The reserve example leaves B with no spendable energy. Inspect the directed links in the JSON report to see why C gets no jobs. See the [model, limits and portable CLI](docs/households.md) for details.

## What works today

- **Local decisions.** One process simulates three households. Each applies the same scheduling rule using its own budget and its neighbors' state.
- **Visible failure.** Runs show unfinished jobs, exhausted capacity, simulated disconnects and per-home energy accounting.
- **Synthetic recovery.** A separate 1,000-case exercise recomputes missing results, counts duplicates and checks the result against a serial baseline.

There is no live digital twin, device connection, peer network, distributed execution, credential management, mutual TLS or post-quantum transport here. This preview contains no web service or deployable infrastructure.

## Where this could go

The long-term goal is infrastructure for locally controlled applications. A household digital twin could help its owner explore battery use offline. A community could choose to pool approved studies without surrendering authority over individual homes.

Farther out, even a civic service could be an application on that infrastructure. Who may make a public decision, how residents can challenge it and which laws apply are questions for people and institutions. MOG implements no government or governance functions.

**Next steps** · Test a self-hosted cell on modest hardware, validate model accuracy, then demonstrate secure cooperation and withdrawal across independent hosts. These are [validation goals](ROADMAP.md), with no promised release date.

## Get involved

Try a case where work stays queued despite spare capacity elsewhere. Share the command, invented inputs and expected outcome. Read [Contributing](CONTRIBUTING.md), [community conduct](CODE_OF_CONDUCT.md) and [project governance](GOVERNANCE.md). Follow the [security policy](SECURITY.md) for sensitive reports.
