"""Independent, hand-checkable examples. Deliberately excludes all transport and writes."""
from copy import deepcopy
import json
import math
import unittest

from hardware import examples as ex, values
from hardware.readings import result
from hardware.site import CODECS, Site, directory
from hardware.telemetry import replay
from lfe.catalog import ROOT

NOW = ex.NOW
STAMP = "2027-01-15T13:30:00+05:30"
UA = dict(UaType=11, Value=12.25, SourceTimestamp=STAMP)
AIR = ex.robot_reading("camera", 0.67)
TEMP = dict(header=AIR["header"], temperature=22.25, variance=0)
CONFIG = "a"*64
PMU = dict(IDCODE=23, SOC=NOW//1000, FRACSEC=0, STAT=0, FREQ=59.875, configuration_sha256=CONFIG)
TIE = dict(domain="East", point="Tie", bilateral_sha256="e"*64)
REAL = dict(TIE, time_ms=NOW, time_valid=True, validity="VALID", normal=True,
            source="TELEMETERED", unit="W", value=-22000)
USAGE = dict(clientName="Client", reportName="Routine", eventID="Market7",
             payloadDescriptors=[dict(payloadType="USAGE", readingType="DIRECT_READ", units="KWH")],
             resources=[dict(resourceName="Office", intervalPeriod=dict(
                 start="2027-01-15T13:15:00+05:30", duration="PT15M"),
                 intervals=[dict(id=0, payloads=[dict(type="USAGE", values=[0.625])])])])
CONTACT = dict(closed_means_active=False)
LOOP = dict(low_milli=-50_000, high_milli=50_000)
WORD = dict(function=3, signed=True, register=7, exponent=-2, missing=32768)
PV = dict(function=3, register=20)
OBJECT = dict(type=11, station=2, object=300, exponent=-1)
OBIS = [1, 0, 1, 8, 0, 255]
READ = dict(obis=OBIS, tag=6, exponent=1)
OLD = dict(connectorId=1, meterValue=[dict(timestamp=STAMP, sampledValue=[
    dict(value="2.25", measurand="Energy.Active.Import.Register", unit="kWh")])])
NEW = dict(evseId=1, meterValue=[dict(timestamp=STAMP, sampledValue=[
    dict(value=2.25, measurand="Power.Active.Import", unitOfMeasure=dict(unit="W", multiplier=3))])])
SENSOR = {"@odata.type": "#Sensor.v1_11_0.Sensor", "Id": "Return", "ReadingType": "Temperature",
          "ReadingTime": STAMP, "Reading": -0.25, "ReadingUnits": "C",
          "Status": {"State": "Enabled", "Health": "OK"}}


def vectors():
    return {
        "frequency/v1": ("Hz", dict(id=23, time_base=1000000, frequency_format="FLOAT",
                                    configuration_sha256=CONFIG), PMU, 59875),
        "indication/v1": ("W", TIE, REAL, -22_000_000),
        "usage/v1": ("Wh", dict(client="Client", resource="Office", event="Market7",
                                duration="PT15M"), USAGE, 625_000),
        "sdo/v1": ("V", dict(index=0x2001, sub=2, bytes=2, signed=False, exponent=-2),
                   "4b012002d2040000", 12340),
        "sep/v1": ("W", {}, '<ActivePower xmlns="urn:ieee:std:2030.5:ns"><multiplier>3</multiplier>'
                   '<value>1800</value></ActivePower>', 1800000000),
        "ups/v1": ("%", {}, dict(oid="1.3.6.1.2.1.33.1.2.4.0", integer=67), 67000),
        "agv/v1": ("%", {}, dict(batteryCharge=78.5, charging=False), 78500),
        "flight-pack/v1": ("%", dict(id=0), dict(id=0, battery_remaining=80), 80000),
        "loop/v1": ("C", LOOP, 8000, -25000),
        "contact/v1": ("state", CONTACT, False, 1000),
        "register/v1": ("C", WORD, dict(register=7, pdu="0302ff9c"), -1000),
        "register-block/v1": ("C", dict(WORD, count=3, offset=1),
                              dict(register=7, pdu="03068000fee20004"), -2860),
        "solar/v1": ("W", PV, dict(register=20, pdu="030404d2ffff"), 123400),
        "dnp-analog/v1": ("W", dict(exponent=-1), "01f1ffffff", -1500),
        "serial-asdu/v1": ("V", dict(OBJECT, cause_bytes=1, station_bytes=1, object_bytes=2),
                           "0b0103022c01f6ff00", -1000),
        "serial-group/v1": ("V", dict(OBJECT, cause_bytes=1, station_bytes=1, object_bytes=2,
                                      layout=[50, 300, 9]), "0b03030232000500802c010d00000900f6ff00", 1300),
        "asdu/v1": ("V", OBJECT, "0b01030002002c0100f6ff00", -1000),
        "cosem/v1": ("Wh", READ, dict(obis=OBIS, data="0600000100"), 2560000),
        "building/v1": ("C", dict(instance=5), dict(instance=5, present_value="443fc00000"), 1500),
        "ua/v1": ("Hz", dict(type=11), UA, 12250),
        "charging-16/v1": ("Wh", dict(outlet=1), OLD, 2250000),
        "charging-201/v1": ("W", dict(outlet=1), NEW, 2250000),
        "facility/v1": ("C", dict(id="Return"), SENSOR, -250),
        "robot-battery/v1": ("%", dict(frame="camera"), AIR, 67000),
        "robot-temperature/v1": ("C", dict(frame="camera"), TEMP, 22250),
        "snapshot/v1": ("W", dict(tag="KW"), dict(Timestamp=STAMP, UnitsAbbreviation="W",
                        Good=True, Questionable=False, Substituted=False, Annotated=False, Value=91),
                        91000),
        "historian/v1": ("A", dict(tag="T"), dict(tag="T", unit="A", milli=10), 10),
        "cim/v1": ("var", dict(tag="Q"), dict(tag="Q", unit="var", milli=1200), 1200),
        "study/v1": ("W", dict(tag="G"), dict(tag="G", unit="W", milli=-2000), -2000),
    }


def read(key, data=None, mapping=None, unit=None, at=NOW):
    default, params, value, _ = vectors()[key]
    mapping = params if mapping is None else mapping
    unit = default if unit is None else unit
    codec = CODECS[key]
    codec.check(mapping, unit)
    return result(codec.read(mapping, unit, value if data is None else data, at), unit, "good")


class Codecs(unittest.TestCase):
    def test_complete_offline_table(self):
        self.assertEqual(set(vectors()), set(CODECS))
        for name, (unit, mapping, value, expected) in vectors().items():
            with self.subTest(name=name):
                doc = ex.empty(lane="modeled" if name in ("study/v1", "cim/v1") else "simulated")
                doc["assets"] = [ex.asset("a", "Observer", "external-monitor", ports=[ex.port(name)])]
                doc["points"] = [ex.point("p", "Signal", "a", name, unit, mapping)]
                doc["samples"] = [ex.sample("p", value)]
                reading = replay(Site(doc))[0]["p"]
                self.assertTrue(reading["usable"])
                self.assertEqual(reading["latest"]["milli"], expected)
                self.assertFalse(any(directory()["codecs"][name][k] for k in
                                     ("transport", "conformance", "hardware_tested", "writes")))
                doc["assets"][0]["ports"][0]["version"] += ".future"
                with self.assertRaisesRegex(ValueError, "unsupported-protocol-version"):
                    Site(doc)

    def test_wrong_shapes_never_invoke_fallback(self):
        for key in CODECS:
            for wrong in ("", [], {}, True, float("nan"), "abcd" * 100):
                if key == "contact/v1" and wrong is True:
                    continue
                with self.subTest(key=key, bad=type(wrong)), self.assertRaises(ValueError):
                    read(key, wrong)
            with self.assertRaises(ValueError):
                read(key, mapping=dict(extra=True))

    def test_der_power_and_lfe_cupid(self):
        expected = json.loads((ROOT / "lfe/expected.json").read_bytes())["cupid"]
        raw = vectors()["sep/v1"][2]
        self.assertEqual(read("sep/v1").milli, expected["load_w"]*1000)
        q = raw.replace("Active", "Reactive").replace("1800", "650")
        self.assertEqual(read("sep/v1", q, unit="var").milli, expected["load_var"]*1000)
        for bad in (q, raw.replace(":ns", ":wrong"), raw.replace("1800", "32768"),
                    raw.replace(">3<", ">9<"), "<!DOCTYPE ActivePower>"+raw):
            with self.assertRaises(ValueError):
                read("sep/v1", bad)

    def test_mobile_and_facility_charge_distinctions(self):
        self.assertIsNone(read("flight-pack/v1", dict(id=0, battery_remaining=-1)).milli)
        self.assertEqual(read("agv/v1", dict(batteryCharge=80, charging=True)).quality, "uncertain")
        for name, raw in (("flight-pack/v1", dict(id=1, battery_remaining=0)),
                          ("flight-pack/v1", dict(id=0, battery_remaining=120)),
                          ("agv/v1", dict(batteryCharge=90, charging=0)),
                          ("ups/v1", dict(oid="1.3.6", integer=67))):
            with self.assertRaises(ValueError):
                read(name, raw)

    def test_sdo_binds_index_and_expedited_size(self):
        default = vectors()["sdo/v1"][1]
        for size, raw in ((1, "4f012002ff000000"), (2, "4b012002ffff0000"),
                          (3, "47012002ffffff00"), (4, "43012002ffffffff")):
            self.assertEqual(read("sdo/v1", raw, dict(default, bytes=size, signed=True)).milli, -10)
        for wrong in ("4b012102d2040000", "4b012003d2040000", "43012002d2040000", "00012002d2040000"):
            with self.assertRaises(ValueError):
                read("sdo/v1", wrong)

    def test_loop_and_contact_boundaries(self):
        for raw, value in ((3999, None), (4000, -50000), (12000, 0), (20000, 50000), (20001, None)):
            reading = read("loop/v1", raw)
            self.assertEqual((reading.milli, reading.quality), (value, "bad" if value is None else "good"))
        self.assertEqual(read("contact/v1", True).milli, 0)
        with self.assertRaises(ValueError):
            read("contact/v1", 1)
        with self.assertRaises(ValueError):
            read("loop/v1", mapping=dict(LOOP, high_milli=-50000))

    def test_register_capture_and_signedness(self):
        self.assertEqual(read("register/v1", mapping=dict(WORD, signed=False)).milli, 654360)
        for pdu in ("8302", "03028000"):
            self.assertEqual(read("register/v1", dict(register=7, pdu=pdu)).quality, "bad")
        for pdu in ("030001", "0602ffff", "0302ffff01", "8401", "0304ffff", "0302af x"):
            with self.assertRaises(ValueError):
                read("register/v1", dict(register=7, pdu=pdu))
        with self.assertRaises(ValueError):
            read("register/v1", mapping=dict(WORD, register=8))

    def test_inverter_pair(self):
        for pair in ("03048000ffff", "030400008000", "8302"):
            self.assertIsNone(read("solar/v1", dict(register=20, pdu=pair)).milli)
        with self.assertRaises(ValueError):
            read("solar/v1", dict(register=20, pdu="030401000007"))
        with self.assertRaises(ValueError):
            read("solar/v1", unit="Wh")

    def test_binary_fragments_and_quality(self):
        for flags in ("00", "02", "03", "11", "21", "41", "ff"):
            self.assertIsNone(read("dnp-analog/v1", flags + "00000000").milli)
        self.assertEqual(read("asdu/v1", "0d01030002002c01000000c03f00",
                              dict(OBJECT, type=13)).milli, 150)
        self.assertEqual(read("asdu/v1", "0101030002002c010001",
                              dict(OBJECT, type=1, exponent=0), "state").milli, 1000)
        self.assertIsNone(read("asdu/v1", "0b01030002002c0100f6ff80").milli)
        self.assertIsNone(read("asdu/v1", "0101030002002c010011",
                               dict(OBJECT, type=1, exponent=0), "state").milli)
        for data in ("0b01030001002c0100f6ff00", "0b01030002002d0100f6ff00",
                     "0b02030002002c0100f6ff00", "0b01830002002c0100f6ff00"):
            with self.assertRaises(ValueError):
                read("asdu/v1", data)
        with self.assertRaises(ValueError):
            read("asdu/v1", "0d01030002002c01000000807f00", dict(OBJECT, type=13))

    def test_selected_word_has_its_own_sign_sentinel_and_span(self):
        name = "register-block/v1"
        _, mapping, raw, _ = vectors()[name]
        self.assertTrue(CODECS[name].describe()["explicit_layout"])
        self.assertEqual(read(name, mapping=dict(mapping, offset=0)).detail, "register-sentinel")
        self.assertEqual(read(name, mapping=dict(mapping, offset=2)).milli, 40)
        self.assertEqual(read(name, dict(raw, pdu="8302")).detail, "read-exception")
        end = dict(mapping, register=65536-125, count=125, offset=124, function=4)
        full = dict(register=end["register"], pdu="04fa" + "0000"*124 + "ffff")
        self.assertEqual(read(name, full, end).milli, -10)
        with self.assertRaisesRegex(ValueError, "register-range"):
            read(name, full, dict(end, register=end["register"]+1))
        for patch in (dict(offset=-1), dict(count=126), dict(offset=3), dict(offset=False),
                      dict(count=1, offset=0), dict(count=2), dict(register=6)):
            with self.assertRaises(ValueError):
                read(name, raw, dict(mapping, **patch))
        for data in ("03020001", "03028000fee20004", "04068000fee20004", raw["pdu"]+"00"):
            with self.assertRaises(ValueError):
                read(name, dict(raw, pdu=data))
        with self.assertRaisesRegex(ValueError, "object-length"):
            read("register/v1", raw)
        with self.assertRaisesRegex(ValueError, "register-map"):
            read("register/v1", raw, mapping)

    def test_selected_group_checks_every_address_and_only_its_quality(self):
        name = "serial-group/v1"
        _, mapping, raw, _ = vectors()[name]
        self.assertTrue(CODECS[name].describe()["explicit_layout"])
        self.assertEqual(read(name, mapping=dict(mapping, object=50)).detail, "measurement-quality")
        self.assertEqual(read(name, mapping=dict(mapping, object=9)).milli, -1000)
        for layout in ([300], [], [50, 9], [50, 300, 300], [50, 300, 0], [50, 300, 65536],
                       [True, 300, 9], [[], 300], [50, 300, 10], [300, 50, 9], list(range(1, 26))):
            with self.assertRaises(ValueError):
                read(name, raw, dict(mapping, layout=layout))
        for data in (raw[:2]+"83"+raw[4:], raw[:2]+"02"+raw[4:], raw[:6]+"03"+raw[8:],
                     raw[:-2], raw+"00", raw.replace("0900", "0a00"), raw.replace("3200", "0900")):
            with self.assertRaises(ValueError):
                read(name, data)
        with self.assertRaisesRegex(ValueError, "object-length"):
            read("serial-asdu/v1", raw)
        with self.assertRaisesRegex(ValueError, "asdu-map"):
            read("serial-asdu/v1", raw, mapping)

    def test_group_types_preserve_per_object_quality_across_widths(self):
        name = "serial-group/v1"
        mapping = dict(station=259, object=8, layout=[8, 1], type=1, exponent=0,
                       cause_bytes=2, station_bytes=2, object_bytes=3)
        bits = "0102030003010800000101000080"
        self.assertEqual(read(name, bits, mapping, "state").milli, 1000)
        self.assertEqual(read(name, bits, dict(mapping, object=1), "state").detail, "indication-quality")
        mapping.update(type=13, object_bytes=1)
        values = "0d0203000301080000c03f00010000004080"
        self.assertEqual(read(name, values, mapping).milli, 1500)
        self.assertIsNone(read(name, values, dict(mapping, object=1)).milli)
        with self.assertRaises(ValueError):
            read(name, values.replace("c03f", "807f"), mapping)

    def test_serial_widths_and_station_identity(self):
        name = "serial-asdu/v1"
        _, mapping, original, _ = vectors()[name]
        for cause in (1, 2):
            for station in (1, 2):
                for address in (1, 2, 3):
                    params = dict(mapping, object=7, cause_bytes=cause, station_bytes=station,
                                  object_bytes=address)
                    header = "0b01"+"03".ljust(2*cause, "0")+"02".ljust(2*station, "0")
                    value = header+"07".ljust(2*address, "0")+"0a0000"
                    self.assertEqual(read(name, value, params).milli, 1000)
                    self.assertEqual(read(name, value[:-2]+"80", params).quality, "bad")
        for invalid in (dict(object_bytes=1), dict(cause_bytes=0), dict(station=255),
                        dict(object_bytes=4), dict(station=3), dict(cause_bytes=2)):
            with self.assertRaises(ValueError):
                read(name, original, dict(mapping, **invalid))
        with self.assertRaises(ValueError):
            read("asdu/v1", original, mapping)
        with self.assertRaisesRegex(ValueError, "asdu-header"):
            read(name, original.replace("0103", "0183"))

    def test_single_pmu_status_and_configuration(self):
        name = "frequency/v1"
        event = dict(PMU, FRACSEC=123000)
        self.assertEqual(read(name, event, at=NOW+123).milli, 59875)
        for flag in (0x01000000, 0x80000000, 0x0f000000):
            self.assertIsNone(read(name, dict(PMU, FRACSEC=flag)).milli)
        for flag in (1, 0x2000, 0x4000, 0x8000):
            self.assertEqual(read(name, dict(PMU, STAT=flag)).quality, "bad")
        for raw in (event, dict(PMU, FRACSEC=1000000), dict(PMU, FRACSEC=123001),
                    dict(PMU, FREQ=False), dict(PMU, FREQ=0), dict(PMU, IDCODE=24),
                    dict(PMU, STAT=0x2000, FREQ="bad"), dict(PMU, configuration_sha256="b"*64)):
            with self.assertRaises(ValueError):
                read(name, raw)
        with self.assertRaises(ValueError):
            read(name, mapping=dict(vectors()[name][1], frequency_format="INT16"))

    def test_bilateral_point_quality_and_source(self):
        name = "indication/v1"
        for state in ("HELD", "SUSPECT", "NOTVALID"):
            self.assertIsNone(read(name, dict(REAL, validity=state)).milli)
        self.assertEqual(read(name, dict(REAL, time_valid=False)).quality, "bad")
        for status in (dict(normal=False), dict(source="ENTERED"), dict(source="CALCULATED"),
                       dict(source="ESTIMATED")):
            self.assertEqual(read(name, dict(REAL, **status)).quality, "uncertain")
        for changed in (dict(domain="Other"), dict(point="Different"), dict(time_ms=NOW-1),
                        dict(unit="MW"), dict(validity="OK"), dict(value="3.4", validity="HELD"),
                        dict(time_valid=0), dict(bilateral_sha256="a"*64), dict(write=True)):
            with self.assertRaises(ValueError):
                read(name, dict(REAL, **changed))

    def test_usage_interval_is_direct_energy_with_its_own_end(self):
        name = "usage/v1"
        raw = deepcopy(USAGE)
        interval = raw["resources"][0]["intervals"][0]
        value = interval["payloads"][0]
        value["values"] = [0.000001]
        self.assertEqual(read(name, raw).milli, 1)
        for bad in ([-1], [0.1, 0.2], ["1"], [True], []):
            value["values"] = bad
            with self.assertRaises(ValueError):
                read(name, raw)
        for field, text in [("units", "KW"), ("readingType", "FORECAST"),
                            ("readingType", "DIRECT-READ"), ("payloadType", "PRICE")]:
            raw = deepcopy(USAGE)
            raw["payloadDescriptors"][0][field] = text
            with self.assertRaisesRegex(ValueError, "usage-descriptor"):
                read(name, raw)
        for bad in (dict(USAGE, eventID="Market8"), dict(USAGE, clientName="other"),
                    dict(USAGE, resources=USAGE["resources"]*2)):
            with self.assertRaises(ValueError):
                read(name, bad)
        with self.assertRaises(ValueError):
            read(name, unit="W")
        with self.assertRaises(ValueError):
            read(name, at=NOW-900000)

    def test_meter_scaler_and_binding(self):
        for tag, data, expected in ((5, "05ffffffff", -10000), (16, "10ffff", -10000),
                                    (18, "12ffff", 655350000)):
            self.assertEqual(read("cosem/v1", dict(obis=OBIS, data=data), dict(READ, tag=tag)).milli,
                             expected)
        for data in (dict(obis=OBIS, data="100004"), dict(obis=OBIS[::-1], data="0600000001")):
            with self.assertRaises(ValueError):
                read("cosem/v1", data)
        with self.assertRaises(ValueError):
            read("building/v1", dict(instance=5, present_value="447fc00000"))

    def test_ua_types_status_and_time(self):
        self.assertEqual(read("ua/v1", dict(UA, Value=True, UaType=1), dict(type=1), "state").milli, 1000)
        self.assertEqual(read("ua/v1", dict(UA, Value=-5, UaType=6), dict(type=6)).milli, -5000)
        self.assertEqual(read("ua/v1", dict(UA, Status={"Code": 2**30})).quality, "uncertain")
        self.assertIsNone(read("ua/v1", dict(UA, Status={"Code": 2**31})).milli)
        for obj in (dict(UA, Value=[1]), dict(UA, UaType=6), dict(UA, Value=True),
                    dict(UA, SourceTimestamp="2027-01-15T08:00:00.001Z"), dict(UA, Dimensions=[1])):
            with self.assertRaises(ValueError):
                read("ua/v1", obj)

    def test_existing_lfe_evse_contracts(self):
        known = json.loads((ROOT / "lfe/expected.json").read_bytes())
        for project in ("everest", "citrineos"):
            entry = known[project]
            self.assertEqual((entry["ocpp"], entry["message"]), ("2.0.1", "MeterValues"))
            self.assertEqual(read("charging-201/v1", entry["request"], at=values.timestamp(
                "2025-01-01T00:00:00Z")).milli, 1800000)

    def test_charging_cannot_confuse_register_and_power(self):
        for key, value in (("charging-16/v1", 42), ("charging-201/v1", "42"),
                           ("charging-16/v1", "-0.1"), ("charging-201/v1", -1)):
            data = deepcopy(vectors()[key][2])
            data["meterValue"][0]["sampledValue"][0]["value"] = value
            with self.assertRaises(ValueError):
                read(key, data)
        with self.assertRaises(ValueError):
            read("charging-201/v1", unit="Wh")
        with self.assertRaises(ValueError):
            read("charging-16/v1", mapping=dict(outlet=2))

    def test_observer_projection(self):
        for label, quality in (("Warning", "uncertain"), ("Critical", "bad")):
            self.assertEqual(read("facility/v1", dict(SENSOR, Status={"Health": label,
                             "State": "Enabled"})).quality, quality)
        for sensor in (dict(SENSOR, ReadingUnits="F"), dict(SENSOR, Id="Other"), dict(SENSOR, IP="x")):
            with self.assertRaises(ValueError):
                read("facility/v1", sensor)
        self.assertEqual(read("robot-battery/v1", dict(AIR, present=False)).quality, "bad")
        self.assertEqual(read("robot-battery/v1", dict(AIR, power_supply_health=0)).quality, "uncertain")
        self.assertEqual(read("robot-temperature/v1").detail, "unknown-variance")
        for invalid in (dict(AIR, percentage=67), dict(AIR, percentage=-0.001),
                        dict(AIR, header=dict(AIR["header"], frame_id="another"))):
            with self.assertRaises(ValueError):
                read("robot-battery/v1", invalid)

    def test_missing_and_unavailable_data_still_validate_payload_types(self):
        for codec, raw in (
            ("robot-battery/v1", dict(AIR, present=False, percentage={})),
            ("facility/v1", dict(SENSOR, Status={"Health": "Critical", "State": "Enabled"}, Reading=[])),
            ("facility/v1", dict(SENSOR, Status={"Health": [], "State": "Enabled"})),
            ("snapshot/v1", dict(vectors()["snapshot/v1"][2], Good=False, Value={"extra": ""}))):
            with self.assertRaises(ValueError):
                read(codec, raw)
        self.assertEqual(read("facility/v1", dict(SENSOR, Reading=None)).quality, "bad")
        self.assertEqual(read("robot-battery/v1", dict(AIR, percentage=None)).quality, "bad")
        self.assertEqual(read("snapshot/v1", dict(vectors()["snapshot/v1"][2],
                                                   Good=False, Value=None)).quality, "bad")

    def test_time_and_resolution(self):
        self.assertEqual(values.iso(values.timestamp(STAMP)), "2027-01-15T08:00:00.000Z")
        for stamp in ("2027-01-15T08:00:00", "2027-01-15T08:00:00-00:00", "2027-02-30T00:00:00Z",
                      "2027-01-15T08:00:00.000001Z", "2027-01-15T08:00:00+14:20"):
            with self.assertRaises(ValueError):
                values.timestamp(stamp)
        for value in (True, math.nan, math.inf, -math.inf, "0.00001", "1e1000", -10**15):
            with self.assertRaises(ValueError):
                values.milli(value)
        self.assertEqual([values.milli(n) for n in ("1.0005", "-0.0015")], [1000, -2])
