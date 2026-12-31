"""Draw a common, zero-based current scale from an already verified experiment."""
from html import escape
import math

from .catalog import catalog, require

INK = "#10211c"
MUTED = "#50605a"
FOREST = "#005137"
ABOVE = "#ae361f"
START = 292
SPAN = 472


def sections(analyses):
    for key, result in analyses.items():
        if key == "quarters":
            yield "Quarter-hour demand", "Four consecutive 15-minute intervals", [
                (f"{(i - 1) * 15:02d}–{i * 15:02d} min", row) for i, row in enumerate(result["quarters"], 1)]
        elif key == "charging":
            power = result["session_power_w"]
            detail = f'{result["sessions"]:,} sessions at {power:,} W each for one hour'
            yield "EV charging", detail, [("With charging", result["loaded"])]
        elif key == "storage":
            count = result["identical_feeders"]
            detail = "One feeder for six hours" if count == 1 else f"Per feeder across {count:,} identical feeders for six hours"
            rows = []
            for hour in result["per_feeder_hours"]:
                power = hour["fleet_net_charge_kw"]
                status = "Charge" if power > 0 else "Discharge" if power < 0 else "Idle"
                rows.append((f'Hour {hour["hour"]}  ·  {status}', hour))
            yield "Storage schedule", detail, rows
        else:
            raise ValueError("unknown-comparison")


def render(run):
    analyses = run["analyses"]
    data = next(iter(analyses.values()))
    base = next(data[k] for k in ("hourly_mean", "base", "per_feeder_baseline") if k in data)
    limit = data.get("current_limit_a")
    groups = list(sections(analyses))
    values = [base] + [point for _, _, rows in groups for _, point in rows]
    peak = max(row["current_a"] for row in values)
    require(peak > 0, "empty-current-range")
    # Allow small loads to use the full plot even when a remote limit is off scale.
    step = 10 ** math.floor(math.log10(peak / 4))
    tick = next(n * step for n in (1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10) if n * step * 4 >= peak)
    maximum = 4 * tick
    height = 360 + 40 * len(values) + 68 * len(groups)
    projects = run["cases"]["baseline"]["study"]["projects"]
    source = catalog()
    solvers = ", ".join(source[k]["name"] for k in data["solvers"])
    count = f'{len(projects)} projects   ·   {len(run["cases"])} cases   ·   {run["total_receipts"]} receipts'
    description = [f'Hourly mean load gives {base["current_a"]:,.3f} A.']
    if limit is not None:
        description.append(f'TROLIE example limit {limit:,} A.')
    description.extend(f'{title}, {name}, {row["current_a"]:,.3f} A.'
                       for title, _, rows in groups for name, row in rows)
    output = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 {height}" width="1280" height="{height}" '
        'role="img" aria-labelledby="title description" font-family="Arial, Helvetica, sans-serif">',
        '<title id="title">MOG · Synthetic feeder current</title>',
        '<desc id="description">' + escape(" ".join(description)) + '</desc>',
        f'<rect width="1280" height="{height}" fill="#ffffff"/>',
    ]

    def text(x, y, value, size=18, color=INK, bold=False, align="start"):
        weight = 700 if bold else 400
        output.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" '
                      f'text-anchor="{align}">{escape(str(value))}</text>')

    def line(x1, y1, x2, y2, color="#ced8d3", pattern=""):
        output.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}"{pattern}/>')

    def plot(y, rows):
        for n in range(5):
            x = START + SPAN * n // 4
            line(x, y, x, y + 40 * len(rows), "#d4ded8" if n == 0 else "#e2e9e5")
        for label, row in rows:
            amps = row["current_a"]
            over = limit is not None and amps > limit
            shade = ABOVE if over else FOREST
            text(44, y + 26, label)
            width = SPAN * amps / maximum
            output.append(f'<rect x="{START}" y="{y + 12}" width="{width:.5f}" height="16" fill="{FOREST}"/>')
            if over:
                offset = SPAN * limit / maximum
                output.append(f'<rect x="{START + offset:.5f}" y="{y + 12}" width="{width - offset:.5f}" '
                              f'height="16" fill="{ABOVE}"/>')
            text(887, y + 26, f'{row["load_kw"]:,}', align="end")
            text(1052, y + 26, f"{amps:,.3f}", color=shade, bold=True, align="end")
            if limit is not None:
                margin = row["current_margin_a"]
                value = f"{margin:+,.3f}" if margin else "0.000"
                text(1236, y + 26, value, color=shade, align="end")
            else:
                text(1236, y + 26, f'{row["line_loss_w"]:,.3f}', align="end")
            y += 40
        if limit is not None and limit <= maximum:
            x = round(START + SPAN * limit / maximum, 4)
            line(x, y - 40 * len(rows), x, y, "#ffffff", ' stroke-width="3"')
            line(x, y - 40 * len(rows), x, y, ABOVE, ' stroke-width="2" stroke-dasharray="5 4"')
        return y

    text(44, 47, "MOG", 29, FOREST, True)
    line(137, 23, 137, 49)
    text(161, 45, "Synthetic experiment", 18, MUTED)
    text(1236, 45, count + "   ·   " + run["architecture"].upper(), 17, MUTED, align="end")
    line(44, 69, 1236, 69)
    text(44, 128, "Feeder current", 44, INK, True)
    text(44, 164, f'Each comparison starts from the same baseline at {data["fixed_reactive_kvar"]:,} kvar.', 19, MUTED)
    if limit is not None:
        text(1236, 121, f"TROLIE example limit   {limit:,} A", 22, ABOVE, True, "end")
        note = "Red shows excess current. A negative margin is over the limit." if limit <= maximum else "Above the chart scale."
        text(1236, 157, note, 17, MUTED, align="end")
    else:
        text(1236, 154, "No current limit selected", 18, MUTED, align="end")
    text(44, 208, "Case", 16, MUTED, True)
    for n in range(5):
        text(START + SPAN * n // 4, 208, f"{n * tick:g} A", 15, MUTED, align="middle")
    for x, label in ((887, "Load (kW)"), (1052, "Current (A)"), (1236, "Margin (A)" if limit else "Line loss (W)")):
        text(x, 208, label, 16, MUTED, True, "end")
    line(44, 221, 1236, 221, MUTED)
    y = plot(227, [("Hourly mean load", base)])
    for title, detail, rows in groups:
        line(44, y + 13, 1236, y + 13)
        text(44, y + 49, title, 21, INK, True)
        text(START, y + 49, detail, 17, MUTED)
        y = plot(y + 68, rows)
    line(44, y + 17, 1236, y + 17)
    text(44, y + 51, "AC results from " + solvers, 17, INK, True)
    text(44, y + 81, "Synthetic steady-state estimates only. The checks do not authenticate a run or authorize grid actions.", 16, MUTED)
    text(44, y + 109, "Experiment SHA-256   " + run["experiment_sha256"], 14, MUTED)
    return "\n".join([*output, "</svg>"])
