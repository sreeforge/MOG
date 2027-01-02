# Hardware twins

The Wave of Hardware adds a file-based analyst workspace and an offline command line.
Use invented or carefully redacted examples in a private environment. Every study
is a finite snapshot. No code here contacts devices, executes control logic,
loads firmware, dispatches a vehicle or establishes engineering approval.

Use [Digital twin](twin.md) to place a site in 3D, map a reader file, index an
inspection image or rehearse missions with facility power dependencies. The
facility record can export its underlying hardware record for review here.

## Follow a transformer alarm

With Python 3.10+ and SQLite, run these commands in a trusted checkout on a POSIX host.
Keep the output directory private, outside the repository. No dependencies to fetch.

~~~sh
umask 077
work=$(mktemp -d "${TMPDIR:-/tmp}/mog-hardware.XXXXXXXX")
work=$(cd "$work" && pwd -P)
printf '%s\n' "$work"
python3 -B -S -m hardware catalog > "$work/catalog.json"
python3 -B -S -m hardware example > "$work/site.json"
python3 -B -S -m hardware replay < "$work/site.json" > "$work/start.json"
python3 -B -S -m hardware demo --robot DR-07 --confirm > "$work/run.json"
python3 -B -S -m hardware verify < "$work/run.json"
python3 -IBS -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["record"]))' \
  < "$work/run.json" > "$work/record.json"
python3 -B -S -m hardware frame Demo < "$work/record.json" > "$work/frame.pgm"
python3 -B -S -m hardware demo --robot QD-08 --confirm --fault link-loss > "$work/held.json"
~~~

A successful replay returns `replay_matches=true` and `source_authenticated=false`.
The example's oil temperature first reaches 82 °C on sample 7 and ends at 86 °C.
The crew sees two eligible inspection exercises. Charge margin above reserve
after the assumed trip is 40 percentage points for the drone and 36 for the
quadruped. These are invented charge costs. No flight duration is inferred.

On an existing [private host](private-operations.md), sign in as an analyst
and open **Hardware** from Energy or go to `/hardware`.

1. Select the main transformer. **Signals → Replay events** shows what was
   usable at each receipt or expiry. Changing the cursor leaves the study intact.
2. Choose **Inspect options**. Check the instrument, thresholds and reasons
   for each eligibility decision. Acknowledging an alarm leaves it active.
3. Pick a robot, review the assumed conditions and confirm one simulation.
   Automatic takeoff or walking, photography and return are simulation events.
   A synthetic 32 × 20 grayscale image has relative intensity only. The preview
   uses false color. The CLI writes PGM, the browser exports PNG. The record
   binds the original simulated frame to the camera, robot and source sample.
4. **Review finding** can refer the work, estimate a temperature reduction
   or run a bounded cooling exercise. **Audit** shows the decision history.
   Export the record to reopen, and download the report to verify independently.
   Export before leaving, rotating credentials or ending the session.

For the automatic cooling exercise, a person first confirms the frame and
assumptions. Heat gain is 10 kW, modeled removal is 50 kW, heat capacity is
100 kJ/K, and the step is 10 s. The first step changes temperature by
`(10 − 50) × 10 / 100 = −4 K`. Removal cannot cool below the modeled coolant
floor. The auxiliary load of 1.8 kW runs for 40 s, consuming 20 Wh. Two projected
readings at or below 73 °C lead to independent verification. At 50 s the exercise
reports 71 °C versus 91 °C without intervention. The original alarm and 86 °C
reading persist. The model omits spatial gradients, transport delays, protection,
equipment dynamics and failure probabilities. A recorded recommendation never
permits a repair.

Try a link loss. The model accounts for the full trip charge, records one
attempt and holds the robot, payload and shared dock. Keep the record intact.
Reconcile uncertainty independently before creating a new exercise. No restart,
time advance, duplicate request or reconnect releases those resources in the
record. Heat limits, missing state, local holds and a depleted energy budget
can stop the cooling simulation too.

## Bring an inventory or study

