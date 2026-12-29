# Audited batch study preview

Run the [worker](../batch/worker.py) on a disconnected machine with Python 3.10 or later. It accepts only the built-in day and dusk studies. It reads no site files and issues no equipment commands.

~~~sh
python3 -I -B -S batch/worker.py day
python3 -I -B -S batch/worker.py dusk | python3 -I -B -S batch/worker.py verify dusk
~~~

## Interpret the result

Each study is one invented hour. A 36 kW supply connects to a junction through the inlet. The east branch serves the east load. A spur connects the junction to the south load and its local generator. A final branch connects south to west. Each trial removes one link from the intact case, with all other links unchanged.

| Hour | East, south and west demand in kW | Local supply in kW | Base shortfall in kW |
|---|---|---|---|
| day | 18, 12, 10 | 14 | 0 |
| dusk | 22, 16, 12 | 6 | 8 |

The worker groups connected nodes and subtracts each group's available supply from demand, flooring each deficit at zero. For the day spur omission, south and west lose their external path. They need 22 kW and the model assumes the local generator can supply 14 kW in isolation. That leaves **8 kW of modeled shortfall**. For dusk the same omission gives 22 kW of shortfall, an increase of 14 kW over the base case.

Figures are average active power in kW. The model assumes perfect transfer within each component. It cannot assess current, voltage, transient stability, protection, restoration, individual customer service or safe islanding. It is a screening example with no validated solver or third-party integration.

## Review the run

A successful process emits three newline-delimited JSON records to standard output. The first records acceptance of the fixed case. The second records computation, binds the first event and carries the result digest. The third carries the result. Collect the entire stream separately for each invocation. A run ID is a correlation key. It conveys no identity or access rights.

| Condition | Worker behavior |
|---|---|
| Unknown case or extra arguments | One denial without the submitted text, exit 2 |
| Calculation error | Failure event when the output stream is available, exit 3 |
| Interrupted stream | Discard incomplete records and investigate missing terminal events |
| Verification mismatch | Withhold the result, exit 2 |

The verifier expects the original bytes, including newline delimiters. It recomputes the selected case and checks ordering, time format, references and content. Do not reformat the records or merge unrelated logs into the input. Identical replays can pass again. SHA-256 and local timestamps do not prove identity, origin, trusted time, or durable delivery. A collector needs separate authentication, deduplication, retention, integrity protection, monitoring and recovery tests.

## Review deployment inputs offline

[Profile tooling](../batch/profile.py) prints text and JSON. It has no cluster client. Use independently approved, immutable image references for real reviews. This deliberately invalid registry example only exercises the template.

~~~sh
image=registry.example.invalid/mog/screen@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
python3 -I -B -S batch/profile.py render day "$image" | python3 -I -B -S batch/profile.py check day "$image"
python3 -I -B -S batch/profile.py audit-fragment
~~~

- **Standalone component.** The recipe command takes a separate base image reference. It emits a Dockerfile for a reviewed Linux base with python3. Prepare a clean context containing only worker.py, the project LICENSE and the generated recipe. The image defaults to day and expects no write access, network or device. Verify the interpreter, build context, base provenance, inherited configuration, dependencies and target architectures. No image is distributed or tested here.
- **Kubernetes target.** The rendered list proposes a dedicated namespace, deny-all ingress and egress policy, service account with token mounting disabled and a suspended Job. The worker requests a read-only root, non-root UID, runtime-default seccomp, no added privilege and no capabilities. Its image must already be available to the node. The limits are initial test settings. Use a new approved job identity for subsequent runs.
- **Policy checks.** Check compares a proposed JSON template with the expected case and independently supplied digest reference. It rejects additional fields, resources, mutations and ambiguous JSON keys. It cannot validate cluster admission, image contents, installed policy, API defaults, subsequent changes or traffic isolation. Verify effective authorization, signed images, network enforcement, logging and isolation on the intended platform before any runtime evaluation.
- **Audit integration.** The fragment only proposes metadata rules scoped to the study namespace. An administrator would review rule order and wider coverage in the existing API server or managed provider configuration. Never replace a cluster policy with the fragment. Record workload changes, subjects, API denials, node and container events separately. Correlate them through trusted collector metadata including workload and container identity. Account for sensitive request URIs and log access.

The template provides no cluster installation, compliance certification, tenant boundary or real-grid authority. Keep the study separate from operational technology and any optional inference workload.

## Build and check a local archive

The [archive tool](../batch/offline_image.py) works with an already approved, uncompressed OCI layout tar, a single Linux platform manifest and gzip layers. Resolve the platform manifest digest independently. The image index digest, config digest and platform manifest digest identify different objects. Only supply a trusted base with Python 3.10 or newer at /usr/local/bin/python3. The tool checks sizes and digests, including uncompressed layer digests. It does not validate the base filesystem, interpreter, supplier, vulnerabilities or licenses. Treat archives as trusted build inputs. The packer holds multiple copies in memory and limits input and output tar files to 256 MiB each.

From a trusted source checkout, set BASE to that tar's path and PIN to its platform manifest digest including the sha256 prefix. Use an empty private directory outside the checkout for OUT. No commands below pull images, run containers, use credentials or submit resources.

~~~sh
python3 -I -B -S batch/offline_image.py build "$BASE" "$PIN" "$OUT/screen.tar"
python3 -I -B -S batch/offline_image.py verify "$BASE" "$PIN" "$OUT/screen.tar"
python3 -B -S -m batch.qualification stage "$BASE" "$PIN" "$OUT/screen.tar" "$OUT/plans"
python3 -B -S -m batch.qualification check "$BASE" "$PIN" "$OUT/screen.tar" "$OUT/plans"
~~~

Build creates a new file and adds only the worker and license to the supplied layers. Verify requires the exact locally rebuilt bytes. Rebuild with the same source, Python and compression library. To compare an export saved by an independently approved runtime, use the roundtrip subcommand with the exported tar in place of the original output. It tolerates tar framing, standard directory entries and equivalent outer index serialization. It requires the same set of regular files and byte-identical content objects.

The [qualification checker](../batch/qualification.py) stages both suspended plans in a new directory, each bound to the verified Linux platform digest and architecture. The local image tag is a convenience for archive import. The node runtime must separately resolve the exact localhost/mog-screen digest without a pull. The node store is independent of the host image store. An offline match says nothing about scheduling, execution or enforcement.

## Compare saved Pod evidence

For an already authorized isolated lab, retain a single completed Pod JSON object and the original worker stream separately. Supply independent Job and Pod UIDs from the run record. Keep raw evidence and any credentials outside the project.

~~~sh
python3 -B -S -m batch.qualification compare-pod "$BASE" "$PIN" "$OUT/screen.tar" "$OUT/plans" \
  --case day --job-uid "$JOB_UID" --pod-uid "$POD_UID" --pod "$POD_JSON" --stream "$STREAM"
~~~

The checker compares selected Pod fields with the expected single-container profile, Job ownership, digest identity, zero restarts and a successful containerd termination. It checks the two worker event times against the UTC start and finish seconds, including the full final second, and replays the case. Missing or incompatible records, nonstandard defaults, other runtime ID forms and changed fields can withhold the comparison with exit 2. A suspended plan is the expected input before execution. This tool never resumes a Job or verifies the actual Job lifecycle.

A match can be fabricated or replayed. Overlapping runs, untrusted clocks and mixed evidence require independently authenticated collection. The checker never sets runtime_qualified to true. Verify the collector, effective isolation, access denials, network enforcement, admission, resource pressure, failure recovery and cleanup separately.
