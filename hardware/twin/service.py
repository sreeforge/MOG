"""Facility API inside the existing authenticated, metered workspace transaction."""
from capacity.store import need
from energy.storage import person
from lfe.catalog import decode
from ..values import digest, fields, hash_value
from . import MAX_BYTES, REVISION, connectors, examples, inspection, model, spatial, supply, tiles, trace

ROOT = "/v1/energy/twin/"
WRITES = tuple(ROOT + k for k in ("replay", "actions", "map", "points", "place", "photo", "hardware",
                                  "mapping", "incorporate", "power", "platform", "distance", "trace", "tiles"))


def _append(f, action, actor, role, env, tx):
    key = env.get("HTTP_IDEMPOTENCY_KEY", "")
    before = env.get("HTTP_X_MOG_HEAD", "")
    need(key and before, 400, "operation-headers")
    try:
        f.append(before, key, action, actor, role)
    except ValueError as exc:
        need(str(exc) not in ("stale-record", "operation-key-conflict"), 409, str(exc))
        raise
    event = next(e for e in f.audit if e["key"] == key)
    tx.audit("twin-" + event["outcome"] + "." + digest(event))


def _post(path, data, actor, env, tx):
    if path == "platform":
        from gridcore import selfcheck

        fields(data, "baseline", "baseline-fields", "reference")
        baseline = None if data["baseline"] is None else hash_value(data["baseline"])
        return selfcheck.inspect(baseline, startup=env.get("mog.startup"), service=env.get("mog.service"),
                                 reference=data.get("reference"))
    if path == "mapping":
        return connectors.bind(data, actor)
    if path == "incorporate":
        return connectors.incorporate(data, actor)
    if path == "actions":
        fields(data, "record action", "exercise-input")
        facility = model.restore(data["record"])
        _append(facility, data["action"], actor, tx.role, env, tx)
        return facility.view()
    if path == "photo":
        fields(data, "record job photo", "photo-fields")
        return model.restore(data["record"]).image(data["job"], data["photo"])
    if path == "distance":
        fields(data, "record start end", "measure-fields")
        f = model.restore(data["record"])
        return spatial.measure(f.site, f.doc["survey"], data["start"], data["end"])
    if path == "place":
        fields(data, "record map", "placement-fields")
        source = data["map"]
        if type(source) is str:
            source = decode(source.encode("utf-8"), MAX_BYTES)
        return model.restore(data["record"]).reframe(source).view()
    facility = model.restore(data)
    if path == "tiles":
        return tiles.envelope(facility)
    if path == "trace":
        return trace.export(facility)
    if path in ("map", "points"):
        result = spatial.features(facility.site, facility.doc["survey"], links=path == "map")
        need(result is not None, 422, "origin-required")
        return result
    if path == "hardware":
        return facility.hardware.record()
    if path == "power":
        plan = facility.doc["power"]
        need(plan is not None, 422, "no-panel")
        variants = [supply.run(facility.site, plan, fault) for fault in supply.cases(plan, facility.site)]
        return dict(basis=facility.head, operational_authority=False, comparisons=variants)
    return facility.view()


def route(tx, env, path, method, payload):
    need(tx.role == "analyst" and tx.initiator == tx.actor, 403, "analyst-required")
    action = path.removeprefix(ROOT)
    if method == "GET":
        if action == "directory":
            value = dict(revision=REVISION, sites=examples.SITES, connectors=connectors.directory(),
                         image_bytes=inspection.MAX_IMAGE_BYTES, image_pixels=inspection.MAX_PIXELS,
                         image_count=inspection.MAX_NOTES, image_cues=inspection.CUES,
                         preview_edge=inspection.PREVIEW, max_bytes=MAX_BYTES, operational_authority=False)
        else:
            key = action.removeprefix("examples/")
            need(key != action and key in examples.SITES, 404, "unknown-route")
            value = model.Facility(examples.example(key)).view()
            action = "example"
    else:
        need(method == "POST" and path in WRITES, 404, "unknown-route")
        value = _post(action, decode(payload, MAX_BYTES), person(tx.tenant, tx.actor), env, tx)
    tx.audit("twin-" + action + "." + digest(value))
    return 200, value, []
