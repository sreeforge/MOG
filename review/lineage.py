"""Project verified evidence transactions to OpenLineage 2-0-2 RunEvents. No transport."""
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from .core import digest

SCHEMA = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
PRODUCER = "https://github.com/sreeforge/MOG/tree/main/review"


def case_namespace(base):
    return "urn:mog:synthetic:review:" + digest([base["scope"], digest(base)])


def events(case):
    """A start and completion represent a single atomic record, never a solver execution."""
    base = case["base"]
    binding = base["binding"]
    namespace = case_namespace(base)

    def resource(kind, checksum):
        return dict(namespace=namespace, name=kind + "/" + checksum)

    inputs = [resource("model", binding["model_sha256"]), resource("result", binding["result_sha256"])]
    inputs.extend(resource("assertion", digest(s)) for s in base["sources"])
    if binding["kind"] == "energy-evidence":
        # Join the previous case's COMPLETE output by both namespace and name.
        for vertex in binding["vertices"]:
            if vertex["id"] == "original":
                inputs.append(dict(namespace=vertex["namespace"], name="revision/" + vertex["sha256"]))
            elif vertex["id"] in ("ac", "economic"):
                inputs.append(resource(vertex["id"] + "-report", vertex["sha256"]))
    for i, record in enumerate([base, *case["notes"]]):
        stamp = record["at"] if i else base["captured"]
        key = digest(record)
        run_id = str(uuid5(NAMESPACE_URL, namespace + "/" + key))
        event = dict(schemaURL=SCHEMA, producer=PRODUCER,
                     eventTime=datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                     job=dict(namespace=namespace, name="record-review.v1" if i else "capture-case.v1"),
                     run=dict(runId=run_id), inputs=inputs)
        yield dict(event, eventType="START", outputs=[])
        outputs = [resource("revision", key)]
        yield dict(event, eventType="COMPLETE", outputs=outputs)
        inputs = outputs
