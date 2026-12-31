"""A self-contained, script-free comparison. Render only a freshly recomputed review."""
from html import escape

from . import decision
from .context import BLOCK_KWH, ORIGINAL, POLICY, QUARTERS, UNCERTAINTY_KWH

STYLE = """
:root {color-scheme:light dark;--ink:#112b34;--paper:#fafbf8;--muted:#46616b;--line:#bdcfcb;
 --pass:#d7eee7;--fail:#ffded2;--accent:#056255;--warn:#9d351b;--quiet:#e8eeed}
@media(prefers-color-scheme:dark){:root {--ink:#f4f6ef;--paper:#122328;--muted:#b0c6c8;
 --line:#506a6c;--pass:#14453b;--fail:#5d2e24;--accent:#94e3c6;--warn:#ffb79b;--quiet:#233d40}}
* {box-sizing:border-box}
body {margin:auto;padding:clamp(12px,3.6vw,52px);max-width:1100px;color:var(--ink);
 background:var(--paper);font:16px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums}
h1,h2,p {margin:0 0 .7rem}
h1 {font-size:clamp(1.8rem,5vw,3.2rem);line-height:1.12;letter-spacing:-.04em}
h2 {font-size:1.12rem}
header {padding:1rem 0 1.4rem}
header>p:first-child {font-size:.78rem;font-weight:700;text-transform:uppercase;
 letter-spacing:.1em;color:var(--accent)}
strong {font-weight:650}
small,footer {color:var(--muted)}
footer {font-size:.87rem;border-top:1px solid var(--line);padding-top:1rem;margin-top:1.6rem}
code {overflow-wrap:anywhere;font-size:.87rem}
main {display:grid;gap:clamp(1rem,3vw,2.2rem);grid-template-columns:1.15fr 1fr}
main>div {min-width:0}
.verdict {border-inline-start:4px solid var(--accent);padding:.75rem 1rem;background:var(--quiet)}
.verdict.bad {border-color:var(--warn)}
.verdict p {margin:0}
table {width:100%;border-spacing:0}
th {font-weight:500}
.matrix {table-layout:fixed;border-spacing:3px;margin:0 -3px}
.matrix th {font-size:.84rem;color:var(--muted)}
.matrix td {text-align:center;background:var(--pass);border-radius:.35rem;padding:0}
.matrix th:first-child {width:2.5rem}
.matrix a {display:grid;align-content:center;min-height:4.8rem;line-height:1.4;color:inherit;
 font-weight:650;text-decoration:none;border-radius:.35rem;padding:.25rem 0}
.matrix a:hover,.matrix a:focus-visible {outline:2px solid currentColor;outline-offset:-2px}
.matrix span {font-size:.72rem;font-weight:500}
.matrix .fail {background:var(--fail)}
.matrix .best {box-shadow:inset 0 0 0 2px var(--accent)}
.panel {display:none;padding:1rem 0;scroll-margin:1.25rem}
.panel.first,.panel:target {display:block}
.panel:target ~ .panel.first {display:none}
.periods {text-align:right;font-size:.88rem}
.periods td,.periods th {padding:.45rem .1rem;border-bottom:1px solid var(--line)}
.periods th:first-child {text-align:left}
.periods th {color:var(--muted)}
.periods .negative {color:var(--warn);font-weight:650}
a {color:var(--accent)}
@media(max-width:820px){main{grid-template-columns:1fr;gap:.75rem}.panel{padding-top:0}}
@media(max-width:480px){body{font-size:14px}.matrix th:first-child{width:1.65rem}
 .matrix a{font-size:.81rem}.matrix span{font-size:.65rem}.periods{font-size:.78rem}}
@media print{body{color:#111;background:white}.matrix td {border:1px solid}
 .panel,.panel:target ~ .panel.first {display:block;break-inside:avoid}main{display:block}}
"""

LABELS = {
    "current_ma": "current limit", "voltage_mv": "minimum voltage", "active_kw": "active power limit",
    "reactive_kvar": "reactive power limit", "outside-meter-range": "unsupported meter range",
    "no-ac-solution": "no high-voltage solution", "east-opt-out": "East opted out",
    "west-opt-out": "West opted out", "insufficient-baseline": "insufficient starting demand",
    "manual": "manual review required", "unreconciled": "unreconciled observations",
    "withdrawn": "consent withdrawn", "revoked": "study permission revoked",
    "stale-snapshot": "snapshot too old", "inference-unavailable": "inference unavailable",
    "outside-training-neighborhood": "outside training range", "no-feasible-pair": "no feasible pair",
    "lower-ranked": "another pair ranked higher",
}
VERDICTS = {"hold": "Study on hold", "rejected": "Proposal rejected",
            "review": "Proposal matches the reference", "alternative": "Feasible alternative"}


def reason(code):
    slot, sep, key = code.partition("-")
    if sep and slot in ("q1", "q2", "q3", "q4"):
        return slot.upper() + " " + LABELS[key]
    return LABELS[code]


def scale(n):
    sign = "+" if n > 0 else "-" if n < 0 else ""
    return f"{sign}{abs(n) // 1000}.{abs(n) % 1000:03}"


def description(row):
    if row is None:
        return "None"
    return f"East Q{row['east']} / West Q{row['west']}"


