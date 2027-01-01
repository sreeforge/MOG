"""Finite, replayable job transcripts. No daemon, credentials or writable state."""
from electrical.radial import Withheld
from lfe.catalog import decode, encode, require
from . import model, study

MAX_BYTES = 384 * 1024
MAX_LINE = 4096
MAX_ATTEMPTS = 2
MAX_EVENTS = 2 + MAX_ATTEMPTS * (model.SAMPLES + 3)
RESPONSES = {
    "acknowledge": ("limitations-read",),
    "challenge": ("assumptions", "numerical-evidence", "dependencies"),
    "defer": ("independent-check", "missing-evidence"),
}
FAILURES = ("dependency", "screen", "numerical-check", "calculation")
IN_PROGRESS = ("started", "screened", "sample")


class Journal:
    """A single study with one optional manual rerun. State describes observed events."""
    def __init__(self, request):
        self.plan = model.snapshot(request)
        self.study_id = model.digest(self.plan)
        self.events = []
        self.head = None
        self.attempt = 0
        self.rows = []
        self.work = []
        self.result = None
        self._append("submitted", request=self.plan["request"], study_sha256=self.study_id,
                     samples=model.SAMPLES, revision=model.REVISION)

    def _append(self, kind, **data):
        event = dict(sequence=len(self.events), previous_sha256=self.head, attempt=self.attempt,
                     kind=kind, data=data)
        head = model.digest(event)
        line = encode(dict(event, sha256=head)) + b"\n"
        require(len(line) <= MAX_LINE and len(self.events) < MAX_EVENTS, "transcript-limit")
        self.events.append(line)
        self.head, self.state = head, kind
        return line

    def _start(self, retry):
        allowed = (*IN_PROGRESS, "withheld") if retry else ("submitted",)
        require(self.state in allowed and self.attempt < MAX_ATTEMPTS, "start-not-allowed")
        self.attempt += 1
        self.rows, self.work = [], []
        return self._append("started", retry=retry)

    def _screen(self):
        require(self.state == "started", "unexpected-screen")
        self.work = [(case, study.screen(case)) for case in model.cases(self.plan)]
        require(len(self.work) == model.SAMPLES, "screen-count")
        return self._append("screened", count=len(self.work), screen_sha256=model.digest(self.work))

    def _sample(self, measured):
        require(self.state in ("screened", "sample") and len(self.rows) < model.SAMPLES,
                "unexpected-sample")
        case, screen = self.work[len(self.rows)]
        row = study.evaluate(self.plan, case, screen, measured)
        line = self._append("sample", index=len(self.rows), case_sha256=row["case_sha256"],
                            row_sha256=model.digest(row), measured=measured)
        self.rows.append(row)
        return line

    def _finish(self):
        require(self.state == "sample", "unexpected-completion")
        result = study.result(self.plan, self.rows)
        line = self._append("completed", result_sha256=model.digest(result))
        self.result = result
        return line

    def _fail(self, reason):
        require(self.state in IN_PROGRESS and reason in FAILURES, "invalid-failure")
        return self._append("withheld", reason=reason)

    def execute(self, *, retry=False, solver=None):
        """Stream progress. Never release a report until every check completes."""
        start = self._start(retry)
        yield from self.events[:-1]
        yield start
        try:
            yield self._screen()
            for case, _ in self.work:
                measured = None
                if self.plan["method"]["native"] and case["grid"]["data"]["source"]:
                    if solver is None:
                        raise Withheld("missing-isolated-worker")
                    measured = solver(case["grid"], self.plan)
                yield self._sample(measured)
            yield self._finish()
        except Exception as exc:
            # Neither exception messages nor user data are diagnostic output.
            if self.state == "started":
                reason = "screen"
            elif isinstance(exc, ImportError) or (
                    type(exc) is Withheld and str(exc).startswith(("missing-", "unsupported-"))):
                reason = "dependency"
            else:
                reason = "numerical-check" if isinstance(exc, ValueError) else "calculation"
            yield self._fail(reason)

    def review(self, decision, reason, result_sha256):
        require(self.state == "completed" and type(decision) is str
                and reason in RESPONSES.get(decision, ())
                and result_sha256 == model.digest(self.result), "invalid-review")
        return self._append("reviewed", decision=decision, reason=reason, actor="local-reviewer",
                            result_sha256=result_sha256, authenticated=False,
                            engineering_signoff=False, operational_authority=False)

    def status(self):
        data = decode(self.events[-1])["data"]
        return dict(study_sha256=self.study_id, head_sha256=self.head, request=self.plan["request"],
                    observed=self.state, attempt=self.attempt, samples_seen=len(self.rows),
                    samples_expected=model.SAMPLES, report_available=self.result is not None,
                    result_sha256=data.get("result_sha256"), reason=data.get("reason"),
                    decision=data.get("decision"), authenticated=False, operational_authority=False)

    def _replay(self, kind, data):
        # Recompute local evidence. Only a measured projection, failure category
        # or human disposition can be supplied by a later event.
        if kind == "started":
            return self._start(self.attempt > 0)
        if kind == "screened":
            return self._screen()
        if kind == "sample":
            return self._sample(data["measured"])
        if kind == "completed":
            return self._finish()
        if kind == "withheld":
            return self._fail(data["reason"])
        if kind == "reviewed":
            return self.review(data["decision"], data["reason"], data["result_sha256"])
        raise ValueError("unknown-event")


def restore(raw, head=None):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES and raw.endswith(b"\n")
            and raw.count(b"\n") <= MAX_EVENTS, "invalid-transcript")
    lines = raw.splitlines(keepends=True)
    first = decode(lines[0], MAX_LINE)
    job = Journal(first["data"]["request"])
    require(lines[0] == job.events[0], "different-submission")
    for line in lines[1:]:
        event = decode(line, MAX_LINE)
        require(job._replay(event["kind"], event["data"]) == line, "different-event")
    require(head is None or head == job.head, "wrong-checkpoint")
    return job
