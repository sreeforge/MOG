"""Offline engineering inventory, SCADA interchange, historical quality and study projections."""
from copy import deepcopy
import unittest

from energy import examples, study
from hardware import assurance, bridge, examples as ex, onboard
from hardware.values import digest, iso
from hardware.workflow import Trial
from lfe.catalog import ROOT, decode

SCL = """<SCL xmlns="http://www.iec.ch/61850/2003/SCL" version="2007" revision="B" release="4">
<Header id="Synthetic"/>
<Substation name="Synthetic"><VoltageLevel name="Distribution">
<Voltage unit="V" multiplier="k">10</Voltage><Bay name="A"/>
</VoltageLevel></Substation>
<IED name="Bench"><AccessPoint name="Input"><Server><LDevice inst="Measurement">
<LN0 lnClass="LLN0" lnType="Zero" inst=""/>
<LN lnClass="MMXU" lnType="Observation" inst="1"/>
</LDevice></Server></AccessPoint></IED></SCL>"""
TAGS = {"tags": [{"name": "Station", "tagType": "Folder", "tags": [
    {"name": "Oil", "tagType": "AtomicTag", "dataType": "Float8", "enabled": False}]}]}
HEADER = "tag,asset,family,name,unit,ttl_ms,high,reset,sequence,source_time,receipt_time,event,quality,value"
ROW = "Oil,TX,transformer,Temperature,C,60000,80,73,{0},2027-01-15T08:00:00Z,2027-01-15T09:00:00+01:00,"


def envelope(fmt, payload):
    clock = dict(clock_error_ms=10) if fmt in ("history-csv", "pi-snapshot") else {}
    return dict(revision=onboard.REVISION, format=fmt + "/v1", id="station", name="Training",
                owner="staff", reference="Bench export", now=ex.NOW, data=payload, **clock)


def snapshot(**patch):
    raw = dict(Timestamp=iso(ex.NOW), UnitsAbbreviation="C", Good=True, Questionable=False,
               Substituted=False, Annotated=False, Value=41.2)
    return envelope("pi-snapshot", dict(tag="Oil", name="Oil", unit="C", ttl_ms=5000,
                    samples=[dict(seq=1, received=iso(ex.NOW), value=dict(raw, **patch))]))


def history(*events):
    return envelope("history-csv", "\r\n".join([HEADER] + [ROW.format(i+1) + e
                                           for i, e in enumerate(events)]))