Open **Import site**. Choose any **Example** entry to replay an invented
file included with MOG. The examples exercise the same file readers as your
own imports. Their data lanes illustrate the origin of a file, never proof of
a physical source. The [control center](../examples/hardware-exchange.json)
example has five ports. Four have explicit point mappings. One of the four
reports a held interchange value. See **Audit → Site review**, then choose
**Unmapped port** to locate the fifth. A matching protocol and edition alone
leave the port inventory-only.

The [water station](../examples/hardware-water.json) has a passive reservoir,
a pump and two separate instruments. Open **Signals**. The depth rises from
3.900 to 4.125 m. The first outlet pressure is 123.4 kPa. The next selected
object carries a quality warning, so the pressure becomes unknown even though
its neighbors still report good quality. The files, offsets, units, timestamps
and 100 ms error bounds are invented. No device mapping has been verified.

The review groups evidence for follow-up by asset and owner. Reasons include
unresolved inspection outcomes, active alarms, unusable readings, changed
configuration, supplier claims, identity, interfaces and support. One
instrument and the asset it measures may share a finding. Absence of findings
does not establish health. Download the reference-only review, retain the
original report separately and check the review against fresh replay of
the same record. The companion receipt covers its summary. Both contain
sensitive metadata. The order is for reviewing evidence. No work is issued.

Use **Import envelope** for the complete interchange examples below,
or select the specific format for its `data` field alone. The latter asks
for a site name, source label and UTC evaluation time. It uses `Local` and
`station` as the site and owner identifiers. Keep stable, distinct aliases in
a full envelope when comparing sites or exchanging records.

~~~sh
python3 -B -S -m hardware import < examples/hardware-history.json > "$work/history.json"
python3 -B -S -m hardware replay < "$work/history.json" > "$work/history-report.json"
~~~

Each [import](../hardware/onboard.py) uses `mog.hardware-import/v1` with
`format`, `id`, `name`, `owner`, `reference`, `now` and `data`.
Preserve the original sanitized envelope alongside the site. Its canonical
JSON digest travels with the result. No remote reference is resolved.

**Clock evidence for imported telemetry.** The historian CSV, PI snapshot
and PubSub formats accept a top-level `clock_error_ms` on the envelope. Use
a documented upper bound for uncertainty between source and evaluation
clocks, rounded up to a whole millisecond (1–86,400,000). With mixed
instruments, use a bound covering all of them or split the study. Leave it
absent or null when unknown. Good readings then remain visible in history
but unusable for freshness or alarm transitions. Bad or uncertain quality
still applies. Millisecond precision alone says nothing about synchronization.

The three bundled exports explicitly assume 100 ms for illustration. When
opening one raw file the form starts blank. When opening a complete envelope
the bound comes from the file. Older converted sites may contain a zero
introduced by an earlier importer. Their original records still replay as
declared. Preserve that evidence and reimport the source with a documented
bound or unknown timing before making comparisons. A newly imported file
may therefore yield a different receipt and alarm history.

* [Historian](../examples/hardware-history.json) uses `history-csv/v1`. Keep
  the exact header, stable tag metadata, explicit units, source and receipt
  offsets, event sequence and quality. In this example a disconnect, reconnect
  and uncertain 72 °C reading leave the original alarm active. This is MOG's
  own CSV convention.
* [Disturbance recording](../examples/hardware-disturbance.json) uses
  `comtrade-1999/v1`. The browser takes a redacted .cfg and .dat with the
  same base name. Choose the recorder's UTC offset at capture time and a
  clock error bound in microseconds, or leave the bound unknown. Only the
  contents go into the envelope. The CLI takes `cfg` and `dat` as ASCII
  strings, `utc_offset` such as `+05:30` and `clock_error_us` or null.
  Keep the original sanitized pair together. A matching name alone cannot
  prove that the two files belong together.
