# Check loss of supply before evaluating an AC result

Run the synthetic loop on a CPU with the standard library. Use a fresh private output directory.
The CLI emits JSON on stdout and the SHA-256 of canonical JSON (no newline) on stderr.

~~~sh
umask 077
python3 -B -S -m contingency.continuity > screen.json 2> screen.sha256
python3 -B -S -m contingency.continuity --replay "$(cat screen.sha256)" < screen.json
~~~

Retain the receipt separately in a trusted place. A checksum alone proves neither authorship nor
solver execution. Replay requires the original source revision. It rebuilds the model and
recomputes connectivity, all residual checks and classifications without importing a solver.

~~~text
E ─ source 21 ─ 11 ──31── 12    load 41
                │          │
                32         33   positive from 12 toward 13
                │          │
                13 ────────┘    load 42
                │
                34
                │
                14              load 43
~~~

The versioned model records all impedances, source strength, ratings and three site demand
assumptions. Vary load 41 from 1,450 to 2,150 kW at fixed 650 kvar. Keep the other two P,Q
pairs fixed. Each of the three samples has an intact case, four individual line omissions
and one source omission. The report includes component IDs and input hashes for replay.

The connectivity screen only shows a path to the source. Omitting 34 disconnects 240 kW
even when the supplied network shows no overload. Omitting 21 disconnects everything.
Neither case implies zero voltage. Missing voltages are null and there is no solve without a source.

## Optional numerical check

In a qualified, isolated Linux environment with the existing Power Grid Model 1.13.262
and NumPy 2.3.5 pins, use the same command with `--pgm`. The CLI does no installation.
The [electrical adapter](../contingency/native.py) checks input conversion, IDs and
energization. Only the source component enters the balanced Newton–Raphson solution.
Nonconvergence, changed inputs, missing measurements or a failed invariant withhold
the report with a nonzero exit. Retain the original input and inspect failures separately.

For each reported source component the verifier checks constant-power loads, the finite
source voltage drop, terminal current, signed power, complex nodal balance, reconstructed
voltage magnitudes, cycle closure and rating ratios using [fixed absolute
tolerances](../electrical/radial.py). A separate nodal iteration in
[the tests](../tests/test_continuity.py) exercises all 15 supplied cases and both directions
of tie flow. At 1,800 kW, omitting 31 gives about −1,800 kW at the start of 33. Omitting
32 gives about +591.27 kW there. Reversing a sign changes the balance.

This is an invented steady-state example. A residual check is evidence of internal
consistency only. It cannot verify field data, actual equipment limits, solution uniqueness,
protection, dynamics, contingencies outside the fixed set or operational safety. Neither
this example nor the [two-circuit study](contingency.md) authorizes action.
