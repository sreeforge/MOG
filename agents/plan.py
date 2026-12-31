"""A closed, immutable input for the same review in a suspended Kubernetes Job."""
from lfe.catalog import decode, encode, require, sha
from . import context, decision

MAX_PLAN = 384 * 1024
FOLDER = "/opt/mog-input"
FILENAME = "plan.json"
VERSION = "mog.agent-job/v1"


def prepare(*, event=None, alternate=False, profile="shared", age_s=0, advisor=None, requests=None, trial=None):
    if advisor is None and requests is None:
        advisor = "neighbor"
    inputs = dict(event=event, alternate=alternate, profile=profile, age_s=age_s,
                  advisor=advisor, requests=requests, trial=trial)
    expected = calculate(inputs)["review_sha256"]
    data = encode(dict(revision=VERSION, inputs=inputs, expected=expected))
    require(len(data) <= MAX_PLAN, "plan-too-large")
    return data


def calculate(inputs):
    require(type(inputs) is dict and set(inputs) ==
            {"event", "alternate", "profile", "age_s", "advisor", "requests", "trial"}, "invalid-plan")
    event = inputs["event"]
    settings = dict(profile=inputs["profile"], age_s=inputs["age_s"])
    if inputs["trial"] is not None:
        from .evaluate import trial

        require(event is None and inputs["alternate"] is False and inputs["profile"] == "shared"
                and type(inputs["age_s"]) is int and inputs["age_s"] == 0, "trial-is-fixed")
        frame = trial(inputs["trial"])
    elif event is None:
        frame = context.fixture(alternate=inputs["alternate"], **settings)
    else:
        require(inputs["alternate"] is False and type(event) is dict
                and set(event) == {"key", "value"}, "invalid-plan-source")
        frame = context.from_event(event["key"], encode(event["value"]), **settings)
    return decision.review(frame, advisor=inputs["advisor"], requests=inputs["requests"])


def execute(raw, fingerprint):
    require(sha(raw) == fingerprint, "wrong-job-input")
    doc = decode(raw, MAX_PLAN)
    require(type(doc) is dict and set(doc) == {"revision", "inputs", "expected"}
            and doc["revision"] == VERSION and encode(doc) == raw, "invalid-job")
    result = calculate(doc["inputs"])
    require(result["review_sha256"] == doc["expected"], "different-job-output")
    return result