* [Equipment inventory](../examples/hardware-scl.json) uses `scl-2007b4/v1`.
  Export the permitted IEC 61850 SCL substation and IED tree only. Logical
  nodes, voltage levels and bays establish identity. A supplied manufacturer,
  type and configuration version travel with the IED. Conflicting voltage,
  server or LN0 declarations are refused. Addresses, datasets,
  subscriptions, settings and command semantics are out of scope.
* [Cooling station](../examples/hardware-pubsub.json) uses `ua-pubsub/v1`.
  Bind one OPC UA 1.05 JSON publisher, writer, metadata version and explicit
  scalar field map. Only whole key frames of the shown shape are accepted.
  The first sequence maps to 1. A writer restart or wrap needs a new window.
  Duplicate frames preserve history, a conflicting frame identity stops the
  import, and a sequence gap quarantines points. Replay follows field map
  order within a frame. No broker or discovery service runs.
* [Component inventory](../examples/hardware-components.json) accepts the
  `cyclonedx-16/v1` subset of CycloneDX 1.6 JSON. Keep short unique
  `bom-ref` aliases, serial, incrementing version, selected component fields
  and optional SHA-256 declarations. The optional `mog:family` property is
  a local device classification. Containment, explicit dependencies and
  unreported dependencies are distinct. Supplier advisories identify
  candidates for review. No scanner, signature verification or installation
  runs. Compare two revisions of the same serial only after checking stable
  reference meanings. Absence of a finding leaves exposure unknown.
* [Network model](../examples/hardware-cim.json) uses `cim16-pair/v1`.
  Import a matched [CGMES 2.4.15 EQ and SSH projection](../hardware/cim.py).
  Review local equipment and terminal references, base voltages, line
  resistance and reactance and load P/Q. kV, MW and Mvar become V, W and var.
  This does not solve a network or validate a complete exchange.
* [Tag inventory](../examples/hardware-tags.json) uses `tag-inventory/v1` and accepts selected Ignition 8.1 folders and atomic tag
  metadata. [Stream history](../examples/hardware-stream.json) uses
  `pi-snapshot/v1` and accepts a mapped sequence of numeric PI Web API
  Stream.GetEnd exports with quality flags. Both require redaction. See
  [executable examples](../tests/test_hardware_import.py). No SCADA server
  session, subscription, command or vendor driver exists here.
* **Saved energy study** rechecks access and the current case head, replays
  the study and projects up to eight intervals into a separate modeled site.
  [The bridge](../hardware/bridge.py) preserves the source digest, average W
  and ending Wh. Grid import and battery discharge are positive. Unserved
  power and requested cooling remain distinct from power served. Start
  another window to inspect a different interval range.

### Replay consecutive SCADA exports

To follow a point across files, choose **Consecutive SCADA exports** and
select 2–8 complete JSON import envelopes. Review the displayed order.
**Move file earlier** changes the order before submission. The browser sends
the contents only. **Signals** shows the combined history. **Audit** lists
the inclusive receipt cutoff, event count and source digest for every file.

Use one format from the three timed exports above. Keep the same site ID,
name, owner, source label, clock bound, point set, units, lifetimes and alarm
policy. PubSub also requires the same writer, metadata and ordered field
map. For each envelope set `now` to a strictly later cutoff. Every receipt
must follow the previous cutoff and fall at or before its own. Export the
same tag set in each file. Never invent a sample to fill a hole.

For the CLI or the existing import API use
`{"revision":"mog.hardware-series/v1","windows":[...]}` with the original
envelopes in order. This example splits the bundled historian exchange
after the disconnect. The second file contains a reconnect and an uncertain
low value. The alarm from sequence 2 remains active across the boundary.

~~~sh
python3 -IBS - <<'PY' > "$work/series.json"
import json
with open("examples/hardware-history.json") as original:
    site = json.load(original)
header, *events = site["data"].splitlines()
first = dict(site, now=site["now"]-88000, data="\n".join([header]+events[:3]))
last = dict(site, data="\n".join([header]+events[3:]))
print(json.dumps(dict(revision="mog.hardware-series/v1", windows=[first, last])))
PY
python3 -B -S -m hardware import < "$work/series.json" > "$work/joined.json"
python3 -B -S -m hardware replay < "$work/joined.json" > "$work/combined.json"
python3 -B -S -m hardware verify < "$work/combined.json"
~~~

