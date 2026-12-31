# Build a synthetic LF Energy study

MOG packages one finite operation for each of the [42 directory entries](lfe-projects.md). Pick a single project, combine projects that share a signal, or run the whole selection. Each worker has its own upstream inputs, Linux filesystem and resource budget. A study only contains project identifiers and bounded integers. Keep real customer data, equipment addresses, credentials and operational commands out of this lab.

For example, feed four electricity readings to two independent interval readers. Check that they imply the same energy, convert the one-hour total to a mean load, and run several AC solvers on that load. Add or remove a solver without changing the meter code.

## Start offline

Run from a trusted MOG checkout. The coordinator uses the standard library, including SQLite, with Python 3.10 as its minimum version. Use a [maintained Python release](https://devguide.python.org/versions/) for new installations. Check `python3 --version` before using the examples or commands from the study builder. Use CPython 3.12 for the reproducible image builder. The picker, templates, plans and offline tests need no cluster or runtime.

~~~sh
umask 077
work=$(mktemp -d "$HOME/mog-study.XXXXXXXX")
mog_lfe() { python3 -B -S -m lfe "$@"; }
mog_lfe list --labs
mog_lfe picker --output "$work/builder.html"
mog_lfe template cds-customer-data rtdip cds-power-systems-data sogno arras power-grid-model powsybl > "$work/study.json"
mog_lfe parameters --study "$work/study.json"
mog_lfe connections --study "$work/study.json"
mog_lfe task --study "$work/study.json" power-grid-model
mog_lfe plan --study "$work/study.json" > "$work/plan.json"
~~~

Open `builder.html` locally to browse projects, select a preset, adjust quantities and save a JSON study. The editor needs no server. It cannot execute workloads. To reopen a saved selection, use `picker --study "$work/study.json" --output "$work/another.html"` with a new filename. The CLI checks downloaded JSON before use.

Expand **Kubernetes preview** to see each group’s CPU and memory requests and which earlier projects supply inputs. Change the concurrency limit to see which Jobs can run together. The setting stays separate from the downloaded study. Use the displayed command to reproduce the grouping and pass the same limit when making the bundle.

The [experiment command](#run-several-comparisons-from-one-baseline) reuses one baseline for multiple follow-up runs.

The template sorts the unique project IDs and includes only relevant fields. Edit the numbers within the bounds printed by `parameters`. Use `template --alternate` for a second example. `template all` covers the directory. The two optional service labs have separate checks. Omitting `--study` and naming projects on an execution command selects fixed test vectors. Always compare results against the same selection and input mode.

| Try these project IDs together | What to inspect |
| --- | --- |
| `cds-customer-data rtdip cds-power-systems-data cupid sogno arras power-grid-model powsybl` | Four 15-minute readings, hourly power, AC current, receiving voltage and line losses |
| `compas sogno arras opengridfm trolie` | Nominal voltage, feeder results, electrical losses and independent thermal limits |
| `geisa everest citrineos` | Current at 240 V, OCPP 2.0.1 meter values and [one hour of charging](#add-charging-to-the-metered-hour) |
| `cds-customer-data rtdip urpx` | Hourly energy at the illustrative flat rate of 125 EUR/MWh |
| `rtdip openstef opensynth smart-hems-benchmark` | Readings, flat forecast, temporal fidelity and error |
| `flexmeasures rtc-tools citylearn` | Two optimized schedules and the simulated energy trajectory |
| `rtdip rtc-tools power-grid-model trolie` | [Six-hour AC feeder comparison](#check-a-storage-schedule-on-ac-feeders) with storage |

[See which projects can supply one another](lfe-projects.md#which-projects-can-supply-one-another). `connections` predicts the execution order, producer and consumer fields, and comparable quantities. It runs no upstream code. Local execution feeds a verified value forward only if it exactly matches the independent input derived from the study. A lone consumer gets the derived input. The next publisher of a shared field must agree. Projects with unrelated inputs remain independent. Kubernetes receives a frozen projection per Job. There is no direct Pod-to-Pod data path.

The URPX example validates a linked synthetic plan and one energy price. When an hourly meter total is available, MOG multiplies that total in kWh by the verified price in EUR/MWh and divides by 1,000. The standard 1,800 kWh example yields 225 EUR. This illustration omits demand charges, fixed fees, taxes and tariff eligibility. The storage optimizers use a separate six-hour price series.

## Assemble studies before execution

Choose the source files and repeat `--add` or `--drop` for each change. This example combines two studies that share a reader and replaces one AC solver with another. Review the changes before saving the new selection.

~~~sh
mog_lfe template cds-customer-data rtdip > "$work/readings.json"
mog_lfe template rtdip arras > "$work/feeder.json"
assemble_feeder() {
    mog_lfe assemble --source "$work/readings.json" --source "$work/feeder.json" \
        --drop arras --add powsybl --add trolie --fill alternate "$@"
}
assemble_feeder --review
assemble_feeder > "$work/combined.json"
mog_lfe parameters --study "$work/combined.json"
~~~

Each project runs once. Fields still in use keep their supplied values even if a source project was dropped. Conflicting values for a retained field stop assembly. Resolve the difference in the inputs and review again. File order has no effect. The review lists source digests, shared projects, discarded fields and any `example_fields` filled from the selected example set (standard by default). Check those values before running. The new study carries no results or approvals.

## Acquire once, build offline

Use a new, owner-only directory outside the checkout, with real paths and sufficient free space. Keep the checkout and cache under one trusted owner's control throughout a run. Review the [catalog](../lfe/catalog.json), [input locks](../lfe/locks), [base manifests](../lfe/bases.json), [AMD64 substitutions](../lfe/amd64/inputs.json) and upstream licenses before acquisition or redistribution. `plan` lists the total archive size. Its input size excludes base images and temporary files.

~~~sh
arch=arm64
cache="$work/cache"
mog_lfe fetch --arch "$arch" --study "$work/study.json" --cache "$cache"
mog_lfe audit --arch "$arch" --study "$work/study.json" --cache "$cache"
mog_lfe inventory --arch "$arch" --study "$work/study.json" --cache "$cache" > "$work/inputs.cdx.json"
mog_lfe build --arch "$arch" --study "$work/study.json" --cache "$cache" --output "$work/images"
mog_lfe verify-image --arch "$arch" power-grid-model "$work/images/power-grid-model.tar"
~~~

Only `fetch` requests remote inputs. It uses public HTTPS endpoints and anonymous registry access. Every object has a size and SHA-256 pin. An unavailable or mismatched object blocks the build. Keep verified copies for offline rebuilds. Nothing installs the upstream packages in your host Python. Use `--arch amd64` with its own output directory for x86-64 Linux. A build must match the checked-in archive bytes. If a compressor, platform or dependency changes the bytes, investigate before considering a new pin.

The CycloneDX 1.6 inventory records the build inputs. With `--cache` it also reads package metadata from the verified Debian layers, Debian archives, wheels and Java archives. This is a starting point for license and software review. Nested, statically linked, transitive or externally provisioned components may require further inspection.

## Carry the project notices

Include the pinned project-level license and notice files for this selection. Keep their directory beside the transfer so the expected bundle file set stays unchanged.

~~~sh
mog_lfe fetch --cache "$cache" --arch "$arch" --study "$work/study.json" --with-notices
mog_lfe audit --cache "$cache" --arch "$arch" --study "$work/study.json" --with-notices
mog_lfe notices --cache "$cache" --arch "$arch" --study "$work/study.json" --output "$work/notices"
mog_lfe verify-notices --arch "$arch" --study "$work/study.json" --directory "$work/notices"
~~~

Each notice is copied byte for byte. The index links each file to its source revision and selected workers. The verifier rebuilds the index from the [notice pins](../lfe/notice-lock.json) and checks every file. The selection covers the catalog repositories and secondary repositories supplying direct GitHub files. It excludes separate reviews of third-party packages, base layers, data, nested dependencies and any corresponding source obligations. Use the inventory and applicable terms to review those before distribution. Keep the trusted checkout and the record of that review separate from the media.

## Carry both Linux platforms on one medium

Use `portable` to combine the approved ARM64 and AMD64 images. The [OCI layout](https://github.com/opencontainers/image-spec/blob/main/image-layout.md) contains a named [image index](https://github.com/opencontainers/image-spec/blob/main/image-index.md) per project with two platform manifests. It stores each distinct layer once. A study selects the projects. Its values, receipts, approval policy and keys are excluded.

~~~sh
mog_lfe fetch --arch arm64 --cache "$cache" --study "$work/study.json"
mog_lfe fetch --arch amd64 --cache "$cache" --study "$work/study.json"
media="$work/portable.tar"
mog_lfe portable --cache "$cache" --study "$work/study.json" --output "$media"
mog_lfe verify-portable --archive "$media" --study "$work/study.json"
mog_lfe verify-portable --archive "$media" --study "$work/study.json" \
  --arch arm64 --output "$work/recovered" --only rtdip --only power-grid-model
~~~

Alternatively, replace `--cache` on `portable` with `--arm64 DIR --amd64 DIR` for two directories of previously built images. Verify on receipt with a separately trusted checkout and the original selection. Verification checks both architectures before restoring even a single image. Omit `--only` to restore the full selection into a new directory. The restored tar files must match the individual build pins byte for byte. No worker code runs during verification.

For a shared archive built with `portable all`, keep `all` as the archive selection and use `--only-study` to restore the projects from a smaller study. In the [study builder](#start-offline), expand **Offline images**. Pick a CPU to get the restore command or **Both in one archive** to package a selection. The study can have its own input values. Only the project identities determine which images to restore.

~~~sh
mog_lfe verify-portable all --archive "$work/projects.tar" --arch arm64 \
  --only-study "$work/study.json" --output "$work/recovered-study"
~~~

Use the restored images with `run --images` or [prepare a platform-specific Kubernetes bundle](lfe-kubernetes.md#prepare-a-transfer). A portable image index carries no permission to run. The Kubernetes plans reference platform manifest digests, so the operator must select the target architecture when preparing a bundle.

### Make a smaller archive or combine teams’ selections

A field kit may only need a few projects from a larger archive. You can also combine archives prepared separately, even if they share some projects. Supply the **original** study file for each input, or the word `all` for a directory-wide archive. Use `labs` for the pair of optional service labs. The output selection is independent of the input studies’ values.

~~~sh
mog_lfe template rtdip power-grid-model > "$work/pair.json"
mog_lfe portable --study "$work/pair.json" --from-media all "$work/projects.tar" \
  --output "$work/pair.tar"
mog_lfe verify-portable --study "$work/pair.json" --archive "$work/pair.tar"
~~~

Given a second verified archive containing TROLIE, add that project without either build cache.

~~~sh
mog_lfe portable rtdip power-grid-model trolie \
  --from-media "$work/pair.json" "$work/pair.tar" \
  --from-media "$work/limits.json" "$work/limits.tar" --output "$work/combined.tar"
mog_lfe verify-portable rtdip power-grid-model trolie --archive "$work/combined.tar"
~~~

All inputs are verified against the same release, including unused projects and duplicate copies. The packer restores one image at a time, shares identical layers and rechecks the new archive. Reserve temporary space for the largest single-platform image and space for the new archive. Carry the relevant [notices](#carry-the-project-notices) separately. Recheck approvals for the new selection.

## Execute and compare

On an Apple silicon workstation, use a trusted, already running Apple container service as an unprivileged user. Reserve the temporary MOG tags for this run. The launcher checks the stopped guest configuration and digest, uses a read-only root and temporary scratch space, drops capabilities, disables external networking and removes its own transient resources. Use the [Kubernetes handoff](lfe-kubernetes.md) for Linux cluster execution.

~~~sh
mog_lfe run --engine apple --images "$work/images" --study "$work/study.json" > "$work/records.jsonl"
mog_lfe compare --study "$work/study.json" < "$work/records.jsonl"
mog_lfe report --study "$work/study.json" < "$work/records.jsonl" > "$work/results.md"
~~~

Use `--cache "$cache"` instead of `--images` to build, run and discard one archive at a time. A failed validation or worker withholds the combined output. Check the exit status before using redirected files. Receipts bind the recipe, architecture, result and, for studies, both input digests. Independent checks recompute expected quantities at the worker's reporting precision. A digest alone cannot identify the sender or prove that an execution happened.

### Run locally on Linux

Use an isolated, disposable Linux host with a trusted [rootless Podman installation](https://docs.podman.io/en/v4.3/markdown/podman.1.html), its local OCI runtime, subordinate UID and GID mappings and a private session directory at `/run/user/<uid>`. Run as an ordinary user. The launcher expects a system-owned `/usr/bin/podman`, enabled seccomp and [cgroup v2 delegation](https://docs.kernel.org/admin-guide/cgroup-v2.html#delegation) for CPU, memory and process limits. It checks for a writable, user-owned ancestor with those controllers already enabled. It does not change host delegation.

~~~sh
mog_lfe template --alternate cds-customer-data rtdip > "$work/linux.json"
mog_lfe run --engine podman --images "$work/images" --study "$work/linux.json" > "$work/linux.jsonl"
mog_lfe report --study "$work/linux.json" < "$work/linux.jsonl"
~~~

Supply verified images for the local CPU. If you have the full two-platform archive, replace `--images "$work/images"` with `--portable "$HOME/mog-study/projects.tar" --media-scope all`. The same runtime choice is available for `experiment`, `qualify` and `replay`. Match the CPU to the run when checking saved captures.

Each invocation uses a fresh VFS image store, an empty authentication file and a private runtime directory. Allow space for uncompressed layers and the temporary writable layer. The launcher inspects the configured container before starting it. It requests a read-only root, no external networking, no image pulls, a limited scratch filesystem and a single CPU. It checks exit status and removes its temporary container and image. A failed check withholds the result. Retire the disposable host if cleanup cannot be confirmed.

The Podman smoke test used version 4.3.1 in isolated ARM64 and AMD64 Linux guests. Both ran the two interval readers above from the same portable archive with a non-root user. Other versions may report different inspection fields. Check the selected images and host with your installed runtime. For cluster execution, use the [Kubernetes handoff](lfe-kubernetes.md).

### Swap a meter and a solver

Compare two selections without merging the studies. Use the images and study from the first example. Keep the CDS power systems reader in both. Change the meter from CDS Customer Data to RTDIP and the solver from Arras to PowSyBl.

~~~sh
mog_lfe subset --study "$work/study.json" cds-customer-data cds-power-systems-data arras > "$work/first.json"
mog_lfe subset --study "$work/study.json" rtdip cds-power-systems-data powsybl > "$work/second.json"
for choice in first second
do
    mog_lfe run --engine apple --images "$work/images" --study "$work/$choice.json" > "$work/$choice.jsonl" || break
done
mog_lfe changes --before "$work/first.json" "$work/first.jsonl" \
  --after "$work/second.json" "$work/second.jsonl" --format markdown
~~~

Both sets of receipts must pass against their own studies. For the standard example the meter that supplies the CDS power systems reader changes. Its energy input stays at 1,800 kWh, and the two feeder results agree at the reported precision. Change the readings in the second study and rerun it to compare other loads. A change to the four readings can leave the one-hour total unchanged.

The default JSON keeps both study and comparison digests, every original receipt digest, the CPU architectures, signal values and their providers. `retained` separates changes in a worker’s effective inputs, the sources of those inputs and its full result. `derived` omits an unavailable quantity on that side, so a missing measurement cannot be mistaken for zero. Projects with no common signal are shown separately. The comparison neither establishes that one change caused another nor substitutes for a [platform check](#compare-platforms) or signed handoff.

### Execute from portable media

For a single file created with `portable --study`, choose the same projects when running. The coordinator checks every blob on both platforms before starting a runtime. It restores and verifies one local image in a private temporary directory, then removes the directory as it moves to the next worker. The original medium can stay read-only. Reserve temporary space for the largest restored image plus the runtime’s storage and scratch space.

~~~sh
mog_lfe run --engine apple --portable "$media" --study "$work/study.json" > "$work/direct.jsonl"
mog_lfe compare --study "$work/study.json" < "$work/direct.jsonl"
~~~

For a directory-wide archive built with `portable all`, use `--media-scope all`. Keep the selection of workers in the study.

~~~sh
mog_lfe run --engine apple --portable "$work/projects.tar" --media-scope all \
  --study "$work/study.json" > "$work/selected.jsonl"
~~~

The default `selection` scope expects exactly the original selection, including when using `--only` or `--resume`. The `labs` scope expects the two service labs together. The same source options work for `qualify` and `replay`. Scopes are explicit so a different archive cannot silently replace the intended one.

### Compare platforms

To compare two separate captures, run `mog_lfe parity --study "$work/study.json" --arm64 "$work/arm.jsonl" --amd64 "$work/x86.jsonl"`. The verifier checks the architecture and expected recipe of every receipt, then compares the reported results. A match applies only to those operations, inputs and precisions. For signed Kubernetes runs of the same study, [verify both exports](lfe-kubernetes.md#compare-two-signed-platform-runs) with the same command and one proof per platform.

## Exchange synthetic samples

Use a verified run to supply inputs to another team. This example exports four quarter-hour readings from the [first study](#start-offline) in RTDIP’s AMI usage format. Give the receiving study different line properties. Only the readings change when the receiving team imports the sample.

~~~sh
mog_lfe export-sample rtdip-usage --study "$work/study.json" < "$work/records.jsonl" > "$work/readings.json"
mog_lfe template --alternate cds-customer-data sogno power-grid-model > "$work/target.json"
mog_lfe import-sample rtdip-usage --study "$work/target.json" < "$work/readings.json" > "$work/updated.json"
mog_lfe run --engine apple --cache "$cache" --study "$work/updated.json" > "$work/updated.jsonl"
mog_lfe export-sample power-grid-model --study "$work/updated.json" < "$work/updated.jsonl" > "$work/feeder.json"
~~~

The new study keeps the second study’s 11 kV feeder. Its mean active load comes from the first study’s four readings, totaling 1,800 kWh. The last command emits the JSON input to the Power Grid Model solver. Keep the original receipts separately.

| Sample | Required source | Exact profile and receiving fields |
| --- | --- | --- |
| `cds-usage` | CDS Customer Data | One usage segment with four net electricity readings in kWh, copied to `readings_kwh` |
| `rtdip-usage` | RTDIP | An array of four AMI `Usage` records, with `Value` in kWh by agreement and timestamps in UTC seconds, copied to `readings_kwh` |
| `cds-demand` | CDS Power Systems Data | One hourly PSR demand in MWh, export only |
| `power-grid-model` | Power Grid Model | The two-bus solver input with the mean active load, export only |
| `geisa` | GEISA | One instantaneous Phase A record at 240 V with consistent current and active power, copied to `charge_ma` |
| `ocpp-meter-values` | EVerest or CitrineOS | One OCPP 2.0.1 MeterValues request body in watts. Reconstruct `charge_ma` at 240 V and unity power factor |
| `battery-trace` | Battery Data Alliance | Three JSON rows with Battery Data Format column names, converted to `sample_seconds`, `cell_mv` and `cell_ma` |
| `trolie-limits` | TROLIE | An array of five individual limit objects. Copy `limit_a`, `active_limit_kw` and `reactive_limit_kvar` and check the fixed voltage bounds |

Export requires a complete matching set of receipts for the source study. The coordinator reconstructs the selected JSON example from the verified inputs and results. The arrays above group individual records for this exercise. They are separate from upstream service or transport envelopes. The hourly formats cannot recover the distribution of four readings.

Import needs a study that uses all the receiving fields. It accepts only the synthetic profile shown by the exporter, including fixed identifiers, dates, units, record order and timing. Extra fields, mismatched quantities and conversions requiring rounding are refused. The output is a proposed study with no inherited approvals. Check it before use. Never send these examples to equipment, a broker or a market service.

## Split a study and resume

Keep the **same complete study file** on every machine. Use `--only` once per selected worker to run a subset independently with frozen inputs. The output consists of individual observations bound to the full study. No aggregate result is issued for a partial selection. In this example the second invocation needs images for the remaining projects only.

~~~sh
mog_lfe run --engine apple --study "$work/study.json" --images "$work/images" \
  --only cds-customer-data --only rtdip > "$work/meter.jsonl"
mog_lfe run --engine apple --study "$work/study.json" --images "$work/images" \
  --resume "$work/meter.jsonl" > "$work/completed.jsonl"
mog_lfe compare --study "$work/study.json" < "$work/completed.jsonl"
~~~

Resume requires a nonempty, incomplete set. It checks every supplied observation before starting a worker. It then checks the full sequence in dependency order and includes the saved rows in its output. Keep the input file separate from the destination. If you have all the observations from independent runs already, concatenate them in any order and use `compare` directly. Duplicate rows, another study or a result outside the reference checks cause refusal.

A saved observation is an input provided by the caller. Protect its source and custody independently. The local comparison can include different CPU architectures. A Kubernetes handoff, a single-platform qualification and each side of a parity comparison require one selected architecture.

## Combine studies that already ran

If separate teams started with different study files, supply each original file with its complete observations. By default the verifier refuses project lists that overlap. Shared inputs must agree exactly, even when two different time series have the same total. For example, combine the seven-project study above with an independent storage study.

~~~sh
mog_lfe template flexmeasures rtc-tools citylearn > "$work/storage.json"
mog_lfe fetch --cache "$cache" --study "$work/storage.json"
mog_lfe run --engine apple --study "$work/storage.json" --cache "$cache" > "$work/storage.jsonl"
combine_studies() {
  mog_lfe combine --input "$work/study.json" "$work/records.jsonl" \
    --input "$work/storage.json" "$work/storage.jsonl" --format "$1"
}
combine_studies markdown > "$work/together.md"
combine_studies json > "$work/combination.json"
combine_studies study > "$work/proposed.json"
~~~

The coordinator verifies each original selection, compares the projected values and checks shared signals across selections. The JSON comparison retains the original study, comparison and receipt digests. The combined study is a proposal. Its task hashes differ from the original studies. Run the proposal separately to obtain a new set of receipts or a signed Kubernetes collection. Never relabel the old receipts.

If one approved selection needs to run on separate clusters, split it before packaging. Each subset gets only the assumptions it needs and has its own study digest. Use a separate [Kubernetes handoff](lfe-kubernetes.md) per subset. For the seven-project study at the top of this guide, divide the meter and feeder calculations as follows.

~~~sh
mog_lfe subset cds-customer-data rtdip cds-power-systems-data --study "$work/study.json" > "$work/readers.json"
mog_lfe subset sogno arras power-grid-model powsybl --study "$work/study.json" > "$work/solvers.json"
~~~

After validating both collections independently, require the precise original study with `--expect`. Provide the complete result files from those two handoffs. This check refuses omitted projects, additions and changes to the approved assumptions.

~~~sh
mog_lfe combine --expect "$work/study.json" --format markdown \
  --input "$work/readers.json" "$work/readers.jsonl" \
  --input "$work/solvers.json" "$work/solvers.jsonl"
~~~

To require signed evidence for every source without transferring raw cluster snapshots, see [signed exports and subset verification](lfe-kubernetes.md#verify-a-result-without-transferring-raw-cluster-metadata). An ordinary `combine` without `--proof` only checks consistency.

### Reuse a project across studies

Two teams can use the same meter reader. For example, combine the seven-project feeder study above with a forecast study that also uses RTDIP.

~~~sh
mog_lfe template rtdip openstef opensynth smart-hems-benchmark > "$work/forecast.json"
mog_lfe fetch --cache "$cache" --study "$work/forecast.json"
mog_lfe run --engine apple --study "$work/forecast.json" --cache "$cache" > "$work/forecast.jsonl"
mog_lfe combine --shared rtdip --format markdown \
  --input "$work/study.json" "$work/records.jsonl" \
  --input "$work/forecast.json" "$work/forecast.jsonl"
~~~

Repeat `--shared PROJECT` once for each shared identifier. The list must match the overlap exactly. Each input must be a distinct study with a complete, independently checked set of observations. The task inputs and results of every shared project must match at the published precision. A shared value contributes once to totals. Supplying the same study twice is an error. Use `parity` to compare identical studies on two architectures.

With shared projects, the JSON report uses `mog.lfe-combination/v2`. It records all contributing platforms per project and retains each source's original platform and receipt digest. Use `--expect` for a fixed parent, and one `--proof` per source for signed handoffs.

## Size a transfer before copying it

The `partition` command splits a parent study into disjoint studies for separate [Kubernetes handoffs](lfe-kubernetes.md). It verifies the individual image files and sizes each `images.tar` using the pinned platform manifests, shared layers, registry references and archive padding. For the seven-project example above, restrict each selection to at most three Jobs and its image archive to 1,024 MiB.

~~~sh
registry=registry.invalid/mog
mog_lfe partition --study "$work/study.json" --arch "$arch" --registry "$registry" \
  --images "$work/images" --max-mib 1024 --max-import-mib 3072 --max-jobs 3 --output "$work/parts"
mog_lfe bundle --study "$work/parts/study-01.json" --arch "$arch" --registry "$registry" \
  --images "$work/images" --output "$work/transfer-01"
mog_lfe verify-bundle --study "$work/parts/study-01.json" --arch "$arch" \
  --registry "$registry" --directory "$work/transfer-01"
~~~

To size and bundle directly from a full [project archive](#carry-both-linux-platforms-on-one-medium), replace `--images "$work/images"` on both commands with `--portable "$work/projects.tar" --media-scope all`. If a portable archive contains just the parent study, keep that study as the list of expected projects. The default archive scope always matches the exact command selection. For a smaller selection, pass `--media-study` with the original study and `--study` with the new one. The original file establishes membership only. The current study supplies all execution inputs.

~~~sh
mog_lfe partition --study "$work/study.json" --arch "$arch" --registry "$registry" \
  --portable "$media" --max-mib 1024 --max-import-mib 3072 --max-jobs 3 --output "$work/split"
mog_lfe bundle --study "$work/split/study-01.json" --arch "$arch" --registry "$registry" \
  --portable "$media" --media-study "$work/study.json" --output "$work/first-bundle"
mog_lfe verify-bundle --study "$work/split/study-01.json" --arch "$arch" \
  --registry "$registry" --directory "$work/first-bundle"
~~~

The same `--media-study` option works with `run` and `qualify`. MOG verifies all listed projects on both platforms even if only one worker is requested.

The optional `--max-import-mib` adds a second limit. It streams each unique gzip layer through a decoder, then adds the uncompressed layer tar bytes to the transfer archive size. A layer shared by images within one bundle counts once. The calculation never unpacks files to disk. A runtime may need additional space for temporary copies, bookkeeping and writable snapshots. This estimate does not check free space on the destination.

Check `partition.json` for each proposed study, its input digest and its image archive size. Leave additional space for the JSON files, filesystem overhead and staging. A single image that will not fit stops planning. The algorithm starts with the largest images and favors groups that reuse layers. It is deterministic and can produce more groups than the theoretical minimum. Changing the registry or platform requires sizing again.

Repeat the handoff and its independent reviews for every generated study. Job count limits how many Jobs a bundle contains. The serial release policy still runs one at a time. Check [eligible nodes](lfe-kubernetes.md#review-the-eligible-nodes) separately. After two or more transfers, use `combine --expect` with the original parent study and one input per part.

## Exercise the input bounds

Use `template --edge low` and `template --edge high` with the same selection to run two additional studies. They keep the vocabulary, units and checks of a standard study. The examples approach the scalar bounds while preserving constraints such as distinct prices, ordered peaks, variable readings and a single-day flexibility window. A project receives the same parameters on its own or in the full selection. These two examples do not establish operating limits or cover all interactions.

~~~sh
for edge in low high; do
  mog_lfe template --edge "$edge" rtdip power-grid-model > "$work/$edge.json"
  mog_lfe run --engine apple --cache "$cache" --study "$work/$edge.json" > "$work/$edge.jsonl" || exit 1
done
mog_lfe changes --before "$work/low.json" "$work/low.jsonl" \
  --after "$work/high.json" "$work/high.jsonl" --format markdown
~~~

## Repeat the acceptance suite

Run the fixed check twice in separate guests, followed by the standard and alternate studies. The complete capture contains receipts, case comparisons and manifest digests. It is written only if every check succeeds. On a private workstation with the images built above, use the same seven identifiers.

~~~sh
mog_lfe qualify --engine apple --images "$work/images" cds-customer-data rtdip cds-power-systems-data sogno arras power-grid-model powsybl > "$work/checks.json"
mog_lfe verify-qualification --arch arm64 cds-customer-data rtdip cds-power-systems-data sogno arras power-grid-model powsybl < "$work/checks.json"
~~~

For all directory projects plus both fixed labs, fetch the directory with `all`, then fetch `data-services hyphae-apis` into the same cache. Use `qualify --engine apple --cache "$cache" --labs all`. This runs 172 separate worker invocations. Check the file with `verify-qualification --arch arm64 --labs all`. Add `--other` and a complete opposite-architecture capture to check reported values case by case. The offline checker verifies consistency and selection. Execution provenance and the independence of the two trials remain the collector's responsibility.

## Run several comparisons from one baseline

Use `experiment` for a local study that needs follow-up runs. It runs the baseline once, then runs only the workers needed for each new case. Every comparison starts from the original baseline. Adding charging and storage to one command keeps their effects separate.

| Option | Additional cases | Required baseline projects |
| --- | --- | --- |
| `--quarters` | Four constant-load AC runs, one for each 15-minute reading | A meter and an AC solver |
| `--with-cdf` | One empirical distribution of the four rounded currents | `--quarters`, TROLIE and covXtreme |
| `--sessions 120` | An hour with 120 extra charging sessions | A meter, an AC solver and CitrineOS |
| `--feeders 10` | Six hours of scheduled storage on ten identical feeders | A meter, an AC solver and FlexMeasures or RTC-Tools |

Use CDS Customer Data or RTDIP for the meter. Choose any of Arras, Power Grid Model, PowSyBl and SOGNO as solvers. With multiple solvers MOG checks agreement. The [interval](#check-what-the-hourly-mean-misses), [charging](#add-charging-to-the-metered-hour) and [storage](#check-a-storage-schedule-on-ac-feeders) sections below give the assumptions and limits. A failed step withholds the complete capture.

~~~sh
baseline="$work/baseline.json"
capture="$work/experiment.json"
mog_lfe template rtdip power-grid-model trolie citrineos flexmeasures rtc-tools > "$baseline"
mog_lfe fetch --cache "$cache" --study "$baseline"
mog_feeder_trial() {
  local action=$1
  shift
  mog_lfe "$action" --study "$baseline" --quarters --sessions 120 --feeders 10 "$@"
}
mog_feeder_trial experiment --engine apple --cache "$cache" > "$capture"
mog_feeder_trial verify-experiment --arch arm64 --format markdown < "$capture"
mog_feeder_trial verify-experiment --arch arm64 --format svg < "$capture" > "$work/feeder.svg"
~~~

Open `feeder.svg` offline to compare currents on one zero-based scale. Each group changes only one aspect of the baseline. The dashed line marks the example current limit from TROLIE when it lies within the plot. A negative margin shows how far the load exceeds it. Without TROLIE, the last column shows line loss in watts.

`experiment` also accepts `--images` or [portable media](#carry-both-linux-platforms-on-one-medium). To include the distribution, add `covxtreme` to the template, set four distinct readings such as `[300,370,620,510]` in the baseline and add `--with-cdf` to the options for both commands. The additional case uses currents from the four AC calculations. Its inputs are independent of the example peaks in the baseline.

The reviewer supplies the expected baseline, CPU and same options. Verification requires no engine. It rechecks every original receipt and reconstructs all derived studies, comparisons and the overall digest. These local captures are unsigned. Use the [signed cluster procedure](lfe-kubernetes.md) when separate approval and evidence of origin are required.

Get the case names from the JSON review. They include `baseline`, `quarter-1` through `quarter-4`, `distribution`, `charging` and `hour-1` through `hour-6` when selected. To inspect an individual case or use its study for a separate Kubernetes handoff, extract it after checking the complete capture.

~~~sh
mog_feeder_trial verify-experiment --arch arm64 < "$capture" > "$work/review.json"
mog_feeder_trial verify-experiment --arch arm64 --case hour-2 --format study < "$capture" > "$work/second-hour.json"
mog_feeder_trial verify-experiment --arch arm64 --case hour-2 --format records < "$capture" > "$work/second-hour.jsonl"
mog_lfe report --study "$work/second-hour.json" < "$work/second-hour.jsonl"
~~~

## Check what the hourly mean misses

Start with one meter reader (`rtdip` or `cds-customer-data`) and any of `arras`, `power-grid-model`, `powsybl` or `sogno`. Add `trolie` for a current limit. This example changes the timing of consumption while keeping total energy at 1,800 kWh. It uses Bash and the acquisition and execution environments above.

~~~sh
mog_lfe template cds-customer-data rtdip sogno arras power-grid-model powsybl trolie > "$work/default.json"
python3 -I -B -S - "$work/default.json" > "$work/hour.json" <<'PYTHON'
import json, sys
with open(sys.argv[1], encoding="utf-8") as src:
    case = json.load(src)
case["parameters"]["readings_kwh"] = [240, 320, 790, 450]
print(json.dumps(case))
PYTHON
mog_lfe fetch --cache "$cache" --study "$work/hour.json"
mog_lfe run --engine apple --cache "$cache" --study "$work/hour.json" > "$work/hour.jsonl"
interval_case() { mog_lfe intervals --study "$work/hour.json" "$@" < "$work/hour.jsonl"; }
for slot in 1 2 3 4; do
  interval_case --slot "$slot" > "$work/q$slot.json"
  mog_lfe run --engine apple --cache "$cache" --study "$work/q$slot.json" > "$work/q$slot.jsonl"
done
interval_result() { interval_case --quarters "$work/q1.jsonl" "$work/q2.jsonl" "$work/q3.jsonl" "$work/q4.jsonl" "$@"; }
interval_result --format markdown
~~~

Each interval study repeats one verified reading four times to express the same **power** through the one-hour solver interface. A 790 kWh quarter-hour represents a 3,160 kW mean load. Reactive load stays fixed. Weight each resulting line loss by 0.25 hours. Equal readings can use the same checked solver case, but they still contribute once per interval. The hourly mean gives 111.892 A and the third interval gives 190.041 A. Only the third interval exceeds 120 A. These are steady-state estimates. Shorter peaks, protection behavior and thermal dynamics are outside this comparison.

For an optional empirical distribution, send the four interval currents to covXtreme. Rounding each published current up to whole amperes preserves the comparison with an integer limit. The covXtreme example requires four distinct integer samples. If they coincide, keep the four-interval report and omit this step.

~~~sh
interval_result --format covxtreme-study > "$work/cdf.json"
mog_lfe fetch --cache "$cache" --study "$work/cdf.json"
mog_lfe run --engine apple --cache "$cache" --study "$work/cdf.json" > "$work/cdf.jsonl"
interval_result --cdf "$work/cdf.jsonl" --format markdown
~~~

The distribution check should put 75% of these four samples at or below the example limit. This fraction describes the supplied intervals only. It does not estimate future risk.

## Compare charging with a flexibility window

This check needs Shapeshifter and at least one power measurement from GEISA, CitrineOS or EVerest. Add Hyphae for an APIS energy balance, URPX for a price, OperatorFabric for reminder timing and OpenLEADR for a separate cancellation. The example assumes the selected inputs are in the cache.

~~~sh
mog_lfe template --alternate shapeshifter geisa citrineos hyphae urpx operatorfabric openleadr > "$work/window.json"
mog_lfe run --engine apple --cache "$cache" --study "$work/window.json" > "$work/window.jsonl"
mog_lfe flexibility --study "$work/window.json" < "$work/window.jsonl"
~~~

For this example, the meters agree on 1,500 W. Holding that magnitude across six 15-minute periods would add 2,250 Wh. The request spans 1,000 to 3,000 W. The APIS trace has the same duration. On a duration-only comparison, adding that energy to 1,050 Wh of demand and subtracting 1,425 Wh of PV leaves 1,875 Wh before any storage response. At the flat rate of €125/MWh the additional charge alone costs €0.28125. The OperatorFabric reminder expires before the end of a window of that length.

Remove `--alternate` and repeat the three commands to compare a shorter request with a longer APIS trace. MOG omits the combined energy figure when durations differ. It never rescales a trace.

This is a magnitude and duration comparison. The examples have independent clocks and participants. The report does not infer that a meter supplies a requested direction of flexibility, that a specific asset can respond, or that a transaction took place. The OpenLEADR test event is cancelled, the response is an opt-out and the acknowledgement counts as zero qualifying events. There is no dispatch or settlement.

## Add charging to the metered hour

Model one hour of additional charging without counting it twice. The original readings must exclude the added sessions. CitrineOS measures the difference between two OCPP registers for a single constant-power session. Include GEISA and EVerest to check the same active power and OCPP measurement. Include a CDS customer meter or RTDIP and at least one of the four feeder solvers. TROLIE adds a current limit. URPX adds a flat energy price.

~~~sh
mog_lfe template geisa everest citrineos cds-customer-data rtdip cds-power-systems-data \
  sogno arras power-grid-model powsybl trolie urpx > "$work/before.json"
mog_lfe fetch --cache "$cache" --study "$work/before.json"
mog_lfe run --engine apple --cache "$cache" --study "$work/before.json" > "$work/before.jsonl"
charging_case() {
  mog_lfe charging --study "$work/before.json" --sessions 120 "$@" < "$work/before.jsonl"
}
charging_case --plan > "$work/with-charging.json"
mog_lfe run --engine apple --cache "$cache" --study "$work/with-charging.json" > "$work/with-charging.jsonl"
charging_case --after "$work/with-charging.jsonl" --format markdown
~~~

The second study retains the selected meter readers, supported feeder calculations, rate and limit. It has a new digest. The comparison rechecks both sets of observations against their respective inputs. Either run can use an independently reviewed Kubernetes transfer.

The example spreads 120 simultaneous sessions evenly across three phases. At 1,800 W per session that adds 54 kWh to each quarter, or 216 kWh over the hour. The flat rate adds 27 EUR for metered energy alone. The modeled current rises from 111.892 A to 123.990 A, above the synthetic 120 A limit. This comparison uses hourly mean loads, fixed reactive power, unity power factor for charging and ideal voltage conversion. It cannot establish actual network capacity or short-term peaks.

Use a positive multiple of three sessions. The additional energy per quarter must be a whole number of kWh and the new readings must stay within the meter range. A fractional or out-of-range input is refused without rounding or clipping. No charging command is sent.

## Check a storage schedule on AC feeders

The **Storage on AC feeders** preset combines two quarter-hour meters, two optimizers, a CityLearn replay, four AC solvers and an illustrative TROLIE current limit. At minimum select one meter (`cds-customer-data` or `rtdip`), one optimizer (`flexmeasures` or `rtc-tools`) and one solver (`arras`, `power-grid-model`, `powsybl` or `sogno`). Use the same selection for the baseline study and its image build.

~~~sh
base="$work/storage.json"
mog_lfe template cds-customer-data rtdip flexmeasures rtc-tools citylearn \
  arras sogno power-grid-model powsybl trolie > "$base"
mog_lfe fetch --study "$base" --cache "$cache"
mog_lfe build --study "$base" --cache "$cache" --output "$work/storage-images"
run_flow() { mog_lfe run --engine apple --images "$work/storage-images" --study "$1"; }
run_flow "$base" > "$work/storage.jsonl"
storage_case() { mog_lfe storage-flow --study "$base" --feeders 10 "$@" < "$work/storage.jsonl"; }
for hour in 1 2 3 4 5 6; do
  storage_case --hour "$hour" > "$work/h$hour.json"
  run_flow "$work/h$hour.json" > "$work/h$hour.jsonl"
done
storage_case --hours "$work/h1.jsonl" "$work/h2.jsonl" "$work/h3.jsonl" \
  "$work/h4.jsonl" "$work/h5.jsonl" "$work/h6.jsonl" --format markdown
~~~

The example repeats one metered hour on ten identical balanced feeders for six hours. At each hour the storage fleet shares its scheduled active power equally across the ten receiving ends. Positive power adds demand. Reactive demand stays fixed. Each of the four readings changes by the allocated kW divided by four. The checker rejects fractional kWh, export and readings outside the meter range. Each hourly study contains only the selected AC solvers.

The comparison checks all six sets of receipts against their projected inputs, the storage energy balance and the optimizer's net cost. It prices the change in line losses separately using the same hourly EUR/MWh prices. Power flows and current margins are per feeder. Cost and energy changes cover the fleet. Lossless storage can move an equal quantity of energy from one hour to another while raising line losses or exceeding a current limit. The hourly solutions cannot resolve [quarter-hour peaks](#check-what-the-hourly-mean-misses), establish feasibility of a real schedule or authorize dispatch.

## Check a storage schedule against Harbor

~~~sh
mog_lfe template flexmeasures rtc-tools citylearn > "$work/storage.json"
mog_lfe fetch --cache "$cache" --study "$work/storage.json"
mog_lfe run --engine apple --cache "$cache" --study "$work/storage.json" > "$work/storage.jsonl"
mog_lfe report --study "$work/storage.json" < "$work/storage.jsonl" > "$work/storage.md"
mog_lfe harbor --study "$work/storage.json" < "$work/storage.jsonl" > "$work/harbor.json"
~~~

The standard case starts and ends at 6,000 kWh with a 4,000 kWh reserve. A positive value charges the battery. Two optimizers can agree on a net cost of −€1,280 and still select an hour with a 3,000 kW minimum shortfall in the [Harbor headroom case](transfer.md). The transfer screen fixes each scheduled exchange, removes the optional battery source to avoid double counting, and repeats the other assumptions for six hours. It does not reoptimize the schedule or certify grid feasibility. Pass `--transfer` to check one saved, reproducible MOG transfer report with the same reserve.

## Record and replay a comparison

For signed Kubernetes results, [record a verified comparison](lfe-kubernetes.md#record-a-verified-comparison) during signature verification. For a local run, use the example below.

The SQLite outbox keeps the verified comparison, study and receipts together. Reordering receipts or retrying a write leaves a single event. `replay` copies that event to the disconnected data-services guest through standard input. It accepts directory projects only. The guest checks the event again before starting PostgreSQL and Apache Kafka.

~~~sh
db="$work/studies.sqlite3"
mog_lfe enqueue --database "$db" --study "$work/study.json" < "$work/records.jsonl" > "$work/event.json"
mog_lfe pending --database "$db"
event=$(python3 -I -B -S -c 'import json,sys; print(json.load(sys.stdin)["event_id"])' < "$work/event.json")
mog_lfe fetch --cache "$cache" data-services
mog_lfe replay --engine apple --cache "$cache" --database "$db" --event "$event"
~~~

Inside the guest, separate SQLite and PostgreSQL outboxes publish the same event to a single loopback-only Kafka broker. Each consumer validates both deliveries, records one inbox entry and commits offsets only after the SQL transaction. The test reopens SQLite, restarts PostgreSQL and checks the stored bytes. The disposable broker uses one replica. This tests at-least-once delivery and duplicate suppression. Replaying locally leaves the source outbox pending.

If a replay returns `service-step-timeout`, the guest reported a subprocess timeout. The report does not identify the subprocess. The separate `runtime-timeout` and `podman-timeout` codes mean the host launcher exceeded a deadline. All three withhold the result. Keep the original event and check resource pressure before another attempt.

For the fixed meter and database integration test, run `mog_lfe run --engine apple --cache "$cache" data-services`. For the [Java APIS service test](native-exchange.md#java-apis-inventory-services), fetch and run `hyphae-apis` by name. Both service labs require a disconnected guest. Their temporary databases, sockets and broker logs disappear with the guest.

For a study with CDS Customer Data or RTDIP, [reconcile a synthetic market hour](markets.md) from the saved event or the original records. This check uses the local coordinator without starting the data-services guest.

### Query project results

Use `measurements` to read stored results without starting any workers. The reader checks the entire event, asks SQLite to extract its per-project results, and compares every extracted value with the verified receipts before applying filters.

~~~sh
mog_lfe measurements --database "$db" --event "$event" > "$work/measurements.json"
mog_lfe measurements --database "$db" --event "$event" --project rtdip \
  --pointer /readings_kwh --format csv > "$work/readings.csv"
~~~

The second example uses an event containing RTDIP. Pointers are relative to each project's `result` object. An exact pointer selects one field or all its descendants. For example, `/readings_kwh/0` selects the first quarter-hour. Missing selections fail. The reader uses JSON Pointer escaping, with `~0` for a tilde and `~1` for a slash.

Each row identifies the project, architecture, receipt digest, field, value type and value. CSV includes the event ID on every row and uses JSON in the `value_json` column, so a reader can distinguish booleans, numbers, strings, nulls and empty collections. Read that column as text before decoding JSON. Keep the source event and its study for units, input assumptions and verification. An extracted table is a derived view and cannot replace the receipts.

The service lab runs the same extraction using SQLite's `json_each` and PostgreSQL's `json_array_elements`. After broker delivery, PostgreSQL restart and SQLite reopen it compares all fields from the consumer inboxes with the original event. Querying leaves the source outbox untouched.

Review the [control boundaries](lfe-controls.md) before sharing artifacts. The package has no live dispatch path, equipment adapter, cluster credential or production authorization.

## Maintain a project integration

Start with one observable operation and an invented example that another contributor can reproduce. For an existing integration, follow its row in the [project matrix](lfe-projects.md) from the pinned upstream revision to the adapter. For a new entry, keep the project identifier stable across the catalog, input lock, worker and user interface.

1. Record a specific source revision, scope, resource bounds and execution deadline in the [catalog](../lfe/catalog.json). Verify upstream downloads independently before recording hashes, exact sizes, extraction paths and any architecture-specific substitutions. Review the license and notices, including dependencies. A project that publishes a specification needs a reader or validator with an explicit scope.
2. Limit worker code to the operation in [checks](../lfe/checks) and its declared dependencies. Account for every extra file in the lock. Define bounded integer inputs in [parameters](../lfe/parameters.py), a repeatable fixed case in [expected.json](../lfe/expected.json) and an independent check in [reference](../lfe/reference.py). Include missing, invalid, alternate and boundary cases. Keep local services in the separate loopback labs.
3. Define the meaning, units, interval and precision of each shared value before adding a [route](../lfe/routing.py) or [comparison](../lfe/compose.py). Test the project alone, with each provider and without the provider. Add a picker description, a report measurement and a matrix entry. Update tests for the complete directory and review the data-services lab’s own lock.
4. Check which recipes need attention. The following commands work without the dependencies or a container runtime.

~~~sh
for cpu in arm64 amd64
do
    mog_lfe review-build all --arch "$cpu"
    mog_lfe review-build hyphae-apis data-services --arch "$cpu"
done
~~~

A recipe can be `current`, `changed` or `missing`. Its fingerprint includes the project row, selected lock, worker sources and base identity. Shared source edits can affect multiple images. Builder code and compression libraries can also change the archive bytes without changing the recipe. To measure those bytes, use CPython 3.12 and a separately prepared [cache](#acquire-once-build-offline).

~~~sh
mog_lfe review-build --arch arm64 --cache "$cache" rtdip > "$work/rtdip-review.json"
~~~

With a cache the builder checks the inputs, measures one temporary OCI archive at a time and discards it. Inspect `matches_pin` for **every** project. A completed review can report differences. The command never updates the platform files, starts a runtime or approves a draft. The normal build and run commands still require a matching pin.

For a proposed release, compare independent builds of the exact source and all affected images on both platforms. Investigate any difference. Only after reviewing the candidate, use the candidate entries in a separate evaluation checkout’s [ARM64](../lfe/images.json) and [AMD64](../lfe/amd64/images.json) pin files. Keep the existing release intact. Run `make check`, the [acceptance suite](#repeat-the-acceptance-suite), platform comparison, relevant combined studies and the [isolated cluster checks](lfe-kubernetes.md). Review the final source, evidence and notices separately before publishing. Keep downloads, candidate files, keys, signatures, raw results and research outside Git.