def cell(row, review):
    flags = ["Veto" if row["vetoes"] else "Fits"]
    classes = ["fail"] if row["vetoes"] else []
    if row == review["proposed"]:
        flags.append("Offer")
    if row == review["reference"]:
        flags.append("Best")
        classes.append("best")
    if row["east"] == row["west"] == ORIGINAL:
        flags.append("Base")
    label = " ".join(flags)
    spare = scale(row["min_margin"]["current_ma"]) if "min_margin" in row else "n/a"
    link = f'#e{row["east"]}w{row["west"]}'
    name = f"{description(row)}, {label}, current margin {spare} A"
    return (f'<td class="{" ".join(classes)}"><a href="{link}" aria-label="{name}">'
            f'{spare}<span>{label}</span></a></td>')


def panel(row, envelopes, first):
    lines = []
    for slot, value in enumerate(row["readings_kwh"], 1):
        item = envelopes[value]
        columns = f'<th scope="row">Q{slot}</th><td>{value}</td>'
        if "margin" in item:
            for unit, scaled in (("current_ma", True), ("voltage_mv", True),
                                 ("active_kw", False), ("reactive_kvar", False)):
                n = item["margin"][unit]
                label = scale(n) if scaled else f"{n:+}"
                columns += f'<td class="{"negative" if n < 0 else ""}">{label}</td>'
        else:
            columns += f'<td colspan="4">{LABELS[item["reasons"][0]]}</td>'
        lines.append("<tr>" + columns + "</tr>")
    result = "Veto &middot; " + ", ".join(map(reason, row["vetoes"])) if row["vetoes"] else "Fits the study limits"
    return f"""<section id="e{row['east']}w{row['west']}" class="panel{' first' if first else ''}">
    <h2>{description(row)}</h2><p>{result}</p>
    <table class="periods" aria-label="Demand and worst margins">
    <thead><tr><th>Slot</th><th>kWh</th><th>A</th><th>V</th><th>kW</th><th>kvar</th></tr></thead>
    <tbody>{''.join(lines)}</tbody></table>
    <p><small>Energy in each quarter, then spare current, voltage above minimum and spare active
    and reactive power. Negative values indicate a limit violation.</small></p>
    <a href="#pairs">All pairs</a></section>"""


def compare(review):
    if not review["alternatives"]:
        return "<p>The study stopped before comparison. No joint choices were evaluated.</p>"
    rows = {(r["east"], r["west"]): r for r in review["alternatives"]}
    envelopes = {item["reading_kwh"]: item for item in review["envelopes"]}
    headings = "".join(f'<th scope="col">Q{n}</th>' for n in QUARTERS)
    body = []
    for east in QUARTERS:
        cells = "".join(cell(rows[east, west], review) for west in QUARTERS)
        body.append(f'<tr><th scope="row">Q{east}</th>{cells}</tr>')
    initial = review["proposed"] or review["unchanged"]
    panels = [panel(row, envelopes, False) for row in rows.values() if row != initial]
    panels.append(panel(initial, envelopes, True))
    return f"""<main><div><h2 id="pairs">Current margin in A</h2>
    <p>East by row, West by column. Select a pair for all four intervals.</p>
    <table class="matrix" aria-label="Joint choices. Rows for East, columns for West">
    <thead><tr><th></th>{headings}</tr></thead><tbody>{''.join(body)}</tbody></table>
    <p><small>{review['feasible']} of 16 pairs fit. Each site may move its {BLOCK_KWH} kWh block once.
    Q3 keeps it in place. Base keeps both blocks in Q3. Best marks the reference.
    A positive current margin alone does not establish feasibility.</small></p></div>
    <div>{''.join(panels)}</div></main>"""


def render(frame, record, *, expected=None):
    review = decision.replay(frame, record, expected=expected)
    proposal = review["proposal"]
    if "requests" in proposal:
        source = " + ".join(x["role"] + " via " + x["via"] for x in proposal["requests"])
    else:
        source = proposal["advisor"]
    status = review["outcome"]
    reasons = ", ".join(map(reason, review["reasons"]))
    title = VERDICTS[status] + (" &middot; " + reasons if reasons else "")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>MOG | Two sites, one feeder</title><style>{STYLE}</style></head><body>
<header><p>MOG &nbsp; / &nbsp; Synthetic study &nbsp; / &nbsp; Advisory only</p>
<h1>Two sites, one feeder</h1>
<p>{escape(source)} &middot; {escape(frame.profile)} &middot; Simulated age {frame.age_s} s
&middot; {frame.nominal_kv} kV &middot; {min(frame.limit_a, POLICY['line_rating_a'])} A limit</p>
<div class="verdict{' bad' if status in ('hold', 'rejected') else ''}"><h2>{title}</h2>
<p><strong>Offer</strong> &nbsp; {description(review['proposed'])}</p>
<p><strong>Reference</strong> &nbsp; {description(review['reference'])}</p></div></header>
{compare(review)}
<footer><p>Balanced two-bus model with fixed {frame.reactive_kvar} kvar and independent integer
errors up to {UNCERTAINTY_KWH} kWh per interval. A study result grants no operating authority.
Source &middot; {escape(frame.source)} &middot; Owner &middot; {review['context']['policy']['owner']}</p>
<p>Context &middot; <code>{review['context']['context_sha256']}</code><br>
Review &middot; <code>{review['review_sha256']}</code></p></footer></body></html>"""
