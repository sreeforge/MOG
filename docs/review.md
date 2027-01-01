# Carry an evidence case between offline readers

The optional [reader](../review/readers.py) reconstructs a study before exposing any facts.
All examples are synthetic. A result, an assertion about its source and a human response
are three separate records. Neither actor labels nor checksums authenticate a person.

Use a new protected output directory. Keep each receipt separately. Check every exit code
and stop on a nonzero exit. The shell example uses fictional Unix times in seconds.

~~~sh
set -eu
umask 077
python3 -B -S -m contingency.continuity > loop.json 2> loop.sha
python3 -B -S -m review open loop --expected "$(cat loop.sha)" --actor one \
  --at 100 --expires 150 < loop.json > v0.json 2> v0.sha
python3 -B -S -m review append propose retain-for-study --head "$(cat v0.sha)" \
  --actor one --at 105 < v0.json > v1.json 2> v1.sha
python3 -B -S -m review append respond challenge --head "$(cat v1.sha)" \
  --actor two --at 110 < v1.json > v2.json 2> v2.sha
python3 -B -S -m review read --head "$(cat v2.sha)" --at 120 < v2.json
python3 -B -S -m review brief --head "$(cat v2.sha)" --at 150 < v2.json
python3 -B -S -m review events --head "$(cat v2.sha)" < v2.json
python3 -B -S -m review lineage --head "$(cat v2.sha)" < v2.json
~~~

At second 150 the assertion is stale. The second reviewer’s challenge and the original
calculation remain inspectable. The expiration applies to a human assertion about a file.
It never extends the freshness of underlying data or clears the original study's holds.

| Input to `open` | Artifact from the same source revision | Independent value for `--expected` |
|---|---|---|
| transfer | A complete `capacity.study.calculate` report | SHA-256 of the complete canonical JSON report |
| outage | Completed or reviewed `contingency` event lines including final newline | Retained transcript head |
| loop | [Continuity report](continuity.md) | Canonical report SHA-256 from stderr |
| shift | Object with settings, source and review | Original `review_sha256` from the agent review |
| energy | Dispatch, economic or meter AC report from the [site planner](energy.md#offline-round-trip) | Canonical report SHA-256 from stderr |

For `open energy`, omit `--at` and `--expires`. The report carries its assessment time and
source declarations. A web case export already includes a review history. Read it with
its retained head. Use `withdraw` with one of the source roles in that case.

A shift record carries settings `profile` and `age_s`, the original full review and either
a source containing a single boolean `alternate` for numeric examples, or a source with
`key` and the decoded LF Energy comparison `event`. Reconciliation goes through
`agents.context.from_event` and `agents.decision.replay`. Preserve architecture-specific
receipts for independent inspection. Example inputs cannot replace an event.
Canonical JSON here means UTF-8 from [lfe.catalog.encode](../lfe/catalog.py), without line break.

## Read and respond

The v1 case commits to the report, model, method, local asset identifiers, assertions and
capture context. References are scoped to that case. A name match across sites creates
no relationship. Each fact includes a unit, a report digest and an ordered object-key
or array-index path. The read-only brief has no prompt interface, network, memory of
previous queries or ability to act. It exposes historical facts even when evidence is
held. Check the current holds **and** the result itself before considering any reuse.

Propose `retain-for-study`, `request-evidence` or `dismiss`. A distinct label can respond
with `agree` or `challenge`. Notes use `assumptions`, `limitations`, `missing-data` or
`independent-check`. Withdrawing a source role (here `withdraw artifact`) closes the open
proposal. A hold at capture or at the current check blocks retention or agreement to retain.
Even if a future-dated source becomes current later, a new case is needed for reuse. The status never becomes
approval. A later assertion needs a new case. A portable file can fork or be replaced.
Require a protected independent head and verify current read rights outside the file.

An export contains the artifact and all annotations. Keep it under the same protection as
the input. The CLI checks a 2 MiB envelope, 24 annotations, time order and the full chain.
Treat failed replay as a hold. Retain the original revision for offline recovery, migrate by
replaying on that revision and explicitly re-submitting reviewed inputs on the newer one.

The event export is an array of individual [CloudEvents 1.0 structured JSON
objects](https://github.com/cloudevents/spec/blob/fc1f6f31f5f011a72183f1bcea20c987cb683ade/cloudevents/formats/cloudevents.json)
with stable content identifiers. It carries no actor, payload or permissions. Correlation
identifiers can still be sensitive. The format is independently implemented using the
Apache-2.0 specification. No broker, directory, SDK or external service is required.

The lineage export implements the [OpenLineage 2-0-2 RunEvent
shape](https://github.com/OpenLineage/OpenLineage/blob/9c9b7b539ee41a101e2b2c0c8f2584efc35c89d7/spec/OpenLineage.json)
from the [Apache-2.0 project](https://github.com/OpenLineage/OpenLineage/blob/9c9b7b539ee41a101e2b2c0c8f2584efc35c89d7/LICENSE).
Each verified capture or annotation is projected as a START and COMPLETE pair at the
record's UTC timestamp. The first pair links model, result and source assertion digests
to the initial revision. Each subsequent pair consumes the previous revision. A
deterministic UUID identifies the pair within a case-specific namespace. These events
describe record creation only. They carry no evidence of solver execution, delivery
to a receiver or independent reviewer identity. Export is local and repeatable.
