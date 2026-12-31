"""Render one local-only study editor. This command never loads or starts a worker."""
from base64 import b64encode
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from . import compatibility, release, study, supply
from .catalog import HERE, PYTHON, catalog, encode, require, select, sha

PRESETS = {
    "Meter to feeder": ["cds-customer-data", "rtdip", "cds-power-systems-data", "power-grid-model"],
    "Compare AC solvers": ["sogno", "arras", "power-grid-model", "powsybl", "opengridfm", "trolie"],
    "Storage on AC feeders": ["cds-customer-data", "rtdip", "flexmeasures", "rtc-tools", "citylearn",
                              "arras", "sogno", "power-grid-model", "powsybl", "trolie"],
    "Storage scheduling": ["flexmeasures", "rtc-tools", "citylearn"],
    "Flexibility window": ["shapeshifter", "geisa", "citrineos", "hyphae", "openleadr", "operatorfabric", "urpx"],
    "Charging impact": ["geisa", "everest", "citrineos", "cds-customer-data", "rtdip", "cds-power-systems-data",
                        "cupid", "opengridfm", "sef", "sogno", "arras", "power-grid-model", "powsybl", "trolie", "urpx"],
    "Charging meters": ["geisa", "everest", "citrineos"],
    "Forecast accuracy": ["rtdip", "openstef", "opensynth", "smart-hems-benchmark"],
    "Substation signals": ["compas", "dynawo", "p-swamp", "ores"],
    "All projects": ["all"],
}

LABELS = {
    "readings_kwh": "Quarter-hour readings (kWh)",
    "reactive_kvar": "Reactive load (kvar)",
    "nominal_kv": "Voltage (kV)",
    "line_milliohm": "Resistance (mΩ)",
    "reactance_milliohm": "Reactance (mΩ)",
    "limit_a": "Current limit (A)",
    "active_limit_kw": "Active limit (kW)",
    "reactive_limit_kvar": "Reactive limit (kvar)",
    "prices_eur_per_mwh": "Hourly prices (€/MWh)",
    "reserve_mwh": "Reserve (MWh)",
    "charge_ma": "Charging current (mA)",
    "history_kwh": "Quarter-hour history (kWh)",
    "reference_scores": "Reference scores",
    "shifted_scores": "Shifted scores",
    "weibull_scale_years": "Weibull scale (years)",
    "weibull_shape": "Weibull shape",
    "cell_mv": "Cell voltage (mV)",
    "cell_ma": "Cell current (mA)",
    "sample_seconds": "Sample period (s)",
    "metadata_age_days": "Metadata age (days)",
    "peaks_a": "Rising peak currents (A)",
    "frequency_hz": "Frequency (Hz)",
    "dip_mv": "Voltage dip (mV)",
    "four_bus_load_pct": "Four-bus load (%)",
    "path_vertices": "Vertices in path",
    "separation_after": "Split after vertex",
    "simulation_steps": "Simulation steps",
    "emulator_intervals": "Emulator intervals",
    "incentive_count": "Incentive programs",
    "hourly_kwh": "Hourly readings (kWh)",
    "hourly_baseline_kwh": "Hourly baseline (kWh)",
    "reply_limit": "Reply limit",
    "reminder_interval_s": "Reminder interval (s)",
    "latency_us": "Sample latencies (µs)",
    "first_isp": "First settlement period",
    "isp_count": "Number of periods",
    "billing_start_day": "Billing start day",
    "span_m": "Conductor span (m)",
    "sag_m": "Conductor sag (m)",
}

SUMMARIES = {
    "ainetus": "Evaluate synthetic episode scores",
    "arras": "Three-phase AC power flow",
    "assetlife": "Model survival and failure probabilities",
    "battery-data-alliance": "Validate a battery cycling trace",
    "cds-customer-data": "Read electricity intervals and reconcile energy",
    "cds-power-systems-data": "Normalize power demand intervals",
    "cds-registration": "Check metadata and coverage",
    "citrineos": "Validate OCPP meter samples",
}


def model(initial=None):
    rows = catalog()
    doc = study.template(["all"])
    graph = compatibility.connections(doc)
    projects = []
    for key, row in rows.items():
        step = graph["steps"][key]
        projects.append(dict(id=key, name=row["name"], scope=row["scope"].replace("-", " ").capitalize(),
                             operation=row["operation"], summary=SUMMARIES.get(key, row["operation"]),
                             memory_mib=row["memory_mib"], fields=step["parameters"],
                             archive_bytes={a: release.release(key, a)["bytes"] for a in PYTHON},
                             consumes=step["consumes"], produces=step["produces"]))
    fields = study.describe(["all"])
    require(fields.keys() == LABELS.keys(), "missing-field-label")
    presets = [dict(label=label, projects=select(keys)) for label, keys in PRESETS.items()]
    return dict(projects=projects, order=graph["order"], presets=presets, fields=fields,
                labels=LABELS, field_order=list(LABELS),
                initial=study.check_study(initial) if initial is not None else study.template(presets[0]["projects"]))


def integrity(text):
    return "sha256-" + b64encode(sha256(text.encode("utf-8")).digest()).decode("ascii")


def render(initial=None):
    folder = HERE / "ui"
    style = (folder / "picker.css").read_text(encoding="utf-8")
    script = (folder / "picker.js").read_text(encoding="utf-8")
    page = (folder / "picker.html").read_text(encoding="utf-8")
    data = encode(model(initial)).decode("ascii").replace("<", r"\u003c").replace(">", r"\u003e")
    require(script.count("/*MODEL*/") == 1, "missing-picker-data")
    script = script.replace("/*MODEL*/", data)
    require("</script" not in script.lower() and "</style" not in style.lower(), "invalid-template")
    policy = (f"default-src 'none'; script-src '{integrity(script)}'; style-src '{integrity(style)}'; "
              "connect-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'")
    return page.replace("{{CSP}}", policy).replace("{{CSS}}", style).replace("{{JS}}", script).encode("utf-8")


def write(path, initial=None):
    path = Path(path).absolute()
    folder = supply.directory(path.parent)
    require(path.suffix == ".html" and not path.exists() and not path.is_symlink(), "fresh-html-file-required")
    data = render(initial)
    with TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "study.html"
        stage.write_bytes(data)
        stage.chmod(0o600)
        os.link(stage, path)
    return dict(bytes=len(data), sha256=sha(data), projects=len(catalog()))
