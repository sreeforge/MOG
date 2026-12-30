# Balanced AC benchmark

This synthetic two-bus network is a dedicated integration check for LF Energy's Power Grid Model. The separate [Harbor study](transfer.md) uses transport limits. It does not contain the electrical data required here. Neither model supplies equipment settings, protection studies, authorization or operating advice.

## Run the built-in reference

From a trusted checkout, use Python 3.10 or newer. These commands need only the standard library and open no network connection.

~~~sh
python3 -B -S -m electrical input loaded
python3 -B -S -m electrical reference
python3 -B -S -m unittest discover -s tests -p test_electrical.py -v
~~~

The input command prints a single Power Grid Model JSON dataset. Choose idle or loaded. The reference command prints both inputs, their canonical JSON fingerprints and closed-form results. It always reports native_import_verified as false. Independent offline tests iterate per-phase complex voltage and current and compare them with the closed form. Other tests use deliberately synthetic records to exercise rejection paths.

## Run the optional native check

Power Grid Model 1.13.262 with NumPy 2.3.5 matched the analytic reference for both cases in a Linux ARM64 lab. To repeat the check, use an isolated environment with both reviewed packages already installed. These commands import the optional library at run time. They acquire no packages and start no services.

~~~sh
python3 -B -m electrical native
python3 -B -m unittest electrical.native_test -v
~~~

The native command validates a deliberately broken line endpoint first. It must receive a specific invalid-ID error for line 31 referencing nonexistent node 999. For each intact case it then deserializes the JSON, validates the input for symmetric power flow, checks a serialization round trip, solves with Newton–Raphson, and compares the returned quantities with the analytic reference. Tolerance for the iteration is 1e-10 with at most 30 iterations.

Require exit 0, `status: matched` and `native_import_verified: true` from the native command. The JSON report includes the model revision, inputs, package pins, native output, absolute errors and negative control. A missing dependency or failed check produces a withheld record and exit 2. Reject incomplete output or an abnormal exit.

The four [opt-in tests](../electrical/native_test.py) check the solves, verify input and output fingerprints, and confirm the comparison rejects a 1 V change at the receiving node and offsetting 100 W changes at the line ends that leave total loss unchanged. These tests require the native packages. The ordinary offline suite cannot establish native compatibility. Verify package provenance separately.

## Model and interpretation

The balanced 50 Hz case uses total three-phase complex power, line-to-line voltage and phase current. IDs are stable across both inputs. All connections in the valid cases are closed.

| Component | Meaning |
|---|---|
| Nodes 11, 12 | Both rated 10,000 V |
| Source 21 | Connected at node 11, 1 per unit at zero angle, 500 MVA short-circuit power, R/X = 0.75 |
| Line 31 | Node 11 to node 12, 0.40 + j0.30 ohm per phase, zero shunt, nominal 200 A |
| Load 41 | Node 12, constant complex power. Idle draws zero. Loaded draws 1,800,000 W and 650,000 var. |

The source impedance is 0.12 + j0.16 ohm per phase. Let E be the internal source voltage, Z the sum of the source and line impedances, S the demanded power and V the receiving voltage. In line-to-line units the model satisfies E times conjugate(V) = |V|² + Z times conjugate(S). The reference solves for the high-voltage root and derives line current, terminal power and losses. Source injection is measured at node 11. Line losses exclude the source impedance.

| Calculated reference | Idle | Loaded |
|---|---:|---:|
| Sending voltage (V) | 10,000 | 9,967.511535 |
| Receiving voltage (V) | 10,000 | 9,874.811204 |
| Line current (A) | 0 | 111.892091 |
| Line active loss (W) | 0 | 15,023.807919 |

The checker matches IDs independently of row order, requires energized outputs and compares both line ends. Each terminal's power is positive into the line, so the receiving end has negative active power in the loaded case. Absolute comparison tolerances are 0.0001 V, 0.00001 A, 0.02 W, 0.02 var and 1e-7 per unit. These are reproducibility checks for this small benchmark. They do not set operational limits or imply that equipment can carry load safely.

Only the two fixed inputs are supported. No asymmetry, changing topology, field data, protection, fault calculation, dynamic response or general import service is included.

## Package an electrical worker

Use a reviewed Python base layout and its independently trusted platform manifest digest as described in the [offline packer guide](batch.md#build-and-check-a-local-archive). Set DEST to a new directory outside Git.

~~~sh
python3 -B -S -m electrical.delivery build "$BASE" "$PIN" "$DEST"
python3 -B -S -m electrical.delivery verify "$BASE" "$PIN" "$DEST"
python3 -I -B -S "$DEST/electrical.pyz" reference
~~~

The package contains the electrical modules and project license only. The image defaults to the native check. It also accepts the reference and input arguments above. A plain Python base can run the reference, but the native command must withhold if its dependencies are absent. For a native run the reviewed base must already contain the pinned libraries and required shared objects in the interpreter's standard installation. In isolated mode, the portable launcher exposes the interpreter's own purelib and platlib paths for native checks only. Package construction performs no dependency installation and does not validate a supplier or native runtime.
