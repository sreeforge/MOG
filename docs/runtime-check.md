# Inspect saved transfer runs offline

This passive checker compares a reviewed ARM64 [transfer bundle](transfer.md), a separately reviewed probe command and six local captures. It opens no sockets and starts no containers. Keep every capture outside the source tree.

Use the manifest from the exact verified bundle. PROBE_PIN is the lowercase SHA-256 hex digest of the UTF-8 Python command supplied after the probe's -c option. Derive it from the independent reviewed command, including its exact whitespace. Do not derive the expected digest from the captured configuration.

~~~sh
python3 -B -S -m capacity.runtime_check "$BUNDLE/manifest.json" "$CAPTURES" --probe-sha256 "$PROBE_PIN"
~~~

| Exit | Interpretation |
|---|---|
| 0 | Selected fields and four study results plus a denial match. The recorded probe reports both hardening flags at target. |
| 2 | Missing, malformed, unsupported or different evidence. Withhold the comparison. |
| 3 | Functional records match but one or both hardening controls are absent or below target. Do not clear this gate. |

Even exit 0 leaves runtime_qualified false. A collection of files can be fabricated. A saved cleanup entry is an observation by the recorder. It cannot prove current absence. A separately run probe cannot prove settings inside every study process. Review the image origin, runtime, network isolation, actual filter policy, host, collector and cleanup independently. This check makes no Kubernetes, native electrical or deployment claim.

## Capture contract

The captures folder contains exactly six directories. Each uses the same local transfer image index. The ARM64 stopped-configuration format matches the Apple Container inspect object for a single Linux workload. Other runtimes require separate mappings.

| Directory | Process input |
|---|---|
| probe | A reviewed read-only Linux probe using the image's Python interpreter with isolation flags and -c |
| default | study constrained |
| headroom | study headroom |
| low | study low-supply |
| reserve | study low-supply --reserve-kwh 6000 |
| invalid | study low-supply --reserve-kwh 6001, expected denial and exit 2 |

Each directory contains six regular files of at most 64 KiB each.

- **name** stores the unique container identifier with no trailing newline.
- **stopped.json** holds one pre-start inspect object with ID, configuration and stopped status. Preserve the image index, process, resources and isolation fields. Request one CPU, 512 MiB, a read-only root, user and group 65532, all capabilities dropped, no DNS, interfaces, mounts or published sockets.
- **stdout** and **stderr** retain exact bytes of the attached invocation without terminal reformatting.
- **record.json** includes test (directory name), exit (integer), stdout_bytes, stderr_bytes and stdout_sha256 (lowercase hex digest of stdout).
- **cleanup.log** contains the words "verified absent" followed by one space, the identifier and a newline after independent inventory checks.

The probe's stdout is one JSON object. Record uid and gid as integers, ro as a Boolean, machine as aarch64, interfaces as the single-item array containing lo, and cpus as the positive count of affinity-eligible CPUs. Record cpu_max and memory_max as the trimmed cgroup v2 file contents. A quota of 100000 microseconds per 100000 microseconds means one CPU worth of runtime. It can coexist with more than one eligible CPU. The memory limit is 536870912 bytes. In caps preserve the strings for CapEff, CapPrm, CapBnd, CapAmb, NoNewPrivs and Seccomp from Linux process status. Expect zero capability masks, NoNewPrivs 1 and Seccomp 2 (filter mode). Filter mode alone does not establish which system calls are permitted.

## Optional finite worker

The transfer packer also accepts an explicit Linux ARM64 worker profile. This changes the OCI executable. The companion portable application remains available for offline comparison.

~~~sh
python3 -B -S -m capacity.delivery build "$BASE" "$PIN" "$DEST" --restricted-worker
python3 -B -S -m capacity.delivery verify "$BASE" "$PIN" "$DEST" --restricted-worker
~~~

Use an independently reviewed ARM64 base with CPython and libseccomp.so.2 already present. The restricted archive omits the web assets and storage modules. Only a finite study or the controls diagnostic can run. The [worker](../capacity/restricted.py) checks the runtime user, root filesystem, network interfaces and thread count, loads a default-deny syscall filter, checks no-new-privileges and filter mode, and requires a local socket-pair attempt to fail with permission denied. It exits 3 if the profile cannot be established. An invalid study argument remains a separate validation failure.

A controls run reports the state inside the worker after the interpreter has started. The comparison probe above inspects the runtime's own initial controls. Keep those results separate. A filter established inside the worker cannot protect earlier initialization, secure a different entry point, or substitute for host isolation. Do not grant host mounts, ports, device access, credentials or capabilities. This is a narrow experimental profile, with no claim of portable security enforcement.
