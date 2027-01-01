"""One offline application surface shared by both authenticated workspace backends."""
import re

from capacity.store import need
from energy import storage
from lfe.catalog import decode
from . import assurance, bridge, onboard, training, workflow
from .values import MAX_INPUT, digest, fields

ROOT = "/v1/energy/hardware/"
OPERATION = ROOT + "actions"
COMPARISON = ROOT + "compare"
MAX_PAIR = 2 * MAX_INPUT + 128
WRITES = (ROOT + "replay", ROOT + "import", ROOT + "study", OPERATION, COMPARISON)


def route(tx, env, path, method, payload):
    # Reuse the existing host identity, grant, budget, CSRF, transaction and audit.
    need(tx.role == "analyst" and tx.initiator == tx.actor, 403, "analyst-required")
    if method == "GET":
        if path == ROOT + "catalog":
            tx.audit("hardware-catalog")
            return 200, training.directory(), []
        if path == ROOT + "example":
            trial = workflow.Trial(training.load("station"))
        else:
            key = path.removeprefix(ROOT + "examples/")
            need(key != path and key in training.LESSONS, 404, "unknown-route")
            trial = workflow.Trial(training.load(key))
    else:
        need(method == "POST" and path in WRITES, 404, "unknown-route")
        if path == COMPARISON:
            data = fields(decode(payload, MAX_PAIR), "baseline candidate", "comparison-fields")
            comparison = assurance.compare(workflow.restore(data["baseline"]),
                                           workflow.restore(data["candidate"]))
            tx.audit("hardware-comparison." + comparison["receipt"])
            return 200, comparison, []
        data = decode(payload, MAX_INPUT)
        if path == ROOT + "study":
            fields(data, "id head end", "study-projection")
            uid = data["id"]
            need(type(uid) is str and re.fullmatch("[a-f0-9]{32}", uid), 422, "case-id")
            package = storage.read(tx, uid)
            need(data["head"] == package["case"]["head"], 409, "stale-head")
            trial = workflow.Trial(bridge.projection(package["artifact"], data["end"]))
            tx.audit("hardware-study." + trial.site.hash, uid)
        elif path == ROOT + "import":
            trial = workflow.Trial(onboard.convert(data))
        elif path == ROOT + "replay":
            trial = workflow.restore(data)
        else:
            fields(data, "record action", "rehearsal")
            trial = workflow.restore(data["record"])
            key = env.get("HTTP_IDEMPOTENCY_KEY", "")
            before = env.get("HTTP_X_MOG_HEAD", "")
            actor = storage.person(tx.tenant, tx.actor)
            need(key and before, 400, "operation-headers")
            try:
                trial.append(before, key, data["action"], actor, tx.role)
            except ValueError as err:
                need(str(err) not in ("operation-key-conflict", "stale-record"), 409, str(err))
                raise
            event = next(e for e in trial.audit if e["key"] == key)
            # An expected policy refusal is a recorded simulation outcome, not a lost HTTP request.
            tx.audit("hardware-" + event["outcome"] + "." + digest(event))
    value = trial.view()
    tx.audit("hardware-" + path.removeprefix(ROOT) + "." + value["report_sha256"])
    return 200, value, []
