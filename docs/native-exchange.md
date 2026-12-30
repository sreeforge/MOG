# Native LF Energy integration checks

The ordinary [file exchange](exchange.md) runs with the standard library. The two opt-in checks here run the upstream software on synthetic data. Both were exercised on Linux ARM64 with CPython 3.12.16. Each uses a separate disposable guest.

| Check | Native component | What must match |
|---|---|---|
| [Hyphae APIS](#hyphae-apis-emulator) | Python emulator core and analyser | Each simulated step, both units and total energy |
| [FlexMeasures](#flexmeasures) | CSV import command, data models and PostgreSQL | Nine sensor readings and reconstructed CSVs after restart |

## Prepare the guests

Use a trusted checkout in each guest. Prepare and verify the dependencies before the run. Neither command downloads software. Run as a non-root user in a disconnected, single-user container with a read-only root, a private writable `/tmp`, an empty temporary home, no host mounts, no forwarded ports and no credentials. Discard each guest after use. The commands do not verify all of the enclosing runtime controls.

Both commands require explicit arguments. Accept only a complete JSON result with exit 0, `status` equal to `matched` and the corresponding native flag set to true. On a missing prerequisite or failed comparison the command exits 2 and withholds the result. A successful offline unit test alone cannot qualify either component.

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

This checks the emulator core with no peer transfers. The Java APIS services, live web endpoint, negotiation, equipment and field behavior are outside the test. The separate web inventory reader remains a file adapter.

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

This exercises a fresh schema and the CSV path. It does not qualify migrations, the web server, Redis workers, forecasting, optimization or operational scheduling. The temporary server uses local trust within the disposable guest. Never use this lab configuration for hosting.
