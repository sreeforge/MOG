# Three homes, one local rule

The simulator starts with A holding 12 jobs and B and C empty. Each home has 200 modeled joules, a 50 J reserve and a 10 W cap. One tick represents one second. The directed ring goes from A to B to C to A. There is no direct path from A to C.

## Reproduce a tick

1. Read all three homes from a single starting snapshot. Compute each home's job capacity by taking the smaller of its per-tick energy cap and energy above its reserve, rounding down to whole 10 J jobs.
2. Complete as many locally queued jobs as capacity allows. Each costs 10 J.
3. Compare the remaining queues. A home offers half its positive lead over its next neighbor, rounded down and capped at three jobs. Both must allow sharing and the receiver must have had positive capacity at the start of this tick.
4. Apply all transfers together. Received jobs become eligible next tick. Energy never moves between homes.

Transfers can strand one job through rounding. A full reserve can leave a neighbor with no capacity. A stalled queue is an experimental result.

## A neighbor disconnects

Run `python3 mog.py --disconnect 0 1 0 --trace`. During the first tick A finishes one job and sends three to B. Then B disconnects. It finishes those accepted jobs locally while A processes the remaining eight.

| End of tick | A queued | B queued | C queued | Total completed |
|---|---:|---:|---:|---:|
| 0 | 12 | 0 | 0 | 0 |
| 1 | 8 | 3 | 0 | 1 |
| 2 | 7 | 2 | 0 | 3 |
| 4 | 5 | 0 | 0 | 7 |
| 9 | 0 | 0 | 0 | 12 |

This is a global simulation trace. A real A could not infer completion from B's silence. Future peers would need verifiable receipts, a policy for retries and a separate rule for withdrawal of permission.

## Inputs and reports

| Option | Meaning |
|---|---|
| `--jobs N` | Starting queue on A. Default 12. |
| `--watts A B C`, `--energy A B C`, `--reserve A B C` | Per-home power in watts, initial energy and reserve in joules. These and jobs accept integers from 0 to 65,535. A reserve above starting energy leaves zero spendable energy. |
| `--modes A B C` | Each mode is `shared`, `local` or `offline`. The last two block transfers while local work continues. The synthetic scenario defaults to all shared. |
| `--disconnect A B C` | Elapsed ticks from 1 to 1,000 before going offline. Zero disables the event. The local baseline blocks transfers throughout. |
| `--ticks N` | Maximum simulated seconds, 1 to 1,000. Default 120. |
| `--trace`, `--json` | Include queue history from tick zero or print a machine-readable report. Combine both to export the trace. |

The JSON schedules appear in baseline then scenario order. The `sharing` field selects the comparison, while each node's final mode determines participation. Edges show final eligibility and cumulative transfers. A previously active edge may finish offline.

Exit code 0 means both schedules completed. Code 2 means a schedule stalled or reached its tick limit, or the CLI rejected the arguments. Inspect the report for pending work or standard error for argument errors. The separate study uses synthetic integer cases. Its SHA-256 digest only checks repeatability of ordered results. It provides no evidence of peer identity.

## Portable CLI

Run `python3 package.py` from the repository root to write `dist/mog.pyz`. The command replaces any existing file at that path. Run it with `python3 -I dist/mog.pyz` using an existing Python 3.10+ interpreter. The archive bundles the CLI, examples and license. No platform runtime is included.