A complete series shares the same size and event limits as one import.
The [series reader](../hardware/series.py) preserves sequence numbers and
rechecks all PubSub frames together before replay. Neither file boundaries
nor retransmission reset freshness, alarms or quarantine. No automatic
sorting, de-duplication of files or recovery from a writer restart is
performed. Resolve inconsistent metadata, missing points or overlapping
windows independently. Starting a separate study drops the previous context.
Keep all originals, including any chronology you could not reconcile.
Hashes cannot establish completeness, equipment identity or authenticity.

### Replay a disturbance

The [reader](../hardware/disturbance.py) keeps a separate read-only excerpt.
It accepts COMTRADE 1999 ASCII with one uniform integer rate, a nominal 50
or 60 Hz, zero skew and a time multiplier of one. Use up to eight channels
including at least one V or A channel. Supply 2–1,024 rows, at most 4,096
sample cells, 4,096 bytes of CFG and 48,000 bytes of DAT. Use short station,
recorder, channel and circuit aliases, six fractional second digits, and
start and trigger timestamps at the same fixed offset. Compare timestamps
against the declared rate to within one microsecond. Other editions, binary
data, nonuniform sampling, ambiguous time zones and unknown units require
a separately reviewed conversion.

In Inventory, drag or use arrow keys on the sample slider. Select a gap or
status change to align all channels. Times preserve microseconds in this
view. The threshold and freshness rules of normal telemetry do not apply.
The example has 65 samples at 1,600 samples/s. Sample 27 is at the trigger,
sample 32 has a missing voltage and sample 49 is a contact change.

Scale each analog count once with `a × count + b` on the declared primary
or secondary side, then round to thousandths. Transformer ratios remain
metadata. The value 99999 represents a gap. A gap withholds that channel's
whole-window RMS. Minima and maxima include only present samples. A status
change records the first differing sample, without assuming an exact edge
time. The plots label their scales separately. Always check the original
units, recorder settings, clock and channel map.

Compare configuration on the Audit tab also compares trigger times for
two recordings of the same station, site and owner. The difference is the
open trigger minus the baseline trigger. Overlapping or touching uncertainty
intervals and unknown bounds leave order unresolved. Bounds are supplied
claims. Neither trigger order nor a waveform establishes fault causation,
protection performance or permission to reclose.

### Asset and signal contract

Use **Create a synthetic site** to start with one asset. Add a component, an
inventory port, a simulated current loop or a contact. A passive transformer
can be measured by its child instrument. For a new site version, start from
the original site document and retain the old reviewed record separately.

Try this short exercise in **Hardware**.

1. Create a synthetic site with a transformer. Add a temperature sensor as
   its child with a simulated current loop. Select the parent as the observation
   target. With a 0–100 °C range, 8,000 µA gives 25 °C. The source and receipt
   use the simulated site clock. Zero assumes exact model time. Leave the
   clock error bound empty to see how a missing bound holds the value.
2. With a zero bound and 60 s lifetime, open **Signals → Set thresholds**.
   Raise at 80 °C and reset at 70 °C. Use **Simulate event** to add 17,600 µA
   and see an alarm at 85 °C. Disconnect the signal, then reconnect it.
   A new sample is required. A 12,000 µA reading with uncertain quality
   leaves the alarm active. Another 12,000 µA reading with good quality
   clears it at 50 °C.
3. Advance time by 60 s without adding a sample. The reading expires at the
   boundary. Inspect **Replay events** and export the record. The clock
   advances across the whole site, including other points and review windows.

Simulated contact events also use the configured polarity. The editor takes
current-loop and contact inputs only. Each edit replays a new draft and
changes its digest. Keep a copy of the old draft first. Once decisions are
recorded, preserve that record and start a new simulation to edit inputs.
The read-only lanes never offer these edits.

