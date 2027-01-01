from copy import deepcopy
import unittest

from capacity import study
from contingency import continuity, journal, model
from agents import context, decision
from lfe.catalog import encode
from review import core, readers


def examples():
    data = study.calculate(study.defaults("constrained"))
    yield "transfer", encode(data), core.digest(data)
    job = journal.Journal(model.parameters())
    list(job.execute())
    yield "outage", b"".join(job.events), job.head
    report = continuity.run()
    yield "loop", encode(report), core.digest(report)
    for profile in ("shared", "east-only", "withdrawn"):
        options = dict(profile=profile, age_s=0)
        example = decision.review(context.fixture(**options), advisor="neighbor")
        yield "shift", encode(dict(settings=options, source={"alternate": False}, review=example)), (
            example["review_sha256"])


def append(case, actor, action, reason, at=101):
    return core.annotate(case, case["head"], actor, at, action, reason)


class Review(unittest.TestCase):
    def setUp(self):
        self.packet = readers.capture(*next(examples()), 100, 150, "writer")
        self.case = self.packet["case"]
        self.binding = self.case["base"]["binding"]

    def test_six_artifacts_replay_and_have_citations(self):
        for kind, raw, expected in examples():
            with self.subTest(kind=kind):
                p = readers.capture(kind, raw, expected, 100, 150, "operator")
                case = p["case"]
                self.assertEqual(p, readers.recover(encode(p), case["head"]))
                brief = core.briefing(case, 101)
                self.assertFalse(brief["operational_authority"])
                self.assertNotIn(b"operator", encode(brief))
                self.assertNotIn("sources", brief)
                self.assertTrue(brief["facts"])
                for fact in brief["facts"]:
                    self.assertTrue(fact["path"])
                    self.assertEqual(fact["result_sha256"], case["base"]["binding"]["result_sha256"])
                graph = core.graph(case)
                ids = [v["id"] for v in graph["vertices"]]
                self.assertEqual(len(ids), len(set(ids)))
                for a, _, b in graph["edges"]:
                    self.assertIn(a, ids)
                    self.assertIn(b, ids)
                with self.assertRaises(ValueError):
                    readers.capture(kind, raw, "a" * 64, 100, 150, "operator")

    def test_no_substitution_of_examples_for_receipts(self):
        from lfe.catalog import decode
        _, raw, expected = list(examples())[3]
        value = decode(raw)
        value["source"] = dict(key="a" * 64, event={"receipts": []})
        with self.assertRaises(ValueError):
            readers.capture("shift", encode(value), expected, 100, 150, "operator")

    def test_incomplete_or_changed_report(self):
        job = journal.Journal(model.parameters())
        with self.assertRaises(ValueError):
            readers.capture("outage", job.events[0], job.head, 5, 15, "x")
        value = self.packet["artifact"]
        value["result"]["demand_kw"] = 100
        with self.assertRaises(ValueError):
            readers.capture("transfer", encode(value), core.digest(value), 5, 10, "x")

    def test_no_silent_mutation_identity_or_rank_change(self):
        one = append(self.case, "p", "propose", "retain-for-study")
        self.assertEqual(self.case["notes"], [])
        with self.assertRaises(ValueError):
            append(one, "p", "respond", "agree")
        with self.assertRaises(ValueError):
            append(one, "q", "propose", "dismiss")
        with self.assertRaises(ValueError):
            core.annotate(one, self.case["head"], "q", 102, "respond", "agree")
        note = append(one, "p", "note", "limitations")
        two = append(note, "q", "respond", "challenge")
        self.assertEqual(two["notes"][-1]["responds_to"], 1)
        self.assertEqual(two["base"], self.case["base"])
        self.assertIn(["note/3", "responds-to", "note/1"], core.graph(two)["edges"])
        self.assertEqual(two, core.restore(self.binding, two, two["head"]))
        with self.assertRaises(ValueError):
            append(two, "q", "respond", "agree")
        with self.assertRaises(ValueError):
            append(two, "p", "approve", "dispatch")

    def test_expiry_uses_half_open_interval_and_preserves_history(self):
        one = append(self.case, "p", "propose", "retain-for-study")
        self.assertEqual(core.briefing(one, 149)["current_holds"], [])
        stale = core.briefing(one, 150)
        self.assertEqual(stale["at_capture"], [])
        self.assertEqual(stale["current_holds"], [["artifact", "stale"]])
        with self.assertRaises(ValueError):
            append(one, "q", "respond", "agree", 150)
        changed = append(one, "q", "respond", "challenge", 150)
        with self.assertRaises(ValueError):
            append(changed, "q", "propose", "retain-for-study", 151)
        append(changed, "q", "propose", "request-evidence", 151)
        with self.assertRaises(ValueError):
            core.briefing(changed, 149)
        self.assertFalse(one["base"]["holds"])

    def test_withdrawal_and_conflicting_sources(self):
        items = [core.source(k, "v1", "estimate", 10, 20, state) for k, state in
                 (("a", "present"), ("b", "conflict"), ("c", "unknown"), ("d", "missing"))]
        case = core.open_case(self.binding, items, 9, "p", "t")
        self.assertEqual(7, len(case["base"]["holds"]))
        changed = append(case, "q", "withdraw", "a", 11)
        self.assertEqual(core.briefing(changed, 11)["current_holds"],
                         [["a", "withdrawn"], ["b", "conflict"], ["c", "unknown"], ["d", "missing"]])
        with self.assertRaises(ValueError):
            append(changed, "p", "withdraw", "a", 12)
        with self.assertRaises(ValueError):
            core.open_case(self.binding, items * 2, 9, "p", "t")

    def test_outbox_stable_and_does_not_contain_people_or_payloads(self):
        updated = append(self.case, "other", "note", "independent-check")
        events = list(core.events(updated))
        self.assertEqual(events, list(core.events(updated)))
        self.assertEqual(len(events), 2)
        self.assertEqual(events[1]["data"]["previous"], events[0]["id"])
        self.assertEqual(events[-1]["id"], updated["head"])
        self.assertEqual(events[-1]["time"], "1970-01-01T00:01:41Z")
        self.assertEqual(events[0]["specversion"], "1.0")
        for term in (b"other", b"writer", b"demand_kw", b"headroom"):
            self.assertNotIn(term, encode(events))

    def test_edit_truncation_bad_clock_and_length(self):
        original = append(self.case, "person", "note", "assumptions")
        for changed in ("note", "binding", "time", "truncate"):
            case = deepcopy(original)
            if changed == "note":
                case["notes"][0]["actor"] = "other"
            if changed == "binding":
                case["base"]["binding"]["facts"] = []
            if changed == "time":
                case["notes"][0]["at"] = True
            if changed == "truncate":
                case["notes"].pop()
            with self.assertRaises(ValueError):
                readers.recover(encode(dict(self.packet, case=case)), original["head"])
        case = self.case
        for _ in range(core.MAX_NOTES):
            case = append(case, "a", "note", "assumptions")
        with self.assertRaises(ValueError):
            append(case, "b", "note", "limitations")
        with self.assertRaises(ValueError):
            readers.recover(b'{"case":0,"case":0}', original["head"])

    def test_capture_time_hold_survives_a_clock_change(self):
        s = core.source("report", "v1", "estimate", 20, 40)
        case = core.open_case(self.binding, [s], 15, "writer", "case")
        view = core.briefing(case, 25)
        self.assertEqual(view["at_capture"], [["report", "future"]])
        self.assertEqual(view["current_holds"], [])
        self.assertEqual(view["status"], "needs-evidence")
        with self.assertRaisesRegex(ValueError, "evidence-held"):
            append(case, "planner", "propose", "retain-for-study", 25)
        append(case, "planner", "propose", "request-evidence", 25)

    def test_lineage_tracks_transactions_with_stable_non_personal_references(self):
        from uuid import UUID
        from review import lineage
        one = append(self.case, "human-one", "propose", "dismiss")
        two = append(one, "human-two", "respond", "challenge", 105)
        result = list(lineage.events(two))
        self.assertEqual(len(result), 6)
        self.assertEqual(result[:4], list(lineage.events(one)))
        self.assertNotIn(b"human-one", encode(result))
        self.assertNotIn(b"challenge", encode(result))
        self.assertNotIn(b"writer", encode(result))
        self.assertEqual(len({x["run"]["runId"] for x in result}), 3)
        for i in range(0, 6, 2):
            start, finish = result[i:i + 2]
            self.assertEqual(start["eventType"], "START")
            self.assertEqual(finish["eventType"], "COMPLETE")
            self.assertEqual(start["run"], finish["run"])
            self.assertEqual(UUID(start["run"]["runId"]).version, 5)
            self.assertEqual(start["inputs"], finish["inputs"])
            if i:
                self.assertEqual(start["inputs"], result[i - 1]["outputs"])
            self.assertEqual(start["outputs"], [])
        self.assertEqual(result[-1]["outputs"][0]["name"], "revision/" + two["head"])
