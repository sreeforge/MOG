"""Render only recomputed results. No active content, remote assets or external inputs."""
from base64 import b64encode
from hashlib import sha256
from html import escape

from .model import digest

LABEL = {None: "Intact", 31: "Loss of 31", 32: "Loss of 32", 21: "Loss of 21"}
FINDING = {"no-source": "No source", "screen-gap": "kW gap", "low-voltage": "Low voltage",
           "over-current-31": "31 above rating", "over-current-32": "32 above rating"}


def findings(row):
    return ", ".join(FINDING[f] for f in row["flags"]) or "No flag"


def pct(value):
    return f"{value / 10000:.1f}%" if value is not None else "—"


def center_rows(result):
    central = (r for r in result["rows"] if r["offset_kw"] == 0)
    return zip(central, result["comparisons"], strict=True)


def method(result):
    options = result["snapshot"]["method"]["native"]
    if options:
        return (f"Power Grid Model {options['packages']['power-grid-model']} · "
                "Recorded values match the balanced AC reference for 27 connected samples.\n"
                "Execution origin is unverified.")
    return "Balanced AC reference only. No external solver ran."


def table(result):
    plan = result["snapshot"]
    spread = plan["request"]["spread_kw"]
    lines = [
        "MOG  /  Synthetic single outages  /  No operational authority",
        method(result),
        f"Compute {plan['request']['compute_kw']} kW at 100% + cooling at 25% of compute"
        f" + 300 kW auxiliary (+/-{spread} kW). Fixed 650 kvar.",
        "Screen caps (kW)  21 = 4000   31 = 2500   32 = 1900",
        "AC limits  31 = 200 A   32 = 110 A   receiving voltage >= 0.95 pu",
        "",
        "Profile  Condition    Load   Gap   V (pu)    Peak line loading     Central finding",
        "                      (kW)  (kW)          low     mid    high",
    ]
    for row, group in center_rows(result):
        voltage = f"{row['ac']['receiving_ppm'] / 1e6:.4f}" if row["ac"] else "—"
        peaks = " ".join(f"{pct(n):>6}" for n in (group["peak_samples_ppm"] or [None] * 3))
        mark = " *" if group["flags_change"] else ""
        lines.append(f"{row['profile']:<8} {LABEL[row['omitted']]:<11} {row['demand_kw']:5d} "
                     f"{row['screen']['gap_kw']:5d} {voltage:>8} {peaks}   {findings(row)}{mark}")
    lines.extend([
        "", "Gap is a lossless transport bound. AC uses full requested load even with a gap.",
        "Peak is the highest current / rating. * Flags change across the three auxiliary samples.",
        "A dash means no source. Samples give no probability or assurance of safety.",
        "Human review required. No engineering signoff.",
        "Study   " + result["study_sha256"], "Result  " + digest(result),
    ])
    return "\n".join(lines)


CSS = """
*{box-sizing:border-box}
body{margin:auto;max-width:72rem;padding:clamp(1rem,4vw,3rem);color:#142d3d;background:#fcfcfa;
 font:1rem/1.52 system-ui,sans-serif;font-variant-numeric:tabular-nums}
header{border-top:5px solid #124c56;padding-top:.9rem}
header b,footer b{letter-spacing:.1em;font-size:.78rem;text-transform:uppercase;color:#126153}
h1,h2,p{margin:.25rem 0 .8rem}h1{font-size:clamp(1.85rem,4.7vw,3.1rem);line-height:1.12;
 letter-spacing:-.035em}h2{font-size:1.22rem;margin-top:1.7rem}
aside{border-left:4px solid #236358;background:#e5f2ed;padding:.8rem 1rem;margin:1rem 0}
small,footer{font-size:.87rem;color:#3e5863}.scroll{overflow:auto}
table{border-collapse:collapse;text-align:right;font-size:.9rem;width:100%;white-space:nowrap}
th,td{padding:.54rem .6rem;border-bottom:1px solid #ccd6d6}
thead th{background:#e6eeee;font-size:.82rem}th[scope=row],td:last-child,thead th:last-child{text-align:left}
tbody+tbody{border-top:2px solid #58747c}.flag{color:#902f13;font-weight:650;background:#ffebdf}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,19rem),1fr));gap:1.3rem}
section p{margin-bottom:0}section>div{min-width:0}
svg{display:block;width:100%;height:auto;font-size:14px;fill:#142d3d}
svg .axis{font-size:13px;fill:#3e5863}svg .rating{fill:#902f13;font-weight:650}
code{overflow-wrap:anywhere;font-size:.86rem}footer{margin-top:1.5rem;border-top:1px solid #b7c7cc;padding-top:1rem}
details{margin-top:1.3rem}summary{cursor:pointer;font-weight:650;padding:.6rem 0}
@media print{body{padding:0}table{font-size:9pt}th,td{padding:4px}details{break-before:page}}
"""