class PassiveImports(unittest.TestCase):
    def test_scl_ied_hierarchy_and_voltage_only_snapshot(self):
        doc = envelope("scl-2007b4", SCL)
        trial = Trial(onboard.convert(doc))
        self.assertEqual(trial.site.doc["source_sha256"], digest(doc))
        found = {a["name"]: a for a in trial.assets.values()}
        self.assertEqual(found["Distribution"]["profile"], "10 kV")
        self.assertEqual(found["MMXU1"]["parent"], found["Measurement"]["id"])
        self.assertEqual(found["Bench"]["profile"], "SCL 2007B4")
        self.assertFalse(trial.site.ports)
        self.assertFalse(trial.signals)
        self.assertEqual(trial.site.lane, "observed-export")
        # The small substation shape used by the independent CoMPAS check.
        subset = SCL.split("<IED")[0] + "</SCL>"
        self.assertEqual(len(onboard.convert(envelope("scl-2007b4", subset))["assets"]), 3)

    def test_scl_identity_revision_and_unique_declarations(self):
        original = SCL.replace('name="Bench"', 'name="Bench" manufacturer="Lab" type="Unit" configVersion="v1"')
        previous = Trial(onboard.convert(envelope("scl-2007b4", original)))
        current = Trial(onboard.convert(envelope("scl-2007b4", original.replace('="v1"', '="v2"'))))
        ied, = [a for a in current.assets.values() if a["kind"] == "automation-ied"]
        self.assertEqual((ied["manufacturer"], ied["product"], ied["config_version"]), ("Lab", "Unit", "v2"))
        changes = assurance.compare(previous, current)["summary"]["changes"]
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["id"], ied["id"])
        self.assertEqual(set(changes[0]["changed"]), {"binding", "config_version"})
        for bad in (SCL.replace(">10<", ">0<"),
                    SCL.replace("</Voltage>", '</Voltage><Voltage unit="V">12</Voltage>'),
                    SCL.replace("</Server>", "</Server><Server/>"),
                    SCL.replace(' id="Synthetic"', "")):
            with self.assertRaises(ValueError):
                onboard.convert(envelope("scl-2007b4", bad))

    def test_scl_refuses_ambiguous_editions_and_active_content(self):
        for bad in ('<!DOCTYPE SCL>' + SCL, SCL.replace("Oil", "") + "<SCL/>",
                    "<?xml-stylesheet href='unused'?>" + SCL,
                    SCL.replace("Bench", "&name;"), SCL.replace('release="4"', 'release="3"'),
                    SCL.replace("<IED", "<Communication/><IED"), SCL.replace("MMXU", "bad"),
                    SCL.replace("2003", "2004"), SCL.replace('name="Input"', 'address="unused"')):
            with self.assertRaises(ValueError):
                onboard.convert(envelope("scl-2007b4", bad))

    def test_redacted_tree_preserves_disabled_without_inventing_status(self):
        doc = onboard.convert(envelope("tag-inventory", TAGS))
        self.assertFalse(doc["assets"][-1]["enabled"])
        self.assertEqual(doc["assets"][-1]["stage"], "unverified")
        self.assertEqual(doc["points"], [])
        for extra in (dict(opcItemPath="removed"), dict(eventScripts=[]), dict(value=42),
                      dict(tagType="UdtInstance"), dict(tags=[]), dict(enabled=1)):
            data = deepcopy(TAGS)
            data["tags"][0]["tags"][0].update(extra)
            with self.assertRaises(ValueError):
                onboard.convert(envelope("tag-inventory", data))

    def test_historian_flags_and_time(self):
        for patch, expected in (({}, "fresh"), (dict(Questionable=True), "uncertain"),
                                (dict(Substituted=True), "uncertain"), (dict(Good=False), "bad")):
            trial = Trial(onboard.convert(snapshot(**patch)))
            self.assertEqual(trial.signals["Oil"]["state"], expected)
        for faulty in (snapshot(UnitsAbbreviation="F"), snapshot(Questionable=1),
                       snapshot(Value={"Name": "Digital"}), snapshot(Link="not-accepted"),
                       snapshot(Timestamp="2027-01-15 08:00:00")):
            with self.assertRaises(ValueError):
                Trial(onboard.convert(faulty))

    def test_history_includes_disconnects_no_interpolation(self):
        data = history("sample,good,83.750", "down,,", "up,,", "sample,uncertain,67")
        doc = onboard.convert(data)
        t = Trial(doc)
        signal = t.signals["Oil"]
        self.assertEqual(signal["state"], "uncertain")
        self.assertEqual([r["milli"] for r in signal["history"]], [83750, 67000])
        self.assertEqual(signal["alarm_seq"], 1)
        self.assertIsNone(t.proposal("Oil")["recommended"])
        self.assertEqual(t.site.assets["TX"]["kind"], "transformer")
        self.assertEqual(t.site.assets["TX"]["owner"], "staff")

    def test_csv_strict_fields_and_map(self):
        data = history("sample,good,80")
        for old, new in (("asset", "item"), ("oil", "misc"), ("Oil,", "=tag,"),
                         ("good,", "missing,"), ("Oil,", "\x00Oil,"),
                         ("sample,good,80", 'sample,good,"80'), ("TX,", "missing field,"),
                         ("60000,", "0,"), ("sample,good,80", "sample,good,1e309")):
            bad = dict(data, data=data["data"].replace(old, new))
            if bad != data:
                with self.assertRaises(ValueError):
                    Trial(onboard.convert(bad))
        trim = ROW.format(2).replace("60000", "65000")
        with self.assertRaisesRegex(ValueError, "definition-changed"):
            onboard.convert(dict(data, data=data["data"] + "\n" + trim + "sample,good,84"))


