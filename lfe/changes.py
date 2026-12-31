"""Compare two complete studies without combining, reissuing or authenticating any receipt."""
from . import combine, compose, evidence, report, study
from .catalog import encode, require


def difference(before, after):
    """Show only changes, preserving the difference between a missing key and a zero."""
    return {key: {side: values[key] for side, values in (("before", before), ("after", after))
                  if key in values}
            for key in sorted(before.keys() | after.keys())
            if key not in before or key not in after or encode(before[key]) != encode(after[key])}


def checked(doc, rows):
    study.check_study(doc)
    rows = list(rows)
    summary = evidence.compose(doc["projects"], rows, study=doc)
    records = {row["project"]: row for row in rows}
    signals = {}
    for name, row in sorted(records.items()):
        for key, value in compose.projections(name, row["result"]):
            # compose has already required agreement among all providers within this study.
            signals.setdefault(key, dict(value=value, providers=[]))["providers"].append(name)
    return dict(study_sha256=summary["study_sha256"], comparison_sha256=summary["comparison_sha256"],
                records=summary["records"], architectures={k: r["architecture"] for k, r in records.items()},
                routes=summary["routes"], derived=summary["derived"], signals=signals), records


def compare(before, after):
    first, left = checked(*before)
    second, right = checked(*after)
    retained = {}
    for key in sorted(left.keys() & right.keys()):
        old = study.task(before[0], key)["parameters"]
        new = study.task(after[0], key)["parameters"]
        retained[key] = dict(inputs=difference(old, new),
                             routes=difference(first["routes"].get(key, {}), second["routes"].get(key, {})),
                             result_changed=encode(left[key]["result"]) != encode(right[key]["result"]))
    shared = {}
    for key in sorted(first["signals"].keys() & second["signals"].keys()):
        a, b = first["signals"][key], second["signals"][key]
        shared[key] = dict(providers_changed=a["providers"] != b["providers"],
                           value_changed=a["value"] != b["value"])
    return dict(revision="mog.lfe-changes/v1", mode="synthetic", operational_authority=False,
                authenticated=False, before=first, after=second, shared_signals=shared, retained=retained,
                added=sorted(right.keys() - left.keys()), removed=sorted(left.keys() - right.keys()),
                parameters=difference(before[0]["parameters"], after[0]["parameters"]),
                derived=difference(first["derived"], second["derived"]))


def render(before, after, output):
    a, b = combine.read((before, after))
    result = compare(a, b)
    if output == "json":
        return result
    require(output == "markdown", "unknown-output")
    lines = ["# Changes between two synthetic studies", "",
             "Both sets of receipts passed their own checks. A match applies only to these values at their "
             "reported precision. This comparison cannot establish causation, authenticate a run or authorize use "
             "on equipment.", ""]
    for name in ("added", "removed", "parameters"):
        label = "Changed study fields" if name == "parameters" else name.capitalize()
        lines.append(f"- {label} · {', '.join(result[name]) or 'none'}")
    if result["retained"]:
        lines.extend(["", "## Projects in both studies", "",
                      "| Project | Changed worker inputs | Changed sources | Full result |",
                      "| --- | --- | --- | --- |"])
        for name, change in result["retained"].items():
            inputs = ", ".join(change["inputs"]) or "none"
            routes = ", ".join(change["routes"]) or "none"
            outcome = "changed" if change["result_changed"] else "same"
            lines.append(f"| {name} | {inputs} | {routes} | {outcome} |")
    if result["shared_signals"]:
        lines.extend(["", "## Signals in both studies", "",
                      "| Signal | Before | After | Value |", "| --- | --- | --- | --- |"])
        for name, change in result["shared_signals"].items():
            old, new = [", ".join(result[s]["signals"][name]["providers"]) for s in ("before", "after")]
            status = "changed" if change["value_changed"] else "same"
            lines.append(f"| {name} | {old} | {new} | {status} |")
    if result["derived"]:
        lines.extend(["", "## Changes to calculated values", "",
                      "| Quantity | Before | After |", "| --- | --- | --- |"])
        for name, pair in result["derived"].items():
            lines.append(f"| {name} | {pair.get('before', 'absent')} | {pair.get('after', 'absent')} |")
    for side, (_, rows) in (("before", a), ("after", b)):
        lines.extend(["", f"## {side.capitalize()}", "", "| Project | Linux CPU | Selected measurement |",
                      "| --- | --- | --- |"])
        for row in sorted(rows, key=lambda item: item["project"]):
            key, arch = row["project"], row["architecture"]
            lines.append(f"| {key} | {arch} | {report.highlight(key, row['result'], arch)} |")
        lines.extend(["", f"- Study SHA-256 `{result[side]['study_sha256']}`",
                      f"- Comparison SHA-256 `{result[side]['comparison_sha256']}`"])
    return "\n".join(lines)