def _grid(headings, groups, label):
    header = "".join(f'<th scope="col">{s}</th>' for s in headings)
    bodies = "".join("<tbody>" + "".join(group) + "</tbody>" for group in groups)
    return (f'<div class="scroll" tabindex="0" role="region" aria-label="{label}">'
            f'<table aria-label="{label}"><thead><tr>{header}</tr></thead>{bodies}</table></div>')


def _row(name, values, finding, flag):
    cells = "".join(f"<td>{escape(str(value))}</td>" for value in values)
    style = ' class="flag"' if flag else ""
    return (f'<tr><th scope="row">{escape(name)}</th>{cells}'
            f'<td{style}>{escape(finding)}</td></tr>')


def _sensitivity(rows, profiles):
    """Show the individual samples and the remaining line's fixed rating on one scale."""
    samples = [row for row in rows if row["omitted"] == 31]
    traces, description = [], []
    for index, (profile, percent) in enumerate(profiles.items()):
        y = 46 + index * 37
        points = [r["ac"]["lines"][0]["current_ma"] / 1000
                  for r in samples if r["profile"] == profile]
        low, middle, high = points
        description.append(f"{percent}% compute draws {low:.3f}, {middle:.3f}, {high:.3f} A.")
        left, center, right = (60 + n * 1.7 for n in points)
        traces.append(f'<text x="0" y="{y+5}">{percent}%</text>'
                      f'<path d="M60 {y}H400" stroke="#c4d4d6"/>'
                      f'<path d="M{left:.2f} {y}H{right:.2f}" stroke="#126153" stroke-width="3"/>'
                      f'<path d="M{left:.2f} {y-6}v12M{right:.2f} {y-6}v12" stroke="#126153"/>'
                      f'<circle cx="{center:.2f}" cy="{y}" r="4.5" fill="#14354a"/>'
                      f'<text x="488" text-anchor="end" y="{y+5}">{middle:.2f} A</text>')
    return f"""<svg viewBox="0 0 490 156" role="img" aria-labelledby="s-title s-desc">
<title id="s-title">Circuit 32 current after loss of circuit 31</title>
<desc id="s-desc">The rating is 110 A. {' '.join(description)}</desc>
<text class="rating" x="247" y="16" text-anchor="middle">110 A rating</text>
<path d="M247 22V133" stroke="#902f13" stroke-width="2" stroke-dasharray="4 3"/>
{''.join(traces)}
<text class="axis" x="60" y="151" text-anchor="middle">0 A</text>
<text class="axis" x="400" y="151" text-anchor="middle">200 A</text></svg>"""