class EnergyBridge(unittest.TestCase):
    def test_actual_case_projection_balances_and_keeps_units(self):
        for site in examples.EXAMPLES:
            report = study.plan(examples.example(site))
            before = digest(report)
            doc = bridge.projection(report)
            t = Trial(doc)
            self.assertEqual(doc["study_sha256"], before)
            self.assertEqual(t.site.lane, "modeled")
            for i, step in enumerate(report["selected"]["intervals"]):
                balance = t.signals["Grid"]["history"][i]["milli"]
                for n, asset in enumerate(report["request"]["assets"]):
                    sign = -1 if asset["kind"] == "load" else 1
                    balance += sign * t.signals["P"+str(n)]["history"][i]["milli"]
                    if asset["kind"].endswith("storage"):
                        item = next(row for row in step["storage"] if row["id"] == asset["id"])
                        key = "E" + str(n)
                        self.assertEqual(t.site.points[key]["unit"], "Wh")
                        self.assertEqual(t.signals[key]["history"][i]["milli"], 1000 * item["soc_wh"])
                self.assertEqual(balance, 0)
            self.assertEqual(digest(report), before)
            self.assertEqual(len(Trial(bridge.projection(report, end=3)).signals["Grid"]["history"]), 3)

    def test_unresolved_or_wrong_window_blocked(self):
        report = study.plan(examples.example())
        for end in (0, 20, True):
            with self.assertRaises(ValueError):
                bridge.projection(report, end)
        with self.assertRaises(ValueError):
            bridge.projection(dict(report, selected=None))


