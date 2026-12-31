"""Synthetic accounts must conserve energy and bind every observation and order."""
from copy import deepcopy
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lfe import events, study
from lfe.catalog import decode, encode, sha
from markets import book, review
from markets import __main__ as cli
from tests.lfe_fixtures import fixed, observations


def sample(**changes):
    fields = dict(area="IN", zone="Asia/Kolkata", day="2026-12-31", interval_minutes=15)
    return book.template(**dict(fields, **changes))


def source(*names):
    doc = study.template(list(names) or ["cds-customer-data", "rtdip"])
    return doc, observations(doc)


class MarketTests(TestCase):
    def test_each_reader_or_both_counts_the_same_synthetic_energy_once(self):
        for names in (["cds-customer-data"], ["rtdip"], ["cds-customer-data", "rtdip"]):
            doc, rows = source(*names)
            result = book.reconcile(sample(), doc, reversed(rows))
            key, _ = events.pack(names, rows, study=doc)
            self.assertEqual(result["source"]["comparison_sha256"], key)
            self.assertEqual(result["source"]["meters"], names)
            self.assertEqual(result["source"]["original_start_epoch"], 1735689600 if "rtdip" in names else None)
            self.assertEqual(result["totals"]["meter_kwh"], 1800)
            self.assertEqual(result["totals"]["net_import_cost_micro"], 90000000)
            self.assertEqual([r["imbalance_kwh"] for r in result["periods"]], [-30, 0, 30, 0])
            self.assertFalse(result["operational_authority"])
            self.assertEqual(result["review"]["status"], "not-assessed")
            self.assertEqual(result, book.reconcile(sample(), doc, rows))

    def test_resolution_change_preserves_quarters_or_explicitly_allocates_them(self):
        doc, rows = source()
        for step, profile in [(15, [420, 450, 480, 450]), (30, [870, 930]), (60, [1800])]:
            result = book.reconcile(sample(interval_minutes=step), doc, rows)
            self.assertEqual([row["meter_kwh"] for row in result["periods"]], profile)
            self.assertEqual(result["mapping"], "scenario-relabel")
        plan = sample(interval_minutes=5)
        plan["five_minute_kwh"][:3] = [15, 0, 405]
        result = book.reconcile(plan, doc, rows)
        self.assertEqual(result["mapping"], "scenario-five-minute-split")
        self.assertEqual([p["meter_kwh"] for p in result["periods"]], plan["five_minute_kwh"])
        # Moving 1 kWh into another quarter preserves only the hourly total.
        plan["five_minute_kwh"][2] -= 1
        plan["five_minute_kwh"][3] += 1
        with self.assertRaisesRegex(ValueError, "five-minute-energy-mismatch"):
            book.reconcile(plan, doc, rows)

    def test_cost_signs_units_rights_and_availability(self):
        for layout in ("nodal", "zonal"):
            plan = sample(layout=layout, interval_minutes=60)
            plan["orders"][0].update(day_ahead_kwh=2000, day_ahead_milli_per_mwh=55000,
                                     intraday_delta_kwh=-100, intraday_milli_per_mwh=-20000,
                                     balancing_milli_per_mwh=60000, right_kwh=80, source_milli_per_mwh=57000,
                                     capacity_kw=1200, capacity_milli_per_mw_period=3000,
                                     reserve_kw=300, reserve_milli_per_mw_period=4000)
            totals = book.reconcile(plan, *source())["totals"]
            self.assertEqual(totals, dict(meter_kwh=1800, day_ahead_kwh=2000, intraday_delta_kwh=-100,
                                          scheduled_kwh=1900, imbalance_kwh=-100, day_ahead_micro=110000000,
                                          intraday_micro=2000000, balancing_micro=-6000000,
                                          right_credit_micro=-160000, capacity_credit_micro=3600000,
                                          reserve_credit_micro=1200000, net_import_cost_micro=101360000))
            plan["orders"][0].update(balancing_milli_per_mwh=-60000, source_milli_per_mwh=53000)
            result = book.reconcile(plan, *source())
            self.assertEqual(result["totals"]["net_import_cost_micro"], 113040000)

    def test_crosses_repeated_clock_hour_in_elapsed_time(self):
        plan = sample(area="GB-GBN", zone="Europe/London", day="2026-10-25",
                      interval_minutes=30, first_period=4)
        result = book.reconcile(plan, *source())
        a, b = result["periods"]
        self.assertEqual(a["local_start"], "2026-10-25T01:30+01:00")
        self.assertEqual(b["local_start"], "2026-10-25T01:00+00:00")
        self.assertEqual(a["utc_end"], b["utc_start"])
        self.assertEqual(b["meter_kwh"], 930)
        with self.assertRaisesRegex(ValueError, "hour-outside-day"):
            sample(first_period=94)

    def test_missing_duplicate_or_edited_meter_and_non_meter_records_are_refused(self):
        doc, rows = source("rtdip", "cds-customer-data", "sogno")
        with self.assertRaisesRegex(ValueError, "interval-meter-required"):
            book.reconcile(sample(), *source("sogno"))
        for invalid in (rows[1:], rows + rows[:1], rows[:-1]):
            with self.assertRaises(ValueError):
                book.reconcile(sample(), doc, invalid)
        for row in rows:
            changed = deepcopy(row)
            changed["result"]["extra"] = 1
            changed.pop("record_sha256")
            changed["record_sha256"] = sha(encode(changed))
            with self.assertRaises(ValueError):
                book.reconcile(sample(), doc, [changed if r is row else r for r in rows])

    def test_closed_book_and_order_schemas(self):
        for change in (dict(mode="operational"), dict(clock_sha256="0" * 64), dict(operational_authority=0),
                       dict(execute=False), dict(orders=[]), dict(first_period=True), dict(first_period=0),
                       dict(currency="usd"), dict(currency="EU"), dict(currency="UŚD"),
                       dict(delivery={}), dict(layout="other"), dict(five_minute_kwh=[0])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                book.validate(dict(sample(), **change))
        for change in (dict(day_ahead_kwh=True), dict(day_ahead_kwh=1.0), dict(utc_start="2026-12-31T00:00Z"),
                       dict(intraday_delta_kwh=-451), dict(right_kwh=1), dict(unknown=3),
                       dict(capacity_kw=14401), dict(reserve_kw=-1), dict(balancing_milli_per_mwh=100000001)):
            plan = sample()
            plan["orders"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                book.validate(plan)
        plan = sample()
        plan["orders"].reverse()
        with self.assertRaisesRegex(ValueError, "invalid-period-order"):
            book.validate(plan)
        plan = sample(interval_minutes=5)
        plan["five_minute_kwh"][2] = True
        with self.assertRaisesRegex(ValueError, "invalid-five-minute"):
            book.validate(plan)

    def test_recomputation_checks_all_signs_types_and_review_metadata(self):
        plan = sample()
        answer = book.reconcile(plan, *source())
        self.assertEqual(book.verify(answer, deepcopy(answer))["status"], "recomputed-match")
        for path, value in [("review.status", "approved"), ("operational_authority", 0),
                            ("totals.net_import_cost_micro", 90000000.0), ("source.meters", []),
                            ("account_sha256", "a" * 64)]:
            altered = deepcopy(answer)
            obj = altered
            for key in path.split(".")[:-1]:
                obj = obj[key]
            obj[path.split(".")[-1]] = value
            with self.assertRaisesRegex(ValueError, "market-account-mismatch"):
                book.verify(answer, altered)
        plan["orders"][0]["day_ahead_milli_per_mwh"] += 1
        with self.assertRaisesRegex(ValueError, "market-account-mismatch"):
            book.verify(book.reconcile(plan, *source()), answer)

    def test_human_review_scope_never_implies_authorization(self):
        self.assertEqual(len(review.EU), 27)
        for area, term in [("US", "nerc-cip"), ("IN", "cea-power-sector"), ("GB", "identify-uk"),
                           ("GB-NIR", "northern-ireland"), ("GB-GBN", "great-britain"),
                           ("JP", "local-authority")] + [(area, "national-nis2") for area in review.EU]:
            result = review.review(area)
            self.assertTrue(any(k.startswith(term) for k in result["review_required"]))
            self.assertEqual(result["status"], "not-assessed")
            self.assertFalse(result["operational_authority"])
        self.assertNotIn("great-britain-ofgem-oes", review.review("GB-NIR")["review_required"])
        for area in ("NO", "GB", "CH"):
            self.assertNotIn("national-nis2-implementation", review.review(area)["review_required"])
        with self.assertRaises(ValueError):
            review.review("XX")


class MarketCommands(TestCase):
    def test_examples_templates_calendar_and_scopes(self):
        def run(*args):
            return cli.run(cli.arguments(list(args)), BytesIO())
        self.assertEqual(len(run("zones")["areas"]), 249)
        self.assertEqual(run("review", "--area", "IN"), review.review("IN"))
        examples = run("examples")["examples"]
        self.assertEqual(len(examples), 9)
        for name in examples:
            args = ["--example", name, "--day", "2026-12-31"]
            plan = run("template", *args)
            calendar = run("calendar", *args)
            result = book.reconcile(plan, *source())
            self.assertEqual(result["totals"]["meter_kwh"], 1800)
            self.assertEqual(result["periods"][0]["utc_start"], calendar["periods"][0]["utc_start"])
        args = ["--area", "IN", "--zone", "Asia/Kolkata", "--day", "2026-12-31", "--minutes", "15"]
        self.assertEqual(run("template", *args), sample())
        for bad in (["zones", "--unknown"], ["calendar", *args[:-2]], ["review", "--area", "ZZ"],
                    ["template", "--example", "india", "--day", "2026-12-31", "--currency", "USD"]):
            with self.assertRaises(ValueError):
                run(*bad)

    def test_existing_journal_and_stream_agree_without_publishing(self):
        doc, rows = source()
        raw = b"".join(encode(r) + b"\n" for r in rows)
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            plan, study_file, report, db = [root / name for name in ("book", "study", "account", "db")]
            study_file.write_bytes(encode(doc))
            plan.write_bytes(encode(sample()))
            with events.local(db) as journal:
                key = journal.enqueue(doc["projects"], rows, study=doc)["event_id"]
                pending = journal.pending()
            direct = ["--book", str(plan), "--study", str(study_file)]
            stored = ["--book", str(plan), "--database", str(db), "--event", key]
            answer = cli.run(cli.arguments(["reconcile", *direct]), BytesIO(raw))
            self.assertEqual(cli.run(cli.arguments(["reconcile", *stored]), BytesIO()), answer)
            report.write_bytes(encode(answer))
            checked = cli.run(cli.arguments(["verify", *stored, "--report", str(report)]), BytesIO())
            self.assertEqual(checked["account_sha256"], answer["account_sha256"])
            with events.local(db, existing=True) as journal:
                self.assertEqual(journal.pending(), pending)
                other = journal.enqueue(["rtdip"], fixed(["rtdip"]))["event_id"]
                with self.assertRaisesRegex(ValueError, "market-study-required"):
                    book.from_journal(sample(), journal, other)
            for opts in (stored[:-2], direct + ["--event", key], stored[:-1] + ["f" * 64]):
                with self.assertRaises(ValueError):
                    cli.run(cli.arguments(["reconcile", *opts]), BytesIO(raw))
            for value in (b'{"a":1,"a":2}', b" " * 32769):
                plan.write_bytes(value)
                with self.assertRaises(ValueError):
                    cli.run(cli.arguments(["reconcile", *direct]), BytesIO(raw))

    def test_invalid_invocation_withholds_output(self):
        with patch("sys.stdout", new=StringIO()) as out, patch("sys.stderr", new=StringIO()) as err:
            self.assertEqual(cli.main(["review", "--area", "sensitive-input"]), 2)
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(decode(err.getvalue().encode()), dict(status="withheld", error="invalid-area"))