def html(result):
    plan = result["snapshot"]
    profiles = {p["name"]: p["percent"] for p in plan["site"]["profiles"]}
    spread = plan["request"]["spread_kw"]
    groups, details = [], []
    for row, group in center_rows(result):
        if row["omitted"] is None:
            groups.append([])
            details.append([])
        name = f"{profiles[row['profile']]}% · {LABEL[row['omitted']]}"
        peaks = [pct(n) for n in group["peak_samples_ppm"] or [None] * 3]
        delta = group["peak_change_ppm"]
        change = "—" if delta is None else f"{delta / 10000:+.1f}"
        finding = findings(row) + (" *" if group["flags_change"] else "")
        groups[-1].append(_row(name, [row["demand_kw"], row["screen"]["gap_kw"], *peaks,
                                     change], finding, row["flags"] or group["flags_change"]))
    for row in result["rows"]:
        ac = row["ac"]
        name = f"{profiles[row['profile']]}% · {LABEL[row['omitted']]}"
        voltage = f"{ac['receiving_ppm'] / 1e6:.5f}" if ac else "—"
        currents = {line["id"]: f"{line['current_ma'] / 1000:.3f}" for line in ac["lines"]} if ac else {}
        details[list(profiles).index(row["profile"])].append(_row(
            name, [row["auxiliary_kw"], row["demand_kw"], row["screen"]["gap_kw"], voltage,
                   currents.get(31, "—"), currents.get(32, "—"), ac["loss_w"] if ac else "—"],
            findings(row), row["flags"]))
    summary = _grid(["Compute · case", "Load kW", "Gap kW", f"−{spread} kW", "Base",
                     f"+{spread} kW", "Δ pp", "Base finding"], groups, "Peak circuit loading")
    samples = _grid(["Compute · case", "Aux kW", "Load kW", "Gap kW", "V pu", "31 A", "32 A",
                     "Loss W", "Finding"], details, "All samples")
    changed = sum(g["flags_change"] for g in result["comparisons"])
    missed = sum(not r["screen"]["gap_kw"] and bool(r["flags"]) for r in result["rows"])
    example = next(row for row in result["rows"] if row["omitted"] == 31
                   and row["profile"] == "central" and row["offset_kw"] == 0)
    amps = example["ac"]["lines"][0]["current_ma"] / 1000
    style_hash = b64encode(sha256(CSS.encode()).digest()).decode("ascii")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'sha256-{style_hash}'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Single outages · MOG</title><style>{CSS}</style></head>
<body><header><b>MOG &nbsp; / &nbsp; Synthetic planning study</b><h1>Single outages at a two-circuit site</h1>
<p>{escape(method(result))}</p></header><main>
<aside><strong>Review the electrical limits.</strong> Of 36 samples, {missed} have an AC flag
with no kW gap. In {changed} of 12 comparisons, the finding changes with auxiliary demand.
Human review is required. This study grants no operational authority or engineering signoff.</aside>
<section><div><h2>After losing circuit 31</h2>{_sensitivity(result['rows'], profiles)}</div>
<div><h2>Current on circuit 32</h2><p>At 100% compute and base auxiliary demand,
load is {example['demand_kw']:,} kW. The screen gap is {example['screen']['gap_kw']:,} kW.
AC estimates <strong>{amps:.3f} A</strong> against the assumed 110 A rating.</p>
<p><small>Dots show base auxiliary demand. End marks show the two samples at ±{spread} kW.
Each row changes compute and its dependent cooling together.</small></p></div></section>
<h2>Peak circuit loading</h2>
<p>Each row starts from the intact system. The three percentages show the busiest remaining
line at low, base and high auxiliary demand. Load, gap and change from intact in percentage points
(Δ pp) use the base sample.</p>{summary}
<p><small>* A flag changes between samples. A dash means the AC quantity is unavailable.
Flags use unrounded values. A clear row does not establish safety.</small></p>
<section><div><h2>What depends on what</h2>
<p>Source 21 supplies node 11. Parallel circuits 31 and 32 connect it to load 41 on node 12.
Compute at 100% draws {plan['request']['compute_kw']} kW. Cooling adds one quarter of compute
demand. Auxiliary demand is 300 ± {spread} kW. Reactive demand stays at 650 kvar.</p></div>
<div><h2>Where the checks differ</h2><p>The lossless screen caps source 21 at 4,000 kW and
circuits 31 and 32 at 2,500 and 1,900 kW. AC assumes the full requested load, even with a gap.
It checks 200 A and 110 A respectively and a receiving voltage floor of 0.95 pu.</p></div></section>
<details><summary>Inspect all 36 samples and individual line currents</summary>{samples}
<p><small>Voltage is at node 12. Loss covers the lines only. Omitted and unsupplied circuits have
no reported current.</small></p></details>
<h2>Limits of this comparison</h2><p>Invented 10 kV, 50 Hz balanced snapshots. The cases omit
one element at a time. There is no redispatch, protection, transient, thermal or field validation.
These samples give neither a probability nor a bound on all outcomes.</p></main>
<footer><b>{escape(plan['revision'])}</b>
<p>Study &nbsp;<code>{result['study_sha256']}</code><br>
Result &nbsp;<code>{digest(result)}</code></p>
Digests support comparison only. Keep the original transcript and any human response separately.</footer>
</body></html>"""