class Examples(unittest.TestCase):
    def fixture(self, name):
        return decode((ROOT / "examples" / ("hardware-" + name + ".json")).read_bytes())

    def test_exchange_examples(self):
        frames = Trial(onboard.convert(self.fixture("history")))
        self.assertEqual(frames.signals["Temp"]["state"], "uncertain")
        self.assertEqual(frames.signals["Temp"]["alarm_seq"], 2)
        ied = Trial(onboard.convert(self.fixture("scl")))
        self.assertFalse(ied.signals)
        self.assertEqual(len(ied.assets), 5)

    def test_cim_properties_match_existing_sogno_vector(self):
        document = self.fixture("cim")
        t = Trial(onboard.convert(document))
        self.assertEqual(t.site.lane, "modeled")
        self.assertEqual(t.site.doc["source_sha256"], digest(document))
        data = decode((ROOT / "lfe/expected.json").read_bytes())["sogno"]
        signals = {p["name"]: t.signals[key]["latest"]["milli"] for key,p in t.site.points.items()}
        self.assertEqual(signals, {"Nominal voltage": data["nominal_v"]*1000,
                                   "Series resistance": data["line_r_ohm"]*1000,
                                   "Series reactance": data["line_x_ohm"]*1000,
                                   "Active load": data["load_w"]*1000,
                                   "Reactive load": data["load_var"]*1000})
        links = [e for e in t.site.doc["links"] if e["relation"] == "connects"]
        self.assertEqual(len(links), 2)
        self.assertEqual(links[0]["to"], links[1]["to"])
        self.assertFalse(any(e["relation"] == "feeds" for e in t.site.doc["links"]))

    def test_cim_unresolved_or_ambiguous_input(self):
        for doc, old, new in (("hypothesis", "000001", "000008"),
                              ("equipment", "#_rated", "https://invalid.example/"),
                              ("equipment", "cim16", "cim17"),
                              ("equipment", "#_junction", "#_line"),
                              ("equipment", "0.4</", "-0.4</"),
                              ("equipment", 'ID="_T2"', 'ID="_T1"'),
                              ("hypothesis", "#_load", "#_line"),
                              ("hypothesis", "1.8</", "NaN</"),
                              ("hypothesis", "<rdf:RDF", "<!DOCTYPE RDF><rdf:RDF")):
            data = self.fixture("cim")
            source = data["data"][doc]
            self.assertIn(old, source)
            data["data"][doc] = source.replace(old, new)
            with self.assertRaises(ValueError):
                onboard.convert(data)

    def test_pubsub_mapped_writer_and_per_field_quality(self):
        fixture = self.fixture("pubsub")
        trial = Trial(onboard.convert(fixture))
        self.assertEqual(trial.site.lane, "observed-export")
        self.assertEqual(trial.site.doc["source_sha256"], digest(fixture))
        self.assertEqual(trial.signals["Running"]["latest"]["milli"], 0)
        self.assertEqual(trial.signals["Return"]["alarm_seq"], 2)
        self.assertEqual(trial.signals["Return"]["history"][1]["milli"], 35620)
        self.assertEqual(trial.signals["Return"]["state"], "uncertain")
        self.assertEqual(trial.timeline[-2]["changes"][0]["milli"], None)
        self.assertEqual(trial.proposal("Return")["recommended"], None)

    def test_pubsub_gap_duplicate_and_conflicting_identity(self):
        doc = self.fixture("pubsub")
        frames = doc["data"]["frames"]
        frames.insert(0, deepcopy(frames[0]))
        trial = Trial(onboard.convert(doc))
        self.assertEqual([r["status"] for r in trial.receipts[2:4]], ["duplicate"]*2)
        frames[1]["message"]["Messages"][0]["Payload"]["Return"]["Value"] = 30
        with self.assertRaisesRegex(ValueError, "conflicting-frame"):
            Trial(onboard.convert(doc))
        del frames[1:3]
        trial = Trial(onboard.convert(doc))
        self.assertEqual({r["state"] for r in trial.signals.values()}, {"sequence-gap"})

    def test_pubsub_rejects_changed_contract_time_and_controls(self):
        for part, key, bad in (
            ("message", "MessageType", "ua-metadata"), ("message", "PublisherId", "Other"),
            ("dataset", "DataSetWriterId", True), ("dataset", "DataSetWriterId", 5),
            ("dataset", "Timestamp", iso(ex.NOW)), ("dataset", "MessageType", "ua-deltaframe"),
            ("dataset", "MetaDataVersion", dict(MajorVersion=12, MinorVersion=4)),
            ("dataset", "SequenceNumber", 2**32), ("dataset", "Status", 0),
            ("fields", "Extra", {}), ("value", "SourceTimestamp", iso(ex.NOW)),
            ("value", "ServerTimestamp", iso(ex.NOW)), ("value", "UaType", 6),
            ("value", "Value", "31.50"), ("value", "Action", {})):
            doc = self.fixture("pubsub")
            msg = doc["data"]["frames"][0]["message"]
            ds, = msg["Messages"]
            target = dict(message=msg, dataset=ds, fields=ds["Payload"], value=ds["Payload"]["Return"])
            target[part][key] = bad
            with self.subTest(part=part, key=key), self.assertRaises(ValueError):
                Trial(onboard.convert(doc))

    def test_pubsub_large_initial_sequence_and_wrap_boundary(self):
        doc = self.fixture("pubsub")
        for frame in doc["data"]["frames"]:
            frame["message"]["Messages"][0]["SequenceNumber"] += 2**32-3
        trial = Trial(onboard.convert(doc))
        self.assertEqual(trial.signals["Running"]["last_seq"], 3)
        doc["data"]["frames"][-1]["message"]["Messages"][0]["SequenceNumber"] = 0
        with self.assertRaisesRegex(ValueError, "new-window"):
            Trial(onboard.convert(doc))

    def test_bom_containment_and_functional_dependencies_are_distinct(self):
        doc = self.fixture("components")
        t = Trial(onboard.convert(doc))
        self.assertEqual(t.site.lane, "observed-export")
        self.assertEqual(t.site.doc["bill"]["sha256"], digest(doc["data"]))
        self.assertEqual(t.site.assets["Board"]["kind"], "pcb")
        self.assertEqual(t.site.assets["Board"]["component"]["container"], "Monitor")
        self.assertIn(("Monitor", "Board", "contains"), t.site.edges)
        rows = {item["id"]: item for item in t.inventory()}
        self.assertEqual(rows["Scale"]["required_by"], ["Board", "CPU", "Image", "Monitor"])
        self.assertEqual(rows["Monitor"]["advisory_sources"], ["Scale"])
        self.assertIn("dependency-review", rows["Monitor"]["holds"])
        self.assertIn("unverified-artifact", rows["Scale"]["holds"])
        self.assertIn("dependencies-unknown", rows["Input"]["holds"])
        del doc["data"]["dependencies"]
        unbound = Trial(onboard.convert(doc))
        self.assertEqual(unbound.site.needs["Monitor"], ())
        self.assertIn(("Monitor", "Board", "contains"), unbound.site.edges)

    def test_bom_compare_revisions_preserves_supplier_claim_only(self):
        doc = self.fixture("components")
        previous = Trial(onboard.convert(doc))
        bom = doc["data"]
        bom["vulnerabilities"][0]["analysis"]["state"] = "resolved"
        bom["components"][1]["version"] = "0.9-lab"
        with self.assertRaisesRegex(ValueError, "bill-revision"):
            assurance.compare(previous, Trial(onboard.convert(doc)))
        bom["version"] += 1
        current = Trial(onboard.convert(doc))
        diff = assurance.compare(previous, current)["summary"]
        self.assertEqual(diff["bill_versions"], [1, 2])
        rows = {r["id"]: r for r in diff["changes"]}
        self.assertIn("component", rows["Scale"]["changed"])
        self.assertIn("verify-supplier-claim", rows["Scale"]["holds"])
        self.assertIn("holds", rows["Monitor"]["changed"])
        self.assertIn("Monitor", rows["Scale"]["dependent_assets"])
        with self.assertRaisesRegex(ValueError, "bill-revision"):
            assurance.compare(current, previous)
        bom["serialNumber"] = bom["serialNumber"][:-1]+"2"
        with self.assertRaisesRegex(ValueError, "bill-series"):
            assurance.compare(previous, Trial(onboard.convert(doc)))

    def test_bom_scope_references_and_untrusted_input(self):
        for mutate in (
            lambda b: b.update(specVersion="1.7"),
            lambda b: b.update(serialNumber=None),
            lambda b: b["metadata"].update(timestamp="unused"),
            lambda b: b["components"][1].update(**{"bom-ref": "Monitor"}),
            lambda b: b["metadata"]["component"]["properties"][0].update(value="nuclear-grid-boundary"),
            lambda b: b["components"][0].update(hashes=[{"alg": "MD5", "content": "0"*32}]),
            lambda b: b["dependencies"].append({"ref": "Board", "dependsOn": []}),
            lambda b: b["dependencies"][0].update(dependsOn=["Missing"]),
            lambda b: b["dependencies"][1].update(dependsOn=["Monitor"]),
            lambda b: b["vulnerabilities"][0].update(affects=[{"ref": "Other"}]),
            lambda b: b["vulnerabilities"].append(b["vulnerabilities"][0]),
            lambda b: b["vulnerabilities"][0].update(analysis={"state": "trusted"}),
            lambda b: b["components"][0].update(externalReferences=[]),
        ):
            doc = self.fixture("components")
            mutate(doc["data"])
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                Trial(onboard.convert(doc))
        site = onboard.convert(self.fixture("components"))
        for mutate in (
            lambda d: d.update(lane="simulated"),
            lambda d: d.pop("bill"),
            lambda d: d["assets"][0]["component"].update(container="Missing"),
            lambda d: d["assets"][1].update(stage="in-service"),
            lambda d: d["assets"][1].pop("component"),
            lambda d: d["assets"][2].update(ports=[ex.port("ua/v1")]),
        ):
            changed = deepcopy(site)
            mutate(changed)
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                Trial(changed)