`mog.hardware/v1` identifies a site, owner, reference and evaluation instant.
`simulated` is the only decision lane. `observed-export` describes a supplied
file of unverified origin. `modeled` covers calculations and model exchange.
Imported facts and previous actor names remain assertions. A person who can
rewrite every file can also rewrite its digests.

* An asset has a stable alias, family, source, owner, zone, stage and optional
  parent. The roster, components and links describe a declared topology.
  Parent and `depends-on` prerequisites must be acyclic. Electrical feeds
  may be meshed. No outage or safe switching inference follows from a link.
  The nuclear entry is a passive grid handoff only, with no signals, child
  components, protection model or automation.
* A port separates the physical medium, declared transport, protocol, edition,
  vendor profile, clock, time uncertainty and security assertion. A point
  binds a measured asset to its source asset, port, versioned codec, explicit
  field mapping, unit, lifetime and optional high/reset thresholds.
  Unbound ports and unknown editions are inventory only. A mismatched point
  is rejected. A device family never confers a protocol or permission or a live path.
* Source and receipt times are Unix milliseconds, 2000 through 2099 UTC.
  Text timestamps require an explicit offset and lossless millisecond
  precision. Supply integer clock uncertainty in milliseconds. An unknown
  clock, missing bound or future source time prevents use. Freshness ends
  when age plus uncertainty reaches the point lifetime. Quality can only
  worsen during normalization.
* Arrival order is explicit. Each point uses a positive source sequence.
  Identical repeated events do not refresh state. Contradictions, gaps or a
  reversal hold the rest of that point's window. A new verified baseline is
  needed. A link-up requires a later sample. Expirations at one instant occur
  together before arrivals. Acknowledgement never substitutes for a fresh
  good reading at or below reset.
* Normalized values and thresholds are signed integer thousandths of the
  unit. `1000` in `state` means true. Fixed-point conversion rounds to nearest,
  ties to even. Missing and unusable values never become zero. See
  [limits and units](../hardware/values.py) and the
  [positive and negative vectors](../tests/test_hardware_codecs.py).

### Extending an interface

Run `python3 -B -S -m hardware catalog` for the exact versioned vocabulary,
accepted fragments, lane and stage rules. The [binary and I/O readers](../hardware/field.py),
[structured values](../hardware/messages.py) and [other profiles](../hardware/profiles.py)
implement passive conversions only. For instance, the Modbus reader requires
the captured register identity separately from a response PDU. A DNP3 analog
object body requires prior index resolution. Neither establishes an endpoint.
IEC 60870-5-104 ASDUs use a restricted header and single-object mapping.
SCL inventory is separate from MMS, GOOSE and sampled values. Credentials,
live subscriptions, write functions and active device discovery are unsupported.

#### Select one measurement from an archived group

Use these readers only with a verified external layout and source time.
They require an explicit point binding. The catalog marks them with
`explicit_layout`. A port alone does not advertise them as candidates.

* `register-block/v1` selects one 16-bit word in a Modbus 1.1b3 function
  03 or 04 response. Map `register` to the zero-based capture start, `count`
  to 2–125 words and `offset` to 0 through count minus one. The last register
  must fit 16 bits. The capture must repeat the start and supply exactly
  those bytes in `pdu`. Compare an optional unsigned `missing` sentinel
  before interpreting the selected word with `signed` and decimal `exponent`.
  In the example, the second word at offset 1 is 0x101d in the last sample.
  At exponent −3 it yields 4.125 m. Do not infer multiword values.
* `serial-group/v1` takes a restricted IEC 60870-5-101 spontaneous ASDU.
  Declare the cause, station and object widths in bytes (1–2, 1–2, 1–3),
  station, type, exponent, ordered `layout` of 2–24 unique explicit addresses
  and selected `object`. Only types 1, 11 and 13 with SQ=0, cause 3 and
  zero originator where present are accepted. Every address must match in
  order. Only the selected object's quality and value are decoded. In the
  example, object 8 has 1234 counts at exponent −1, then invalid quality.
  Its neighbors have no independent point bindings.
