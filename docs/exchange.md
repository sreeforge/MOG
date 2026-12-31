# LF Energy file exchange

Use the [adapter catalog](../exchange/__init__.py) to choose a format explicitly. Each command reads at most one synthetic JSON document from standard input or uses a named built-in case. It writes a complete result to standard output. Invalid input exits 2 and writes a short reason to standard error. No command starts a service, opens a network connection or sends a control request.

~~~sh
python3 -B -S -m exchange list
python3 -B -S -m exchange hyphae-web < examples/hyphae-web.json
python3 -B -S -m exchange hyphae-inventory < examples/hyphae-inventory.json
python3 -B -S -m exchange hyphae-emulator < examples/hyphae-emulator.json
python3 -B -S -m exchange hyphae-series < examples/hyphae-series.json
~~~

## Hyphae APIS

Use invented identifiers and simulated readings only. The two snapshot readers cover distinct formats from [Hyphae](https://github.com/hyphae). Each expects a JSON object keyed by unit ID, with the same ID inside `oesunit.id`. Each returns a `mog.storage-snapshot/v1` report with rows sorted by ID, unit count and minimum and maximum relative state of charge. The series reader combines timed emulator snapshots into a separate energy report. The snapshot fingerprint covers the normalized snapshot. It cannot establish when, where or by whom the input was produced.

### Web battery inventory

The [web example](../examples/hyphae-web.json) follows the saved [apis-web /get/log format, section 6.1](https://github.com/hyphae/apis-web/blob/467035f081bc223ddd90bda7bf90e9b4bc849b8e/doc/en/apis-web_specification_en.md). Its two units report 750 Wh and 375 Wh, for a total of **1,125 Wh**. The importer requires the same `oesunit.communityId` and `oesunit.clusterId` on all units.

| Input | Snapshot | Meaning |
|---|---|---|
| `battery.rsoc` | `rsoc_percent` | Relative charge, 0 through 100 |
| `apis.remaining_capacity_wh` | `remaining_wh` | Reported whole Wh per unit and sum across records |

APIS may omit the energy value or return cached information. The web reader rejects malformed rows and marks freshness unknown. The sum describes the supplied records. It establishes neither simultaneous measurement nor completeness of a cluster. No power, discharge permission, reserve or transferable energy is inferred.

### Check inventory membership

Use [hyphae-inventory](../examples/hyphae-inventory.json) when you know the expected members. Supply four fields in one object.

| Field | Value |
|---|---|
| `community_id` and `cluster_id` | Expected scope for every unit |
| `unit_ids` | Independent list of 1–256 unique IDs |
| `records` | Saved APIS Web response keyed by unit ID |

MOG requires an exact match, independent of order. Do not derive the roster from the response being checked. A timed-out collector can return a nonempty subset. The ordinary web reader can describe that subset, while the roster check withholds it. A match adds `roster_matched: true` to the storage report.

**Coverage does not establish freshness.** In the [native Java check](native-exchange.md#java-apis-inventory-services), APIS Web returned the previous inventory when the collector had no data. The replay had the same fingerprint as the original. Both reports keep `freshness` set to `unknown`.

### Emulator power sample

The [emulator example](../examples/hyphae-emulator.json) follows the [apis-emulator sample format](https://github.com/hyphae/apis-emulator/blob/1d1c3991cc9a82eda6b15dd70f2294553ca7b7e0/jsontmp/fakeResponse.json). All units need the same valid local `time` in `YYYY/MM/DD-HH:MM:SS`. The report leaves the UTC offset unknown. Use the web reader for a web record that retains legacy emulator fields. Other saved states and single-unit templates are outside this profile.

| Input | Snapshot | Meaning |
|---|---|---|
| `emu.rsoc` | `rsoc_percent` | Relative charge, 0 through 100 |
| `emu.ups_output_power` | `demand_w` | Demand in watts |
| `emu.pvc_charge_power` | `pv_w` | Solar power in watts |

In this example, demand is 575.5 W and solar power is 700 W. The signed difference `demand_minus_pv_w` is **−124.5 W**. The difference excludes battery flows, conversion losses and network limits. A single power sample cannot establish energy over an interval.

### Emulator series

For a complete simulation, use the [series example](../examples/hyphae-series.json). This MOG input groups raw emulator snapshots in a `samples` array. Supply `start_local`, `end_local` and a whole `step_seconds` between 1 and 3,600. Use 1–288 samples within the same file size limit. The emulator labels each sample at the **end** of its step. For example, a 15-minute run starting at 16:30 has its first label at 16:45.

The series reader requires consecutive timestamps, the declared end time and the same set of unit IDs throughout. It applies each step's watts for the full simulated step and divides watt-seconds by 3,600. The `mog.emulator-series/v1` report gives energy and final relative charge per unit, totals for demand and solar energy, and fingerprints of the normalized samples and summary. The example totals **293.875 Wh demand and 325 Wh solar** across two steps.

These are fixed steps on the simulator clock. Unknown UTC offsets remain unknown. Do not use this convention to infer elapsed time from irregular web or field observations. The [native APIS check](native-exchange.md#hyphae-apis-emulator) compares a separate run against the emulator's analyser.

### Input limits

- Use UTF-8 JSON up to 1 MiB and 1–256 units. IDs start with an ASCII letter or digit and may contain ASCII letters, digits, dots, underscores and hyphens. Maximum length is 64. The placeholder `NA` is rejected.
- Use finite JSON numbers, with nonnegative watts and whole Wh up to 2,147,483,647 per reading. Duplicate keys, booleans as readings, missing required fields and invalid scopes withhold the entire report.
- Only the listed data and required identity fields enter the snapshot. Serial numbers, addresses, operating modes and controls are excluded. Keep the original files private.
- The file readers run offline. They leave `native_import_verified` false. They do not run APIS, create deals, connect to a device or alter the Harbor transfer model.

## Other formats

~~~sh
python3 -B -S -m exchange power-grid-model loaded
python3 -B -S -m capacity study constrained | python3 -B -S -m exchange flexmeasures shortfall_lower_kw
~~~

The first command emits the same input as [the electrical worker](electrical.md). Choose `idle` or `loaded`. Run the separate native solver check to validate a calculation. The second command recomputes a [transfer report](transfer.md) before exporting one CSV metric. Choose `demand_kw`, `deliverable_upper_kw` or `shortfall_lower_kw`. Use a separate hourly kW sensor per metric and a separate source per scenario. The [native FlexMeasures check](native-exchange.md#flexmeasures) verified all nine combinations with resampling disabled.

## Study samples

The [LF Energy study coordinator](lfe.md#exchange-synthetic-samples) also exchanges bounded JSON samples, including RTDIP and CDS meter readings, OCPP measurements and the Power Grid Model input for a verified study.

## Add a project

Implement an in-memory converter and register an explicit name, project, direction, input format, output format and any fixed choices in `ADAPTERS`. Keep native dependencies in the project's separate qualification path. Include a small invented example, a versioned format, unit and time conventions, and [tests](../tests/test_exchange.py) for both successful conversion and rejected inputs. Verify each project against its own reference files or runtime before claiming compatibility.
