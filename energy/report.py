"""Display rounded quantities. The JSON receipt covers the full calculation."""
import csv
import io

from lfe.catalog import require
from . import feeder, optimization


def selected(report):
    require(report["revision"] != feeder.NUMERICAL, "use-json-for-observations")
    data = report if report["revision"] == optimization.REVISION else report["selected"]
    require(data is not None, "no-intervals")
    return data


def intervals(report):
    data = selected(report)
    raw = io.StringIO(newline="")
    output = csv.writer(raw, lineterminator="\n")
    fields = ("requested", "served", "unserved", "solar", "curtailed", "charge", "discharge",
              "turbine", "import", "export", "vpp_target", "vpp_delivered", "vpp_shortfall")
    output.writerow(["utc_start", "minutes", *(key + "_w" for key in fields), "thermal_wh",
                     "emissions_g", "currency", "net_micro"])
    request = report["request"]
    for period, step in zip(request["periods"], data["intervals"], strict=True):
        output.writerow([period["utc_start"], request["time"]["interval_minutes"],
                         *(step["power_w"][k] for k in fields), step["thermal_wh"],
                         step["emissions_g"], request["policy"]["currency"], step["cost_micro"]["net"]])
    return raw.getvalue()


def table(report):
    r = report["request"]
    title = f"{r['name']} | {r['policy']['currency']} | {r['time']['interval_minutes']} min"
    lines = [title, "Synthetic planning only. No equipment or market authority."]
    if report["revision"] == feeder.NUMERICAL:
        lines.append(f"AC cross-check | {report['checked']} snapshots | {report['flagged']} flagged")
        lines.append("Interval  Omitted  Meter P (W/pair)  Receiving pu  Flags")
        for row in report["measurements"]:
            values = row["values"]
            lines.append(f"{row['index'] + 1:8}  {str(row['omitted'] or '-'):>7}  "
                         f"{values['41']['p']:16.3f}  {values['12']['u_pu']:12.6f}  "
                         + ", ".join(row["flags"]))
        lines.append("Agreement with the reference does not verify the site. Use JSON for replay.")
        return "\n".join(lines)
    if report.get("selected", True) is None:
        return "\n".join([*lines, report["status"], str(report["missing"]), str(report["holds"])])
    data = selected(report)
    s = data["summary"]
    if "dispatch" in data:
        chosen = data["dispatch"]
        lines.append(f"{r['policy']['objective']} among {len(data['candidates'])} policies | "
                     f"{chosen['storage']['name']} storage | {chosen['turbine']} turbine")
    else:
        lines.append("Economic comparison at fixed served loads and turbine output")
    lines.append("UTC start          Load kW  Solar kW   Gas kW   Store kW    Grid kW    Shed kW")
    for time, step in zip(r["periods"], data["intervals"], strict=True):
        w = step["power_w"]
        values = [w["requested"], w["solar"], w["turbine"], w["discharge"] - w["charge"],
                  w["import"] - w["export"], w["unserved"]]
        lines.append(time["utc_start"] + " " + " ".join(f"{x / 1000:9.3f}" for x in values))
    lines.extend(["Positive storage supplies the bus. Positive grid power is imported.",
                  f"Net {s['cost_micro']['net'] / 1e6:.6f} | Peak {s['peak_import_w'] / 1000:.3f} kW | "
                  f"Unserved {s['energy_w_min']['unserved'] / 60000:.3f} kWh",
                  f"Fuel {s['thermal_wh'] / 1000:.3f} kWh thermal | Turbine emissions {s['emissions_g']} g",
                  s["status"] + " " + ", ".join(s["issues"]),
                  "Use JSON for assumptions, provenance, asset contributions and limitations."])
    if report.get("feeder"):
        f = report["feeder"]
        lines.append(f"Separate AC example | {f['checked']} snapshots | {f['flagged']} flagged | "
                     f"{len(f['unevaluated_connected_indices'])} connected intervals held")
    return "\n".join(lines)