* The single-object readers retain their exact length checks. No reader
  guesses a layout from a longer response. A rejected capture needs review.
  No request, frame transport, authentication or per-device scaling is
  inferred. Enter the declared unit exactly, including `m` versus `mm`.

The [interchange readers](../hardware/exchange.py) use local JSON projections.
These require a trusted process outside MOG to resolve, verify and redact
the original traffic and context. SHA-256 labels are supplied claims.

* A single IEEE C37.118.2-2011 FLOAT frequency uses Hz. Bind the configuration
  digest, ID and time base. Only ordinary timestamps that fit milliseconds
  without rounding are accepted. A nonzero quality byte or STAT withholds
  the value. No raw frame, fixed-point deviation, angle or calibration test.
* An ICCP/TASE.2 Edition 2 extended real point uses named flags, domain,
  point and bilateral table digest. Held, suspect, invalid or time-invalid
  indications are unusable. Calculated, manually entered, estimated or
  abnormal values cannot become fresh telemetered data. No MMS association.
* OpenADR USAGE follows the 3.1.0 guide's direct-reading shape for one
  resource, one interval starting at index zero and one nonnegative KWH
  value. The timestamp is the exclusive end of 15, 30 or 60 minutes.
  Output is Wh. This is neither a load prediction nor an event request.
* An IEC 60870-5-101 ASDU requires explicit one- or two-octet cause and
  station widths and a one- to three-octet object address. The 104 mapping
  fixes these at 2, 2 and 3. Both accept a single spontaneous type 1, 11 or
  13 with no embedded timestamp. No serial or TCP framing is accepted.

Try `python3 -B -S -m hardware example --site exchange`. Pipe the result to
`python3 -B -S -m hardware replay`. Run the catalog command to list the other
example IDs and supported offline shapes.

Declare an unrecognized family as `unclassified` and keep its product or
profile label. New functionality needs a reviewed [Codec](../hardware/readings.py)
with a unique revision, exact input keys, typed map validation, units,
missing-value rules and a deterministic reader. Register it explicitly in
[the site compiler](../hardware/site.py) and include new modules in
[the image inventory](../gridcore/inventory.py). Add independently derived
positive and negative vectors and browser replay for new import types.
No runtime plugin loading. Keep transport, field semantics, source identity
and control permission independent. A passing fixture proves only that
conversion. Independent conformance testing, manufacturer profiles, isolated
hardware qualification, cybersecurity review and site-specific authorization
remain separate prerequisites for any future field path.

## Analyst API

