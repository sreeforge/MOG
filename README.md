# MOG · Modular Open Grid

**An open platform for the power grid — from local microgrids to enterprise-scale energy systems.**

Local-first · Self-hosted · Built for cooperation

---

MOG aims to give communities, utilities and power-software teams one open, self-hosted platform for the whole grid. The vision is to bring generation, storage, demand and the networks connecting them into a shared workspace — from local microgrids to enterprise-scale deployments.

**Synthetic planning preview.** Run energy and network studies on a local CPU. Hardware studies use files and simulation. MOG has no live equipment connection, operational authority or field validation.

[Digital twin](docs/twin.md) · [Hardware twins](docs/hardware.md) · [Private cloud](docs/private-cloud.md) · [Operator guide](docs/private-operations.md) · [Transfer guide](docs/transfer.md) · [Architecture](docs/architecture.md) · [Transfer API](docs/openapi.json) · [Planning API](docs/energy-operations.md#planning-api) · [Roadmap](ROADMAP.md)

## Plan supply, storage and demand

With Python 3.10+ in a trusted checkout, start with a solar home, a shared fleet or a compute facility that can lose grid supply. Each command prints an interval table and exits.

~~~sh
python3 -B -S -m energy
python3 -B -S -m energy run --example fleet
python3 -B -S -m energy run --example compute
~~~

Use the [planning workspace](docs/energy.md) to edit a site, inspect the power balance, compare saved alternatives and carry the evidence to a second reviewer. A separate [offline worker](docs/energy-operations.md#one-offline-worker) can solve a bounded economic schedule with HiGHS or check an illustrative AC network with Power Grid Model. The standard planner and replay use only the Python standard library.

## Trace a signal to its equipment

Open **Digital twin** in the planning workspace to [walk through a facility](docs/twin.md). Trace a transformer alarm in 3D or Plan, inspect a simulated photograph, review a truck service visit and save the record. Compare standby power failures at a data center or a flight facility. In Settings, [browse companies and products](docs/twin.md#bring-an-asset-or-evidence), filter by equipment category or site inventory, map a local file or index an inspection photo. [Check the running application](docs/twin-operations.md#check-the-platform-itself) in Platform. All five sites are synthetic.

Open **Hardware** from the planning workspace or run an [offline inspection exercise](docs/hardware.md). Follow an oil temperature alarm through the instrument, transformer and shared inspection dock. Compare a drone with a quadruped, inspect a synthetic frame and review a cooling scenario. A dropped link holds the run for a person.

~~~sh
python3 -B -S -m hardware demo --robot DR-07 --confirm | python3 -B -S -m hardware verify
~~~

From **Import site**, try the control center example or [replay a disturbance](docs/hardware.md#replay-a-disturbance). The [file imports](docs/hardware.md#bring-an-inventory-or-study) cover selected equipment, component, historian and model fields. Protocol names describe specific file fragments. The workspace sends no device commands.

## Compare single outages

Run a [two-circuit contingency study](docs/contingency.md) on a CPU with Python 3.10 or newer. Compare three compute loads, their cooling demand and three auxiliary-demand samples. The default example shows a case where a lossless screen reports zero gap and AC current exceeds a line rating.

~~~sh
python3 -B -S -m contingency
~~~

The same study fits in [one offline Linux container](docs/contingency.md#one-container). Choose a closed-form reference or add a pinned Power Grid Model check. Inspect every input, replay the result, save a human response or prepare a suspended Kubernetes Job. These are invented planning cases with no equipment access.

Follow the [four-bus loop](docs/continuity.md) to distinguish a disconnected load from a branch overload. [Open an evidence case](docs/review.md) to trace a finding to its inputs and record a challenge without changing the result.

## Combine LF Energy projects

Pick one operation from the [42-project catalog](docs/lfe-projects.md), combine several, or select all. For example, reconcile meter intervals, run four AC solvers on the same feeder, or compare two storage optimizers and check the schedule against [AC feeders](docs/lfe.md#check-a-storage-schedule-on-ac-feeders) or Harbor. Each project has its own pinned Linux OCI recipe. The catalog distinguishes native solvers, simulations, validators and specification readers.

Use Python 3.10 or newer with SQLite for the coordinator. The examples assume `python3` selects that interpreter. Use CPython 3.12 to rebuild the pinned images.

~~~sh
python3 -B -S -m lfe list
python3 -B -S -m lfe template flexmeasures rtc-tools citylearn
python3 -B -S -m lfe connections cds-customer-data rtdip sogno power-grid-model
~~~

The [study guide](docs/lfe.md) shows how to [check what an hourly mean misses](docs/lfe.md#check-what-the-hourly-mean-misses), [resume a partial run](docs/lfe.md#split-a-study-and-resume) and [combine separate studies](docs/lfe.md#combine-studies-that-already-ran). See [what changes when you swap a meter and a solver](docs/lfe.md#swap-a-meter-and-a-solver). The guide also covers a local HTML project picker, [portable ARM64 and AMD64 archives](docs/lfe.md#carry-both-linux-platforms-on-one-medium), [rootless Podman on Linux](docs/lfe.md#run-locally-on-linux), result comparison and a disposable SQLite, PostgreSQL and Kafka replay. For an isolated cluster, use the [Kubernetes handoff](docs/lfe-kubernetes.md) and [control review](docs/lfe-controls.md). Jobs start suspended and can [run in independent groups](docs/lfe-kubernetes.md#release-independent-jobs-together). Every operation is limited to its documented synthetic case.

## Compare agent proposals

Try a [synthetic feeder study](docs/agents.md) with two sites and four possible time slots. See why two individually feasible proposals conflict, try two deterministic classifiers, check the results independently and replay the decision without an agent. Use verified LF Energy results or the built-in examples.

~~~sh
python3 -B -S -m agents run --advisor coincident --table
python3 -B -S -m agents evaluate
~~~

The optional [stdio tools](docs/agents.md#connect-a-host) have configuration generators for OpenClaw, Hermes and both harnesses under NemoClaw v1. The reviewer runs offline, including in a [Linux image or suspended Kubernetes Job](docs/agents.md#package-the-reviewer). No tool can operate equipment or authorize a change.

## Review a service update

[Compare a candidate API image](docs/service-review.md) with a baseline on the same synthetic workload. Check a resource budget, see why a slowdown matters even when all requests succeed, and replay the result as JSON, text or a printable local page. Optional read-only tools can explain a frozen comparison. Changes require an independent operator.

~~~sh
python3 -B -S -m gridcore.advisor example |
  python3 -B -S -m gridcore.advisor review --text
~~~

## Reconcile market intervals

Use an existing CDS Customer Data or RTDIP study to [check one synthetic hour](docs/markets.md). Compare scheduled and metered energy on a local or fixed clock, including short and long trading days. Recompute the account from verified receipts or a private SQLite event. All amounts are illustrative.

~~~sh
python3 -B -S -m markets calendar --example great-britain --day 2026-10-25
python3 -B -S -m markets review --area IN
~~~

## LF Energy file exchange

Read a saved [Hyphae APIS](docs/exchange.md) battery inventory, one emulator sample or a complete sequence of timed samples. Use an independent unit list to check a web inventory for missing or unexpected members. MOG also checks that each unit is present at each simulator step before calculating energy. Try the examples offline with the Python standard library.

~~~sh
python3 -B -S -m exchange hyphae-web < examples/hyphae-web.json
python3 -B -S -m exchange hyphae-inventory < examples/hyphae-inventory.json
python3 -B -S -m exchange hyphae-emulator < examples/hyphae-emulator.json
python3 -B -S -m exchange hyphae-series < examples/hyphae-series.json
python3 -B -S -m exchange list
~~~

The [native Linux ARM64 checks](docs/native-exchange.md) cover the Hyphae Python emulator, [Java APIS inventory services](docs/native-exchange.md#java-apis-inventory-services), FlexMeasures CSV imports and [battery optimization](docs/native-exchange.md#flexmeasures-storage-optimization). The Java check shows how a complete response can contain cached readings. The optimizer checks six hourly intervals at two reserve levels against independently calculated minimum costs.

## Electrical analysis and runtime checks

- **AC benchmark.** Run a [balanced two-bus reference](docs/electrical.md) independently of the transfer model. Power Grid Model matched both synthetic cases in a Linux ARM64 lab. Missing dependencies withhold the native result.
- **OCI qualification.** Build a [restricted finite worker](docs/runtime-check.md#optional-finite-worker) and compare saved execution records. A successful calculation does not qualify the launcher or the host.
- **Private hosting.** Run the [same transfer and planning workspace](docs/private-cloud.md) with client certificates on a physical server. Choose one SQLite writer or a shared PostgreSQL database. [Prepare an image and recovery drill](docs/private-operations.md), render a local Compose file or combine a Kubernetes Deployment with persistent storage and optional Istio. All cluster handoffs require operator review and qualification.

~~~sh
python3 -B -S -m electrical reference
python3 -B -S -m unittest discover -s tests -v
~~~

## Can the network carry the available power?

The Harbor example has 46,000 kW available and 32,000 kW of demand. Under its assumed transfer limits, at most 30,000 kW can reach the loads. The study separates the minimum gap due to insufficient supply from the additional gap due to transfer constraints.

From a trusted checkout with Python 3.10 or newer, run a study with no server or installed packages.

~~~sh
python3 -B -S -m capacity study constrained
python3 -B -S -m capacity study low-supply --reserve-kwh 6000
~~~

For a single-user browser lab on a trusted machine with SQLite support, choose a new database in an owner-only local folder outside the checkout.

~~~sh
mkdir -m 700 "$HOME/mog-transfer-lab"
python3 -B -S -m capacity web --database "$HOME/mog-transfer-lab/lab.sqlite3"
~~~

Open http://127.0.0.1:8741/ on the same machine. Reuse the database path to reopen saved studies. End the session in the browser and press Ctrl+C in the terminal to stop the lab. Any local process can act as the demo user. Never expose or forward this development listener. The [guide](docs/transfer.md) explains the limitations.

## The vision

Generation, storage, transmission, distribution and demand belong in one study workspace. Today the transfer model represents nuclear and gas generation only as assumed net availability. It knows no equipment dynamics. The API and offline command share one calculation. The browser adds session handling, a local ledger and downloadable results.

![Request flow with local and proposed paths](docs/architecture.svg)

For enterprise use the target is a Kubernetes installation with authenticated access and independent OCI workloads. Optional agent proposals must pass through the same policy checks as manual studies. Native compatibility is checked separately for each LF Energy project. The [architecture guide](docs/architecture.md) distinguishes the implemented paths from these goals.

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

The first command compares local execution with voluntary sharing. The second simulates a disconnect after one simulated second. These bounded household runs require no server, account, package installation or network connection.

## Build with us

MOG is an evolving research project. See the [roadmap](ROADMAP.md) for direction, [contributing guide](CONTRIBUTING.md) for participation, and [security policy](SECURITY.md) for reporting concerns.

Licensed under [Apache-2.0](LICENSE).
