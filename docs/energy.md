# Plan a site, compare alternatives and review evidence

This is an offline experiment with **synthetic inputs only**. There is no vendor adapter,
exchange, equipment endpoint, field validation or authority to act. No operating system
clock, price feed or remote service is needed for a reproducible CLI run. Use a trusted
checkout with Python 3.10+ and SQLite. The optional [isolated workers and planning
API](energy-operations.md) have additional requirements.

~~~sh
python3 -B -S -m energy run --example home
python3 -B -S -m energy run --example fleet
python3 -B -S -m energy run --example compute
~~~

| Starting point | Try this change | What to inspect |
|---|---|---|
| Solar home | Set the mode to islanded and raise the backup reserve. Try both reserve-release settings. | Grid flows, usable energy, charging losses, low-priority shedding and closing energy |
| Community fleet | Lower the export limit or withdraw a resource from participation. | Resource export, eligible delivery at the meter and VPP shortfall |
| Compute facility | Change the primary connection, set turbine maintenance during an outage or change assumed reactive demand. | Lost service by priority, fuel, emissions, capacity margins and AC flags |

The examples are editable sizes and invented profiles. The home store has 13,500 Wh of
modeled internal capacity and 5,000 W limits. The large store has 3,916,000 Wh and
979,000 W per block. These quantities do not specify a commercial battery, warranty
or usable AC output. The **Superpower-inspired** example uses a publicly claimed
42 MW size only. The machine is a generic gas turbine. Every operating parameter,
including ramp, heat rate, startup, availability, prices and emissions, is illustrative.
Change the assumptions or leave supported fields unknown.

The same workspace also serves [facility studies](twin.md) at `/twin`.

## Browser walkthrough

On an isolated, trusted single-user machine, choose a new directory outside the
checkout. The following command explicitly starts a loopback development server.
Any local process that can reach it can use the same demo analyst identity.
Never expose it, port-forward it or use sensitive inputs. See the
[deployment boundaries](energy-operations.md) before using any other host.

~~~sh
umask 077
lab=$(mktemp -d)
lab=$(cd "$lab" && pwd -P)
printf '%s\n' "$lab"
python3 -B -S -m capacity web --planning --database "$lab/plan.sqlite3"
~~~

