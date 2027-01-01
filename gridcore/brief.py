"""Script-free human view of a freshly replayed private-service comparison."""
from datetime import datetime, timedelta, timezone
from html import escape

from agents.report import STYLE
from .comparison import SIDES

EXTRA = """
.verdict p,li,.periods td {overflow-wrap:anywhere}
header p,.verdict p {text-wrap:pretty}
.periods {table-layout:fixed}
.periods+p {margin-top:.6rem}
header>p:first-child {text-wrap:balance}
@media(max-width:440px){header>p:first-child{font-size:.68rem;letter-spacing:.07em}
main{gap:1.2rem}.periods th:first-child{width:40%}}
.periods th {vertical-align:top}
.periods th:first-child {width:41%}
details,section {margin-top:1rem}
summary {color:var(--accent);cursor:pointer;font-weight:650;padding:.35rem 0}
summary:focus-visible {outline:2px solid currentColor;outline-offset:3px}
ul {padding-left:1.2rem}
@media print{body{font-size:11pt;padding:0}section,table{break-inside:avoid}summary{display:none}
details::details-content {content-visibility:visible}}
"""


def table(title, headers, rows):
    heads = "".join(f'<th scope="col">{escape(k)}</th>' for k in headers)
    lines = []
    for key, *values in rows:
        cells = []
        for n in values:
            style = ' class="negative"' if type(n) is int and n < 0 else ""
            text = escape(str(n)) if n is not None else "Unknown"
            cells.append(f"<td{style}>{text}</td>")
        lines.append(f'<tr><th scope="row">{escape(key)}</th>{"".join(cells)}</tr>')
    return (f'<table class="periods" aria-label="{escape(title)}">'
            f'<thead><tr>{heads}</tr></thead><tbody>{"".join(lines)}</tbody></table>')


def observations(report):
    windows = [report["windows"][side] for side in SIDES]
    totals = [w["totals"] or {} for w in windows]
    rows = [("Samples", *(w["samples"] for w in windows)),
            ("Elapsed (ms)", *(w["span_ms"] for w in windows))]
    for field, title in (("requests", "Requests"), ("successes", "2xx and 3xx"),
                         ("p95_upper_ms", "p95 bound (ms)"), ("overloaded", "Capacity refusals"),
                         ("server_errors", "Server errors"), ("client_errors", "Client errors"),
                         ("delivery_errors", "Delivery errors"), ("storage_failures", "Storage failures")):
        rows.append((title, *(v.get(field) for v in totals)))
    rates = [v.get("successes_per_second_milli") for v in totals]
    rows.insert(4, ("Successes per second", *(f"{r // 1000}.{r % 1000:03d}" if r is not None
                                              else None for r in rates)))
    labels = ("Measure", "Baseline", "Candidate")
    body = table("Trial measurements", labels, rows)
    if any(totals):
        bins = []
        for i, limit in enumerate([*report["success_bounds_ms"], None]):
            label = f"Up to {limit} ms" if limit else "Over 5000 ms"
            bins.append((label, *(v["success_bins"][i] if v else None for v in totals)))
        body += ('<details><summary>Response time counts</summary>'
                 '<small>Each row starts above the previous upper bound. Only 2xx and 3xx responses count.</small>'
                 + table("Response time bins", ("Bucket", *labels[1:]), bins) + "</details>")
    return body


def capacity(report):
    size = report["candidate_size"]
    rows = []
    for field, title in (("steady", "Steady"), ("rollout", "Rollout"), ("budget", "With drain allowance")):
        limits = size[field]["limits"]
        rows.append((title, size[field]["api_instances"], limits["cpu_m"], limits["memory_mib"]))
    for field, title in (("policy", "Operator budget"), ("budget_remaining", "Remaining")):
        rows.append((title, "—", report[field]["cpu_m"], report[field]["memory_mib"]))
    body = table("Resource limits", ("Phase", "APIs", "mCPU", "MiB"), rows)
    fit = report["placement"]
    if fit:
        body += (f'<p>Room for {fit["covered_pods"]} of {fit["planned_pods"]} planned Pods '
                 f'before occupancy.<br>Eligible hosts &middot; {fit["capable_hosts"]} of {fit["nodes"]} '
                 f'({fit["required_hosts"]} required). Scheduling remains unchecked.</p>')
    return body


