"""Offline checks of the lab's acceptance criteria. No native packages or database."""
from datetime import timedelta
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from capacity import study
from exchange import catalog, native_flexmeasures as lab
from postgres.qualification import Withheld


class FlexMeasuresContract(unittest.TestCase):
    def test_files_match_every_exchange_choice(self):
        data = lab.files()
        choices = catalog()["flexmeasures"]["choices"]
        self.assertEqual(set(data), {(case, metric) for case in study.SCENARIOS for metric in choices})
        for (case, metric), raw in data.items():
            report = study.calculate(study.defaults(case))
            self.assertEqual(raw, study.flex_csv(report, metric))
        self.assertEqual(data["headroom", "shortfall_lower_kw"],
                         b"event_start,event_value\r\n2030-01-15T17:00:00Z,0\r\n")

    def test_refuse_changed_csv(self):
        original = lab.convert
        for old, new in ((b"32000", b"32"), (b"17:00", b"18:00"), (b"\r\n", b"\n"),
                         (b"event_value", b"value")):
            def altered(name, report, metric):
                return original(name, report, metric).replace(old, new)

            with self.subTest(old=old), patch.object(lab, "convert", side_effect=altered):
                with self.assertRaisesRegex(Withheld, "changed-export"):
                    lab.files()

    def test_refuse_changed_interval(self):
        report = study.calculate(study.defaults("constrained"))
        report["snapshot"]["duration_minutes"] = 15
        with patch.object(study, "calculate", return_value=report):
            with self.assertRaisesRegex(Withheld, "wrong-interval"):
                lab.files()

    def test_refuse_invalid_readback_despite_correct_sql_rows(self):
        data = lab.files()
        sensors = {m: i for i, m in enumerate(lab.METRICS, 1)}
        sources = {case: i for i, case in enumerate(lab.EXPECTED, 11)}
        rows = [(sensors[m], sources[case], lab.START, int(raw.split(b",")[-1]), timedelta(), 0.5)
                for (case, m), raw in data.items()]
        case, metric = next(iter(data))
        for changes, value, reason in [
                ({"unit": "MW"}, 32000, "wrong-sensor"),
                ({"timezone": "Europe/Paris"}, 32000, "wrong-sensor"),
                ({"event_resolution": timedelta(minutes=15)}, 32000, "wrong-sensor"),
                ({}, 32000.5, "unexpected-fraction"), ({}, 32, "csv-roundtrip")]:
            db = MagicMock()
            query = db.engine.connect.return_value.__enter__.return_value.exec_driver_sql
            query.side_effect = [SimpleNamespace(one=lambda: ("mog_flex", None, None)),
                                 SimpleNamespace(all=lambda: rows),
                                 SimpleNamespace(all=lambda: [row[:2] for row in rows])]
            sensor = db.session.get.return_value
            sensor.name, sensor.unit = metric, "kW"
            sensor.timezone, sensor.event_resolution = "UTC", lab.HOUR
            for key, change in changes.items():
                setattr(sensor, key, change)
            frame = sensor.search_beliefs.return_value
            frame.__len__.return_value = 1
            frame.event_resolution = lab.HOUR
            source = SimpleNamespace(id=sources[case], name="MOG " + case)
            record = dict(event_start=lab.START, source=source, event_value=value)
            frame.reset_index.return_value.iloc = [record]
            with self.subTest(changes=changes, value=value), patch.dict(
                    sys.modules, {"flexmeasures": SimpleNamespace(Sensor=object)}):
                with self.assertRaisesRegex(Withheld, reason):
                    lab.readback(db, sensors, sources, data)