The [existing host](energy-operations.md#planning-api) handles identity, HTTPS,
origin, sessions, budget, CSRF, tenant-scoped transactions and audit. The
[hardware routes](../hardware/service.py) require an analyst acting directly.
Reader and advisor grants do not authorize these operations. The browser
does not take a user or role from a file. Use JSON under `/v1/energy/hardware/`.

| Method and suffix | Body or purpose |
|---|---|
| GET `catalog` | Equipment kinds, exact file readers, flags and import IDs |
| GET `example` | Fresh invented station and initial report |
| GET `examples/{id}` | An invented lesson listed in `catalog`, run through its reader |
| POST `import` | Import envelope or ordered series of timed exports |
| POST `replay` | Raw site or `mog.hardware-record/v1` |
| POST `study` | Saved case `id`, current `head` and `end` as a 1-based interval or null |
| POST `actions` | `record` and `action` with `X-MOG-Head` and `Idempotency-Key` headers |
| POST `compare` | `baseline` and `candidate` sites or records of the same owner, site and lane |

Study operations return a record, a report and its SHA-256. Compare returns
a summary and receipt. It examines configuration, point bindings, links, plans,
holds and policy changes. Sample values are excluded. Matched recorder excerpts
also include the separate trigger-time comparison. The digest of
a document is over [MOG's JSON encoding](../lfe/catalog.py). Browser-equivalent
integral numbers are normalized after shape checks.

The local `apply` command takes `{record, before, key, action}`. `before` is the
record head. Keys are 1–32 alphanumeric, underscore or hyphen characters,
beginning with an ASCII letter. For example, append a simulated acknowledgement
to the initial study and verify it.

~~~sh
python3 -IBS - "$work/start.json" <<'PY' > "$work/decision.json"
import json, sys
with open(sys.argv[1]) as source:
    record = json.load(source)["record"]
print(json.dumps(dict(record=record, before=record["head"], key="ack1",
                      action=dict(kind="acknowledge", point="oil"))))
PY
python3 -B -S -m hardware apply < "$work/decision.json" | python3 -B -S -m hardware verify
~~~

* [Decisions](../hardware/workflow.py) include alarm acknowledgement,
  lifecycle steps, maintenance-only patch plans, inspection, review and
  modeled response. An inspection requires the exact current proposal digest
  and explicit confirmation. A review pins the frame digest. Declared identity,
  ownership, mappings, commission, local release, interlocks, exposure review,
  support and validity windows constrain each exercise. A changed asset
  needs a new reviewed baseline before a new mission. Local control and
  protection retain authority.
* The `configure` and `control` intents accept only an asset ID and always
  record a refusal. A policy denial is a completed review event. Check
  `report.audit[].accepted` and `outcome`, including holds, even on HTTP 200.
  Malformed requests fail. Missing grants, invalid CSRF, cross-tenant lookup,
  stale heads, conflicting keys and size violations retain host error behavior.
* The server checks keys against the **supplied record**. An exact repeated
  step in that history is idempotent. Separate branches can exist. There is no
  authoritative command log, shared queue or global single-writer guarantee
  for hardware files. Audit receipts on the host cover requests, including
  policy outcomes, without storing raw device files in the workspace.
* The bound is 96,000 bytes per input and 192,128 per comparison. Sites have
  up to 72,000 encoded bytes, 100 assets, 6 ports per asset, 240 links,
  64 points, 192 arrivals, 12 fleet members and 32 review steps. Smaller
  format or encoded-size limits can bind first. A full record is held.
  Archive it and use a new bounded study with an explicit source reference.

## Disconnected evidence exchange

The optional [edge CLI](../hardware/edge.py) is an owner-local SQLite FIFO.
It carries replay records only. There is no automatic sender, listener,
hardware action or network retry. Use one fresh private local directory per
trust boundary, owner-only mode, reliable local locking, encrypted media and
a separate protected archive. Keep the database outside the checkout. Never
accept an SQLite file from another party. Restore validated JSON snapshots
into new paths.

This exercise uses the invented `record.json` above. Both ends deliberately
share a test directory and stream here. Use independently provisioned,
authenticated endpoints and protected file transfer outside the program in
a real evidence-handling process.

~~~sh
python3 -IBS - "$work" <<'PY'
import json, pathlib, secrets, sys
stream = secrets.token_hex(16)
for role in ("outbox", "inbox"):
    draft = dict(revision="mog.hardware-edge/v1", stream=stream,
                 owner="station", site="north", lane="simulated", role=role, depth=4)
    (pathlib.Path(sys.argv[1]) / (role + ".json")).write_text(json.dumps(draft))
PY
out="$work/out.db"
inbox="$work/in.db"
python3 -B -S -m hardware edge create "$out" < "$work/outbox.json"
python3 -B -S -m hardware edge create "$inbox" < "$work/inbox.json"
python3 -B -S -m hardware edge enqueue "$out" < "$work/record.json"
python3 -B -S -m hardware edge next "$out" > "$work/message.json"
python3 -B -S -m hardware edge receive "$inbox" < "$work/message.json" > "$work/ack.json"
python3 -B -S -m hardware edge ack "$out" < "$work/ack.json"
python3 -B -S -m hardware edge status "$out"
python3 -B -S -m hardware edge backup "$inbox" > "$work/backup.json"
proof=$(python3 -IBS -c 'import json,sys; print(json.load(sys.stdin)["sha256"])' < "$work/backup.json")
python3 -B -S -m hardware edge restore "$work/recovered.db" --sha256 "$proof" < "$work/backup.json"
python3 -B -S -m hardware edge status "$work/recovered.db"
~~~

Verify `pending` is zero on the sender and one on the restored receiver.
The example obtains a checksum from the same file solely to exercise the
mechanics. Real recovery requires an independently retained, authenticated
receipt and a check of scope, position and tip against the last trusted
handoff. Digests do not authenticate senders, receipts or prior reviewers.

* One stream binds a 128-bit identifier, owner, site, lane and ordered
  predecessor digests. Only acknowledge a trusted receiver's durable receipt
  for the current head. For a lost response, deliver the exact same evidence
  again. Duplicate recognition is bounded by pending records and the latest
  committed cursor. An older unknown receipt or gap requires reconciliation.
* Depth is 1–16, default 8. SQLite uses synchronous FULL and local transactions.
  A full queue rejects new evidence without eviction. Monitor `pending`,
  `depth`, `through`, `position`, `tip`, `payload_bytes`, free disk and receipt
  lag. Keep room for journals and at least two verified snapshots. A busy,
  read-only, corrupt or full store must stop the handoff. Preserve both ends.
* After an independent backup, restore and verification, the receiver owner
  can explicitly run `edge archive` on the inbox with the exact snapshot
  receipt via `--sha256`. This prunes the verified prefix and retains the
  chain cursor. A changed inbox requires a fresh snapshot. Restore into a
  new file and reconcile with both endpoint owners before resuming.
  No safe rollback distance, storage lifetime or recovery time is guaranteed.

## Hosting and acceptance

The [physical server, Compose and Kubernetes plans](private-cloud.md) use
the same workspace. The web image includes the hardware API and static files.
The edge CLI and its local database stay outside that image. No additional
service, privileged container, device mount, cluster permission, topic,
persistent volume or Internet access is required by the web change. Use
the existing single-writer SQLite volume or PostgreSQL path. See the
[operator runbook](private-operations.md) for certificate custody, tenant
boundaries, optional mesh, backups, readiness and rollback. Keep ingress
private and keep field networks unreachable. Never rely on a tag, port
security label, file digest or mesh identity to grant equipment access.

Treat names, topology, exports and diagrams as sensitive. The threat model
includes malformed data, changed maps, untrusted status claims, stale or
contradictory samples, duplicate history, lost receipts, storage loss and
unauthorized users. Keep secrets and active content out of imports. Restrict
filesystem and browser download access, protect backups and host audit,
and monitor refusals and service health. The application cannot secure a
compromised host, detect omitted evidence or revoke copied files. Independent
review of security, regulatory scope, retention and local procedures remains
necessary. No compliance or continuous-availability claim follows.

Retain the original files, checksums and application version. Unknown versions
fail closed. For migration, add an explicit reader, convert a copy and compare
stable identities, quantities, sequence, holds and decisions on both versions.
Roll back the image and use a matching, verified copy if any checks differ.
No workspace database migration accompanies this feature.

~~~sh
python3 -B -S -m unittest discover -s tests -p 'test_hardware*.py' -v
python3 -B -S -m unittest discover -s tests -v
git diff --check
~~~

When local Node, Playwright and a compatible browser are already available,
set `MOG_TEST_BROWSER` to the executable and `MOG_TEST_PYTHON` to Python.
Run `node tests/browser/hardware.cjs --gridcore`. The harness routes browser
requests into private test workspaces without a listener. It checks keyboard
navigation, mobile layout, malformed files, analyst restrictions, history,
inspection, review, configuration changes and a saved energy study.

The implementation uses the Python standard library, SQLite and existing
MOG host and [LF Energy fixture conventions](../tests/test_hardware_codecs.py).
No vendor SDK, generated standards table, proprietary driver, new packaged
dependency or external graphics are included. The examples and simulation
assumptions are invented.