1. Open [Energy planning](http://127.0.0.1:8741/energy) locally. Keep the printed
   directory and database path. The transfer study is still available at the root.
2. Pick a starting point or import **Input JSON**. Add, edit or remove resources.
   Edit the calendar, power profiles and restrictions. Changing an interval preserves
   row order and changes elapsed time. It does no interpolation. Check every row.
   Set site limits, optional feeder and source declarations. The first site is primary.
3. Run the study. Inspect power and storage at an interval in **Dispatch**. The
   **Compare** tab lists candidate sites, sensitivities, unexpected losses, forecast
   error and the policy search. Wide tables and charts scroll horizontally. The
   ledger and JSON preserve numerical details.
4. Select **Use as reference**. Change a setting and run again, or open a different
   saved result. **Compare saved studies** checks the exact revisions and shows
   candidate minus reference. The area, day, zone, interval, window and currency must
   match. Check per-load demand, priority and service before comparing cost. Matching
   identifiers alone cannot establish physical equivalence. Keep the two case exports,
   both heads, differences file and comparison receipt.
5. Under **Evidence**, inspect sources, assumptions and cited facts. Add a note, lodge
   a proposal, or withdraw a source. A second analyst is needed to respond to a
   proposal. The demo identity can never provide two independent reviewers.
   Save the case and its current head separately. Export a CSV for convenience.
   After checking worker files under **Compare**, open **Evidence** and choose **Save
   linked case** and **Save linked head**. Keep the head separately. This creates
   a [portable review of the exact study and reports](review.md#link-checked-reports).
   Changing a file drops its attachment. Changing or reloading the study clears all
   checked files. Review notes in the workspace also change the revision.
   A saved input starts a new draft. The original study stays in history.
6. End the session and stop the development server with Ctrl+C. Reuse the dedicated
   path to reopen the workspace on the same revision. Export any draft before
   navigating away or ending a session.

## Offline round trip

Use a fresh private folder for each experiment and check every exit code. The receipt
on stderr is SHA-256 of the canonical JSON value, excluding the final newline. It is
the receipt of the complete report even when a table or CSV is displayed. Use a
separately protected copy of each receipt when verifying a handoff. A matching hash
cannot establish authorship, collection time or execution.

~~~sh
set -eu
umask 077
work=$(mktemp -d)
work=$(cd "$work" && pwd -P)
python3 -B -S -m energy.schema > "$work/request-schema.json"
python3 -B -S -m energy example --example compute > "$work/input.json" 2> "$work/input.sha"
python3 -B -S -m energy run --input --expect "$(cat "$work/input.sha")" \
  --as-of 1796083200 --output json < "$work/input.json" > "$work/run.json" 2> "$work/run.sha"
python3 -B -S -m energy replay --receipt "$(cat "$work/run.sha")" --output csv \
  < "$work/run.json" > "$work/intervals.csv"
python3 -B -S -m review open energy --expected "$(cat "$work/run.sha")" --actor first \
  < "$work/run.json" > "$work/baseline.json" 2> "$work/baseline.head"
python3 -B -S -m review brief --head "$(cat "$work/baseline.head")" --at 1796083201 \
  < "$work/baseline.json"
~~~

The command opens dispatch, economic or AC reports with their embedded source windows.
See [portable evidence](review.md) for the separate annotation, brief and lineage
commands. A complete case export from the application is already a portable case.
Pass it directly to `review read` or `review brief`. Keep current access rights,
scope and original source revision with every export.

Here is a second run changing one assumption. It requires the first shell example.
The dates in these examples are fictional UTC seconds.

~~~sh
python3 -I -B -S - "$work/input.json" > "$work/changed.json" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    site = json.load(f)
gas = next(a for a in site["assets"] if a["kind"] == "gas-turbine")
gas["maintenance"] = [True] * len(site["periods"])
site["sources"][-1].update(origin="user-input", reference="maintenance-case")
site["assumptions"].append("Turbine unavailable throughout.")
print(json.dumps(site))
PY
python3 -B -S -m energy run --input --as-of 1796083200 --output json \
  < "$work/changed.json" > "$work/new.json" 2> "$work/new.sha"
python3 -B -S -m review open energy --expected "$(cat "$work/new.sha")" --actor second \
  < "$work/new.json" > "$work/candidate.json" 2> "$work/candidate.head"
python3 -B -S -m energy.alternatives --at 1796083201 --reference "$work/baseline.json" \
  --reference-head "$(cat "$work/baseline.head")" --head "$(cat "$work/candidate.head")" \
  < "$work/candidate.json" > "$work/difference.json" 2> "$work/difference.sha"
~~~

Reproduce with the same assessment instant and `--receipt` set to the retained comparison
digest. Only a pair of dispatched planner cases is accepted. Offline files can fork.
The workspace checks both current tenant-local heads in a single transaction.

## Input and time contract

The [shape](../energy/schema.py) is JSON Schema Draft 2020-12. The [runtime
validator](../energy/model.py) also checks exact integer tokens, aligned series,
cross-field limits and identities. Use compact UTF-8 JSON with unique keys, at most
60 KiB, printable ASCII labels, local synthetic IDs and 1–8 explicit assumptions.
Use `mog.energy/v1`, mode `synthetic` and 1–3 connections. Include 1–10 resources,
at least one load, at most three stores and at most one turbine. Power ratings are
positive whole watts up to 100 MW. Stored energy is bounded by 500 MWh per store.

* Use 1–48 equal intervals of 5, 15, 30 or 60 elapsed minutes within one local day.
  `first` starts at 1. Match every start-inclusive, end-exclusive UTC key from the
  [market calendar](../markets/clock.py). Repeated local hours have different offsets.
  The report binds the checked-in clock digest. An area and a currency identify
  assumptions only. They do not establish market eligibility.
* Each source has a role, revision label, origin, state and validity window in UTC
  seconds. Use inventory, profiles, prices, connection and, with a turbine, fuel in
  that order. Origins distinguish simulation, user input, estimate and a reported
  observation. Origin is an assertion. Never put sensitive data in a label.
* The CLI defaults to the latest declared recording instant. `--as-of` sets a specific
  assessment time. The web application uses its trusted host clock. Future, expired,
  missing, revoked, conflicting or unknown declarations hold the study. The expiry is
  exclusive. A later withdrawal affects subsequent review and comparison.
* Missing power profiles, prices or turbine parameters withhold dispatch. A null
  forecast seed only removes the first score. Missing reactive power holds the
  corresponding feeder interval. Unknown queue estimates or one-time costs never
  turn into zero. A valid but held report can exit successfully. Inspect `status`,
  `missing`, `holds`, the selected issues and the separate feeder status.

## Calculation and limits

The [bus balance](../energy/dispatch.py) uses integer W per interval.

~~~text
PV used + turbine + battery discharge + import = served load + charge + export
requested = served + unserved
energy (Wh) = power (W) × minutes / 60
end Wh = start Wh + hours × (charge W × ηin − discharge W / ηout)
~~~

Availability and efficiency use parts per thousand. For example, 1,000 W charging for
15 minutes at 900‰ adds 225 Wh. Supplying 360 W for 15 minutes at 900‰ removes 100 Wh.
The [state update](../energy/physics.py) retains integer ticks across intervals. The
report stores large exact tick counts as decimal strings and rounded Wh for display.
Energy totals use W·min, so divide by 60,000 for kWh. No standby losses are modeled.

* A load requests base power plus cooling rounded up to the next W. Availability caps
  service. Unavailable demand is counted as unmet. Serve priority 1 first and break
  ties by ID. Cooling sheds with its parent. PV availability caps output at a fraction
  of nameplate. The unused available portion is curtailed.
* Islanding sets both grid limits to zero. Storage cannot charge while the fleet
  discharges. The meter never imports and exports together. A discharge must leave
  the reserve intact unless release is enabled in an island. Recovery below reserve
  is possible after reconnection. The terminal floor is a separate end condition.
* VPP targets use metered W. Enrolled solar exports receive credit before enrolled
  storage exports up to the target. Participation controls eligibility for credit.
  An opted-out battery cannot export. Opted-out PV can sell without target credit.
  A shortfall is priced and reported. There is no bid, baseline settlement or
  multi-meter aggregation.
* The turbine starts cold. Quiet periods, outages of that unit and maintenance block
  it. Four strategies consider off, backup, economic and net-load following. Each
  uninterrupted availability block has at most one start. Power moves within an
  interval ramp bound in both directions, with no minimum run or idle fuel. The last
  interval has no shutdown requirement. Fuel Wh = electrical kWh × heat Wh/kWh plus
  startup fuel. Direct g = fuel kWh × g/kWh of fuel. Imported and lifecycle emissions
  are outside scope.
* Prices are signed currency/MWh, including negative values. Use XTS for test units.
  Net cost adds purchases, battery throughput wear, fuel, variable generation, starts,
  unserved load, VPP shortfall and one horizon peak charge, then subtracts export revenue.
  Start and peak rates use milli units per start and per kW respectively. Other energy
  rates use whole units per MWh. Totals are rounded to micro units after summation.
  Independently rounded rows can differ from a rounded total. Site capital costs in
  whole units are separate. There is no tariff verification, tax, currency conversion
  or lifetime valuation.
* The search considers up to ten storage rules per turbine policy. Minimize unserved
  W·min in priority order, then terminal deficit. Self-consumption next minimizes
  imports plus turbine energy, then curtailment plus exports. Peak next minimizes
  maximum import. All objectives then minimize exact net cost, peak and throughput.
  Arbitrage protects opening energy as an additional terminal floor. Stable generation
  order breaks remaining ties. Constraints unmet by the selected rule do not prove
  that every other schedule is infeasible.
* The optional [HiGHS solve](../energy/optimization.py) minimizes operating cost under
  fixed per-interval served load and turbine output, with local PV priority and an
  enrolled-delivery floor. It enforces closing storage limits. Its objective can
  differ from that of the planner. The verifier reconstructs integer decisions, energy
  and costs. Replay alone cannot prove optimality or solver execution.
* Forecasts predict each base load or PV potential from the preceding supplied value.
  A separate seed may predict the first interval. Error is prediction minus input.
  MAE and bias use scored pairs only. The schedule uses perfect knowledge of the
  supplied profiles. These errors give no out-of-sample accuracy guarantee.

## Network and risk

Other sites use the same profiles with different supplied import and export caps.
Review requested load and injection margins independently, including the derated
case. Queue stage, months, upgrade and connection costs are user assumptions.
Sensitivity runs reschedule the primary site with one change at a time. The
[sudden-loss screen](../energy/continuity.py) instead removes one scheduled supply
for one interval, holding the rest fixed. Drop charging and exports before shedding
additional load. There is no recovery trajectory or probability model.

An optional [feeder](../energy/feeder.py) divides signed meter W and specified var
equally among 1–64 independent copies of the [two-circuit example](contingency.md).
Positive values mean consumption. Check one representative pair intact and separately
without circuits 31 and 32. Skip islands, missing reactive inputs and duties beyond
±4 MW or ±1 Mvar per pair. A balanced steady-state calculation flags a receiving
voltage outside 0.95–1.05 pu or current over an assumed rating. Upstream losses stay
outside the meter. No redistribution, remedial dispatch or island AC solve is modeled.

A feasible bus balance can coexist with a flagged or unevaluated feeder. The optional
Power Grid Model check compares numerical observations with the same analytical
inputs. It does not validate the assumptions. Escalate any real siting, interconnection,
protection, stability, commissioning or operating question to the utility and qualified
engineers. No study, receipt or review grants approval.
