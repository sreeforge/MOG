"""Fixed, aggregate-only Prometheus text for a private, local collector."""
from lfe.catalog import require

# Non-cumulative upper bounds for successful responses, plus one overflow bin.
# These belong to private samples. Keep the original scrape format unchanged.
SAMPLE = "mog.service-sample/v1"
BOUNDS_MS = (10, 25, 50, 100, 250, 500, 1000, 2000, 5000)
GAUGES = (("live", "live"), ("ready", "ready"), ("draining", "draining"),
          ("active", "active_requests"))
COUNTERS = (("requests", "requests"), ("client_errors", "client_errors"),
            ("server_errors", "server_errors"), ("delivery_errors", "delivery_errors"),
            ("storage_failures", "storage_failures"), ("overloaded", "capacity_refusals"))


def number(value):
    require(type(value) is int and value >= 0, "invalid-counter")
    return value


def prometheus(snapshot):
    """Prometheus text 0.0.4, no labels, timestamps, arbitrary strings or default zeros."""
    require(snapshot["revision"] == "mog.service-status/v1", "unknown-status")
    lines = []

    def emit(name, value, kind="gauge"):
        key = "mog_service_" + name
        lines.extend([f"# TYPE {key} {kind}", f"{key} {value}"])

    for key, name in GAUGES:
        value = snapshot[key]
        if key == "active":
            number(value)
        else:
            require(type(value) is bool, "invalid-flag")
        emit(name, int(value))
    for key, name in COUNTERS:
        emit(name + "_total", number(snapshot[key]), "counter")
    seconds, millis = divmod(number(snapshot["duration_ms"]), 1000)
    emit("request_duration_seconds_total", f"{seconds}.{millis:03d}", "counter")
    if snapshot["check_age_s"] is not None:
        emit("storage_check_age_seconds", number(snapshot["check_age_s"]))
    storage = snapshot["storage"]
    if storage.get("backend") == "sqlite":
        for key, name in [("workspace_bytes", "workspace_bytes"), ("free_bytes", "volume_free_bytes")]:
            if key in storage:
                emit(name, number(storage[key]))
    return "\n".join(lines) + "\n"