LABELS = {
    "archive-check": "checked archive",
    "busy-boundary": "requests still in progress at a boundary",
    "capacity-refused": "admission limit reached",
    "clock-discontinuity": "clocks disagree",
    "counter-discontinuity": "inconsistent counters",
    "cpu-budget": "CPU budget exceeded",
    "distinct-source-inventories": "distinct source inventories",
    "expired-window": "trial too old",
    "future-sample": "sample after the review time",
    "identity-mismatch": "source or settings mismatch",
    "illustrative-data": "measured trial data",
    "latency-budget": "p95 exceeds the limit",
    "memory-budget": "memory budget exceeded",
    "node-evidence": "saved node list",
    "node-capacity": "whole Pods may not fit",
    "node-spread": "too few capable hosts",
    "missing-window": "a complete trial",
    "outside-image-scope": "other parts of the plan changed",
    "process-changed": "process changed during the trial",
    "sample-gap": "gap in observations",
    "shared-process": "both trials used the same process",
    "storage": "storage unavailable",
    "storage-failed": "storage check failed",
    "throughput-regression": "response rate fell beyond the allowed drop",
    "window-length": "trial duration outside limits",
}


def reason(code):
    side, _, key = code.rpartition(".")
    text = LABELS.get(key, key.replace("-", " "))
    label = f"{side} · {text}" if side else text
    return f'<span data-issue="{escape(code)}">{escape(label[0].upper() + label[1:])}</span>'


def render(report):
    policy, size = report["policy"], report["candidate_size"]
    outcome = report["outcome"]
    heading = {"hold": "Hold for investigation", "needs-evidence": "More evidence needed",
               "human-review": "Ready for human review"}[outcome]
    origin = "Illustrative inputs" if report["basis"] == "illustration" else "Supplied inputs"
    host = "Kubernetes" if size["target"] == "kubernetes" else "Compose"
    db = "PostgreSQL" if size["backend"] == "postgres" else "SQLite"
    mesh = "with Istio" if size["mesh"] else "without Istio"
    date = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=report["as_of_ms"])
    scope = {"included": "Includes the database container.", "separate": "Database capacity is separate.",
             "embedded": "SQLite shares the API process."}[size["database_scope"]]
    mode = ("Plan a maintenance window." if size["maintenance_required"] else
            f"Allows for {size['terminating_allowance']} retiring&nbsp;Pods.")
    rate = report["rate_change_bp"]
    change = "Unavailable" if rate is None else f"{rate / 100:+.2f}%"
    reasons = "".join(f"<p><strong>{label}</strong> &nbsp; {', '.join(map(reason, report[key]))}</p>"
                      for key, label in (("holds", "Hold"), ("missing", "Missing")) if report[key])
    hints = "".join(f"<li>{escape(text)}</li>" for text in report["next_checks"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>MOG | Service change review</title><style>{STYLE}{EXTRA}</style></head><body>
<header><p>MOG &nbsp; / &nbsp; Synthetic study &nbsp; / &nbsp; Advisory only</p>
<h1>Service change review</h1>
<p>{origin} &middot; {host} &middot; {db} {mesh} &middot; {date:%Y-%m-%d %H:%M:%S} UTC</p>
<div class="verdict{' bad' if outcome == 'hold' else ''}"><h2>{heading}</h2>
<p><strong>Rate change</strong> &nbsp; {change} &nbsp; &middot; &nbsp; Allowed drop&nbsp;{policy['max_rate_drop_pct']}%</p>
{reasons}</div></header>
<main><div><h2>Service trials</h2>
<p>At least {policy['min_successes']} successes and a p95 of at most {policy['max_p95_ms']} ms per trial.</p>
{observations(report)}</div>
<div><h2>Candidate capacity</h2>
<p>{scope} {mode}</p>{capacity(report)}
<section><h2>Next checks</h2><ul>{hints}</ul></section></div></main>
<footer><p>Server timing starts after the TLS handshake. A bucket gives an upper bound.
A missing interval or an overflow can leave the bound unknown. Evidence is unauthenticated.
This report grants no release or operational authority.</p>
<p>Input &middot; <code>{escape(report['input_sha256'])}</code><br>
Report &middot; <code>{escape(report['report_sha256'])}</code></p></footer></body></html>"""
