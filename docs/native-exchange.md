# Native LF Energy integration checks

The ordinary [file exchange](exchange.md) runs with the standard library. These four opt-in checks run upstream software on synthetic data. All were exercised on Linux ARM64 with CPython 3.12.16. Each uses a separate disposable guest.

| Check | Native component | What must match |
|---|---|---|
| [Hyphae APIS](#hyphae-apis-emulator) | Python emulator core and analyser | Each simulated step, both units and total energy |
| [FlexMeasures](#flexmeasures) | CSV import command, data models and PostgreSQL | Nine sensor readings and reconstructed CSVs after restart |
| [Java APIS](#java-apis-inventory-services) | Main and Web services on a local Vert.x event bus | Membership, cache replay, partial results and recovery |
| [FlexMeasures optimization](#flexmeasures-storage-optimization) | StorageScheduler with HiGHS and PostgreSQL | Power, stored energy and minimum cost at two reserves |

## Prepare the guests

Use a trusted checkout in each guest. Prepare and verify the dependencies before the run. The commands do not download software. Run as a non-root user in a disconnected, single-user container with a read-only root, a private writable `/tmp`, an empty temporary home, no host mounts, no forwarded ports and no credentials. Discard each guest after use. The commands do not verify all of the enclosing runtime controls.

Each command requires explicit arguments. Accept only a complete JSON result with exit 0, `status` equal to `matched` and the corresponding native flag set to true. On a missing prerequisite or failed comparison the command exits 2 and withholds the result. The offline tests check the acceptance criteria independently of these native runs.

## Hyphae APIS emulator

Make the reviewed [apis-emulator source revision](https://github.com/hyphae/apis-emulator/tree/1d1c3991cc9a82eda6b15dd70f2294553ca7b7e0) available at `/opt/hyphae/upstream` inside the guest. Use NumPy 2.4.2 and Requests 2.32.5 with their runtime dependencies. The [check](../exchange/native_hyphae.py) verifies seven source and fixture hashes and stages those files in a temporary directory before importing the emulator.

~~~sh
python3 -B -m exchange.native_hyphae --emulator-dir /opt/hyphae/upstream
~~~

The command reads the upstream six-unit example, then uses the emulator's own input manager to interpolate invented load and solar CSVs. It calls the finite steps of the simulator in sequence, including state, losses, time, relative charge and analysis. MOG reads all eight resulting 15-minute samples. An independent calculation checks each unit's power and charge at each step. The [series reader](exchange.md#emulator-series) must agree with the emulator's accumulated energy.

| Expected for two simulated hours | E001 | E002 | Total |
|---|---:|---:|---:|
| Demand (Wh) | 750 | 650 | 1,400 |
| Solar (Wh) | 1,250 | 1,250 | 2,500 |
| Final relative charge (%) | 51.94 | 54.31 | — |

Require `native_emulator_tested` to be true. The five rejection checks cover a mixed timestamp, conflicting identity, missing charge reading, changed charge and truncated series. Ordinary saved files always leave `native_import_verified` false.

This checks the emulator core with no peer transfers. The [Java services](#java-apis-inventory-services) have their own test below. Neither lab covers negotiation, equipment or field behavior.

## FlexMeasures

Prepare a separate guest with [FlexMeasures 1.2.2](https://pypi.org/project/flexmeasures/1.2.2/) and its [locked dependencies](https://github.com/FlexMeasures/flexmeasures/blob/268d21136829c870c2e8ec84c1f892fe069abdf3/uv.lock), including timely-beliefs 5.0.2 and matching Psycopg and psycopg-binary 3.3.6. Provide PostgreSQL 17.12 tools on the trusted path and leave all `PG*` settings unset. The [study API suite](postgres.md) uses a different driver pin in its own environment.

~~~sh
python3 -B -m exchange.native_flexmeasures --run-disposable-lab
~~~

The [check](../exchange/native_flexmeasures.py) starts a new PostgreSQL cluster in a private temporary directory, with TCP disabled. It creates a separate database, a non-superuser role, three UTC sensors with a one-hour resolution in kW, and one synthetic source per study case. All cases share one event start, so preserving the source is necessary to distinguish alternatives.

| Study source | Demand (kW) | Deliverable upper bound (kW) | Shortfall lower bound (kW) |
|---|---:|---:|---:|
| Constrained | 32,000 | 30,000 | 2,000 |
| Headroom | 32,000 | 32,000 | 0 |
| Low supply | 32,000 | 20,000 | 12,000 |

The lab invokes the native `add beliefs` command through Flask's in-process CLI runner. **Each MOG file contains one row.** The default resampler cannot infer a frequency from it. The first import must fail without writing anything. The lab then uses `--do-not-resample`, `--unit kW`, `--horizon 0` and `--cp 0.5` for each file. The sensor supplies the interval.

After a clean database restart the lab checks all rows and sensor/source pairs with SQL. It also calls `Sensor.search_beliefs`, verifies names, units, time zone, timestamps and resolution, and rebuilds all nine original CSVs byte for byte. Require `native_import_verified`, `csv_roundtrip_after_restart` and `clean_shutdown` to be true.

This exercises a fresh schema and the CSV path. The separate [optimization test](#flexmeasures-storage-optimization) also runs in process. Migrations, the web server, Redis workers, forecasting and operational scheduling remain outside both tests. The temporary server uses local trust within the disposable guest. Never use this lab configuration for hosting.

## Java APIS inventory services

Use a separate guest with only the loopback interface. **APIS Web listens on all guest interfaces.** The [test command](../exchange/native_apis.py) checks for a read-only root and loopback isolation before launching Java. Supply a verified [Temurin 11.0.33.1+1 JDK](https://github.com/adoptium/temurin11-binaries/releases/tag/jdk-11.0.33.1%2B1) at `/opt/jdk`. Use these pinned APIS 3.0.0 source trees with their original `src/main/java` paths.

| Directory | Source | Java files |
|---|---|---:|
| `/opt/apis/apis-common` | [Common](https://github.com/hyphae/apis-common/tree/45ec1aba6c4cfebc6eb4657a6c29bd708067438f) | 24 |
| `/opt/apis/apis-main` | [Main](https://github.com/hyphae/apis-main/tree/2548a05d7558c2439420c9c845ff2e4f4121d9e5) | 116 |
| `/opt/apis/apis-web` | [Web](https://github.com/hyphae/apis-web/tree/467035f081bc223ddd90bda7bf90e9b4bc849b8e) | 8 |

Use the [matching dependency versions](https://github.com/hyphae/apis-bom/blob/d8406865dfdecead796d5a4355249701d8052ed9/pom.xml). Place these 16 original Maven Central JARs under `/opt/apis/lib` with their versioned filenames.

- Vert.x `vertx-core` 3.7.1
- Netty 4.1.34.Final modules `netty-buffer`, `netty-codec`, `netty-codec-dns`, `netty-codec-http`, `netty-codec-http2`, `netty-codec-socks`, `netty-common`, `netty-handler`, `netty-handler-proxy`, `netty-resolver`, `netty-resolver-dns` and `netty-transport`
- Jackson 2.9.8 modules `jackson-annotations`, `jackson-core` and `jackson-databind`

These versions are for isolated compatibility testing only. The command checks the source and JAR digests before compiling into a temporary directory.

~~~sh
python3 -B -S -m exchange.native_apis --run-disposable-lab
~~~

The [Java harness](../exchange/ApisLab.java) deploys three unmodified Vert.x services in one JVM. APIS Main's `DataCollection` polls a synthetic responder for two units. Its `DataResponding` service answers requests for the roster and collected data. APIS Web's `EmulatorEmulator` serves the inventory over loopback HTTP. MOG checks each response against the [expected membership](exchange.md#check-inventory-membership).

| Event | Expected result |
|---|---|
| Empty cache at startup | Reject the empty response |
| Complete collection | Accept A and B totaling 1,125 Wh |
| Collector cache explicitly cleared | Observe the same 1,125 Wh from the Web cache |
| One member silent through the collection timeout | Reject the one-member response |
| Both members present, one energy reading missing | Reject the incomplete reading |
| Both members reporting again | Accept 1,250 Wh |

Require `native_services_tested` to be true. Freshness remains unknown even for a complete roster. The test shuts down Vert.x before reporting success. It does not start clustered discovery, a control loop or a hardware driver.

## FlexMeasures storage optimization

Prepare the [FlexMeasures stack](#flexmeasures) in a new guest, including highspy 1.15.1 and Pyomo 6.8.2. Run the [optimization check](../exchange/native_optimizer.py) separately from the CSV import.

~~~sh
python3 -B -m exchange.native_optimizer --run-disposable-lab
~~~

The lab uses the constrained study's 16 MWh battery with an 8 MW power limit and 6 MWh opening and closing energy. It models six one-hour intervals from 17:00 UTC on 15 January 2030. Invented purchase and sale prices are 100, 10, 20, 120, 90 and 40 EUR/MWh. Storage is lossless. Positive power charges the battery.

| Reserve | Hourly power (MW) | Energy at the seven boundaries (MWh) | Net cost |
|---|---|---|---:|
| 4 MWh | −2, 8, 4, −8, −4, 2 | 6, 4, 12, 16, 8, 4, 6 | −€1,280 |
| 6 MWh | 0, 8, 2, −8, −2, 0 | 6, 6, 14, 16, 8, 6, 6 | −€1,020 |

FlexMeasures runs its storage scheduler directly through highspy and again through Pyomo after PostgreSQL restarts. Both interfaces use HiGHS. MOG verifies every timestamp, unit, power and energy balance and independently computes a cost lower bound from the reserve, power and capacity constraints. Each result must attain that bound. The negative costs reflect the synthetic price spread.

The lab also requests 16 MWh after the first hour, when at most 14 MWh is reachable. The strict solve must reject the target. With relaxation enabled, the scheduler must report a 2,000 kWh shortfall and MOG must withhold that result. Require `native_optimization_verified`, `matched_after_restart` and `clean_shutdown` to be true. The lab saves no scheduled beliefs and sends no commands to equipment.
