# Transfer study guide

**Question.** How much of this hour's demand can an idealized network deliver under fixed supply and link limits? The answer is an upper bound. The remaining gap is a lower bound on shortfall under these assumptions.

## Reproduce a study

Use Python 3.10 or newer from a trusted source checkout. No package manager is required. The command writes one JSON result to standard output. It opens no listener and stores no history.

~~~sh
python3 -B -S -m capacity study constrained
python3 -B -S -m capacity study low-supply --reserve-kwh 6000
python3 -B -S -m capacity study headroom --district-kw 33000
~~~

For the browser use the [single-user instructions](../README.md). The browser and command use the same CPU routine. Opening a session rotates the supplied cookie. Choose a scenario, edit district demand and battery reserve, and run the study. Opening a saved record restores its inputs. Check the revision, timestamp, limits and cut before interpreting the totals. Recording time is distinct from the synthetic interval.

| Built-in case | Available kW | Demand kW | Upper bound delivered kW | Supply gap kW | Additional transfer gap kW |
|---|---:|---:|---:|---:|---:|
| constrained | 46,000 | 32,000 | 30,000 | 0 | 2,000 |
| low-supply | 20,000 | 32,000 | 20,000 | 12,000 | 0 |
| headroom | 46,000 | 32,000 | 32,000 | 0 | 0 |

### Assumptions

Every case is a separate synthetic hour from 17:00 inclusive to 18:00 exclusive UTC on 15 January 2030. Average active power uses whole kW. Stored energy uses whole kWh. No result is carried to the next study.

- The plant bus has a nuclear generation availability limit. Link tx-1 leads from plant to junction. The junction has a gas turbine limit and 7,000 kW of load. Link dx-1 leads to the district with one battery and a configurable load. The asset and bus IDs stay fixed across the three cases.
- The battery starts at 6,000 kWh. Ideal discharge is bounded by 8,000 kW and by energy above reserve divided by one hour. A 4,000 kWh reserve therefore contributes at most 2,000 kW. There is no charging, efficiency loss or chosen dispatch.
- A virtual source supplies each net generator and the battery. Load edges go to a virtual sink. The solver finds augmenting paths in the residual network and checks that a minimum cut has the same capacity as the maximum flow. Equivalent cuts can exist. A cut may contain a load edge. It is not a switch recommendation.
- Supply gap is the positive part of demand minus aggregate availability. The additional transfer gap is the lesser of demand and availability minus maximum flow. The two gaps sum to demand minus maximum flow. Under the constrained assumptions, the source-side cut includes 20,000 kW on tx-1, 8,000 kW of gas and 2,000 kW of storage.
- No voltage, phase, frequency, reactive power, losses, line physics, switching, start delays, ramps, protections, fuel, nuclear operating limits, safe islanding or plant controls are modeled. Never use these numbers for dispatch, safety, equipment sizing or a claim of reliable service.

### Application boundary

Use the [versioned contract](openapi.json). Send same-origin JSON requests. The HTTP host must authenticate each hosted request, assign REMOTE_USER in server context and pass a server-owned mapping of subjects to tenant and role. Client identity headers have no authority. The local lab instead uses a fixed demo analyst. It is not a multi-user service.

1. POST an empty JSON object to /v1/session. Keep the HTTP-only cookie and return the issued CSRF token in X-CSRF-Token for subsequent writes. The server enforces a 15-minute idle and eight-hour absolute session limit on requests. The hosted cookie requires HTTPS. Loopback uses a separate development cookie.
2. Choose a returned scenario object. Keep the template fingerprint. Supply integer district_kw in 0–100000 and reserve_kwh in 0–6000. POST to /v1/studies with an Idempotency-Key of 16–80 letters, digits, underscores or hyphens. Retry the same body with the same key after a lost response. The server returns 201 for a new receipt, 200 for a matching replay or 409 for a conflict. A new key creates a separate study.
3. GET /v1/studies for the latest 20 accessible records or /v1/studies/{id} for a replay-checked report. Analysts and readers can retrieve their tenant's reports. Readers cannot submit. A proposed advisor host must supply a separately verified analyst in server context under mog.initiator. The advisor can submit a proposal only, with no history or export access. The test host simulates this context. A single host must call Application.replace_grant when a grant changes to invalidate existing direct and delegated sessions. An offline revoke and regrant with no application notification cannot be detected. Distributed revocation remains unimplemented. No automatic approval exists.
4. GET /v1/studies/{id}/{series}.csv for demand_kw, deliverable_upper_kw or shortfall_lower_kw. Each file contains event_start and event_value with a single UTC start and average kW. Preserve the study ID, separate sensor mapping, one-hour resolution and synthetic origin alongside the file. A modeled bound must never be posted as a measurement. The [native FlexMeasures test](native-exchange.md#flexmeasures) verifies each single-row file with resampling disabled.
5. POST an empty object to /v1/logout to revoke a session. This closes the application session only. Reloading can open a new session through the trusted host. Close the browser tab after use. Expiry blocks new requests and cannot erase previously displayed data or downloaded files.

The application rejects invalid sessions (401), origin, scope or write authorization failures (403), missing or out-of-scope records (404), unknown methods (405), unverifiable reports (409), bad framing or input (400, 413, 415, 422), an exhausted local budget (429) and unavailable storage (503). Bodies are limited to 2,048 bytes. The budget allows 60 authenticated API attempts per subject and tenant per fixed minute, excluding logout. It is not distributed attack protection. Some requests fail before the database is reached. A separate gateway log is required for complete rejection coverage.

The local database stores sessions, per-subject budgets, original studies, audit entries and a pending event for each saved study. A transaction failure withholds the saved result. The outbox is local only. No broker consumer, tamper-resistant log, restore automation or automatic retention policy is provided. Hashes support comparison and do not prove provenance. Back up the database consistently. Protect the local directory and keep all runtime state outside source control.

## Build, check and transfer

Use the [trusted base requirements](batch.md#build-and-check-a-local-archive) for BASE and PIN. Confirm Python and SQLite support separately. Choose a new private directory outside Git for DEST. The packer includes only the license, selected application modules and static browser files. The default OCI command runs a finite CPU study. The development listener is neither exposed nor suitable for serving other machines.

~~~sh
python3 -B -S -m unittest discover -s tests -v
python3 -B -S -m capacity.delivery build "$BASE" "$PIN" "$DEST"
python3 -B -S -m capacity.delivery verify "$BASE" "$PIN" "$DEST"
python3 -I -B -S "$DEST/transfer.pyz" study constrained
~~~

The directory contains the portable application, OCI tar, a manifest, one draft profile definition and three pairs of profile and suspended plan files. Each plan includes shared namespace, network policy and service account drafts. Review separately. Do not submit the bundle as one manifest. Verification rebuilds every file from the same source and base. No registry, control plane, cluster client, signature, runtime execution or native solver is involved. See [delivery gates](architecture.md#kubernetes-api-and-lifecycle).
