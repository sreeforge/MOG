"""Exercise market clocks without relying on the host timezone or today's date."""
from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from markets import clock


class CalendarTests(TestCase):
    def check_grid(self, grid, count):
        rows = grid["periods"]
        self.assertEqual(len(rows), count)
        self.assertEqual(grid["count"], count)
        self.assertEqual(grid["minutes"], count * grid["interval_minutes"])
        self.assertEqual([r["number"] for r in rows], list(range(1, count + 1)))
        self.assertEqual(len({r["utc_start"] for r in rows}), count)
        for i, row in enumerate(rows):
            a, b = [datetime.fromisoformat(row[k].replace("Z", "+00:00")) for k in ("utc_start", "utc_end")]
            self.assertEqual(b - a, timedelta(minutes=grid["interval_minutes"]))
            self.assertEqual(a, datetime.fromisoformat(row["local_start"]))
            self.assertEqual(b, datetime.fromisoformat(row["local_end"]))
            if i:
                self.assertEqual(rows[i - 1]["utc_end"], row["utc_start"])
                self.assertEqual(rows[i - 1]["local_end"], row["local_start"])

    def test_complete_clock_directory(self):
        info = clock.directory()
        self.assertEqual((info["tzdb"], len(info["areas"])), ("2026f", 249))
        self.assertEqual(sum(map(len, info["areas"].values())), 418)
        self.assertEqual([key for key, names in info["areas"].items() if not names], ["BV", "HM"])
        info["areas"]["IN"].clear()
        self.assertEqual(clock.directory("IN")["areas"]["IN"], ["Asia/Kolkata"])

    def test_every_clock_and_both_ends_of_the_window(self):
        for area, names in clock.directory()["areas"].items():
            for zone in names or ["UTC"]:
                for day in ("2024-01-01", "2035-12-31"):
                    result = clock.calendar(area, zone, day, 30)
                    self.assertEqual(result["periods"][0]["local_start"][:10], day)
                    self.assertEqual(result["count"], 48)

    def test_british_clock_change_days_retain_both_occurrences(self):
        spring = clock.calendar("GB-GBN", "Europe/London", "2026-03-29", 30)
        self.check_grid(spring, 46)
        self.assertEqual(spring["periods"][2]["local_start"], "2026-03-29T02:00+01:00")
        fall = clock.calendar("GB-NIR", "Europe/London", "2026-10-25", 30)
        self.check_grid(fall, 50)
        self.assertEqual([row["local_start"] for row in fall["periods"][2:5:2]],
                         ["2026-10-25T01:00+01:00", "2026-10-25T01:00+00:00"])

    def test_unusual_shifts_are_not_assumed_to_last_an_hour(self):
        self.check_grid(clock.calendar("AU", "Australia/Lord_Howe", "2026-04-05", 30), 49)
        self.check_grid(clock.calendar("AU", "Australia/Lord_Howe", "2026-10-04", 30), 47)
        with self.assertRaisesRegex(ValueError, "partial-market-period"):
            clock.calendar("AU", "Australia/Lord_Howe", "2026-10-04", 60)
        self.check_grid(clock.calendar("AQ", "Antarctica/Troll", "2026-03-29", 60), 22)

    def test_skipped_midnight_and_repeated_midnight_meet_the_previous_day(self):
        for area, zone, day, before, hours in [
            ("EG", "Africa/Cairo", "2026-04-24", "2026-04-23", 23),
            ("CU", "America/Havana", "2025-11-02", "2025-11-01", 25),
        ]:
            first = clock.calendar(area, zone, before, 60)
            second = clock.calendar(area, zone, day, 60)
            self.check_grid(second, hours)
            self.assertEqual(first["periods"][-1]["utc_end"], second["periods"][0]["utc_start"])

    def test_local_and_fixed_clocks_and_different_day_starts(self):
        self.check_grid(clock.calendar("US", "America/New_York", "2026-03-08", 5), 276)
        self.check_grid(clock.calendar("US", "UTC-05:00", "2026-03-08", 5), 288)
        self.check_grid(clock.calendar("US", "America/New_York", "2026-03-07", 15, "06:00"), 92)
        self.check_grid(clock.calendar("FR", "Europe/Paris", "2026-10-25", 15), 100)
        india = clock.calendar("IN", "Asia/Kolkata", "2026-01-01", 15)
        self.check_grid(india, 96)
        self.assertEqual(india["periods"][0]["utc_start"], "2025-12-31T18:30Z")
        nepal = clock.calendar("NP", "Asia/Kathmandu", "2024-02-29", 60)
        self.assertEqual(nepal["periods"][0]["utc_start"], "2024-02-28T18:15Z")
        self.check_grid(clock.calendar("NZ", "UTC+12:45", "2035-12-31", 5, "23:59"), 288)

    def test_refuse_unknown_area_zone_bad_day_and_invalid_resolutions(self):
        for params in (dict(area="IN"), dict(area="ZZ"), dict(zone="../localtime"), dict(zone="UTC+14:15"),
                       dict(zone="UTC-12:15"), dict(zone="UTC-00:00"), dict(zone="UTC+04:35"),
                       dict(day="2026-02-29"), dict(day="2023-12-31"), dict(day="2036-01-01"),
                       dict(day="20260101"), dict(interval_minutes=True), dict(interval_minutes=10),
                       dict(start_local="24:00"), dict(start_local="1:00"), dict(zone=None)):
            args = dict(area="GB", zone="Europe/London", day="2026-12-31", interval_minutes=15)
            with self.subTest(params=params), self.assertRaises(ValueError):
                clock.calendar(**dict(args, **params))

    def test_changed_table_fails_before_use(self):
        clock._clocks.cache_clear()
        with patch.object(clock.Path, "read_bytes", return_value=b"{}"):
            with self.assertRaisesRegex(ValueError, "clock-snapshot-mismatch"):
                clock.directory()
