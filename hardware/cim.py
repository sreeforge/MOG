"""Import a narrow local CIM16 EQ/SSH pair as a model. Never fetch referenced resources."""
import re

from lfe.catalog import require
from . import examples as ex
from .markup import tree
from .values import digest, fields, label, milli, number

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
MD = "{http://iec.ch/TC57/61970-552/ModelDescription/1#}"
CIM = "{http://iec.ch/TC57/2013/CIM-schema-cim16#}"
EQ = "http://entsoe.eu/CIM/EquipmentCore/3/1"
SSH = "http://entsoe.eu/CIM/SteadyStateHypothesis/1/1"
KINDS = {"ACLineSegment": "line", "PowerTransformer": "transformer",
         "EnergyConsumer": "load", "BusbarSection": "bus", "Breaker": "breaker",
         "Disconnector": "isolator", "ConnectivityNode": "connectivity-node",
         "Terminal": "terminal", "BaseVoltage": "base-voltage",
         "SynchronousMachine": "generator"}
NAME = "IdentifiedObject.name"
VOLTAGE = "ConductingEquipment.BaseVoltage"
CONDUCTOR = "Terminal.ConductingEquipment"
NODE = "Terminal.ConnectivityNode"
EXTRA = {"BaseVoltage": ("BaseVoltage.nominalVoltage",),
         "ACLineSegment": ("ACLineSegment.r", "ACLineSegment.x"),
         "Terminal": (CONDUCTOR, NODE)}
MODELS = ("BaseVoltage", "Terminal", "ConnectivityNode")


def _id(value, prefix=""):
    require(type(value) is str and value.startswith(prefix), "cim-identity")
    text = value[len(prefix):]
    require(re.fullmatch(r"_[A-Za-z0-9_-]{1,56}", text), "cim-local-id")
    return text


def _ref(node):
    require(not len(node) and node.attrib.keys() == {RDF+"resource"} and
            not (node.text or "").strip(), "cim-reference")
    return node.attrib[RDF+"resource"]


def _text(node):
    require(not len(node) and not node.attrib, "cim-property")
    return (node.text or "").strip()


def _model(raw, profile, parent=None):
    root = tree(raw, RDF+"RDF", "cim", size=40000)
    require(not root.attrib and len(root) >= 1 and root[0].tag == MD+"FullModel", "cim-metadata")
    require(all(not (n.tail or "").strip() and (not len(n) or not (n.text or "").strip())
                for n in root.iter()), "cim-content")
    header = root[0]
    identifier = header.get(RDF+"about")
    require(len(header.attrib) == 1 and identifier and re.fullmatch(
        r"urn:uuid:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", identifier), "cim-model-id")
    p = header.findall(MD+"Model.profile")
    require(len(p) == 1 and _text(p[0]) == profile, "cim-profile")
    require(len(header) == (2 if parent else 1), "cim-header")
    if parent:
        link = header.findall(MD+"Model.DependentOn")
        require(len(link) == 1 and _ref(link[0]) == parent and identifier != parent,
                "cim-dependency")
    return identifier, root[1:]


def _props(node, allowed):
    result = {}
    for item in node:
        key = item.tag.removeprefix(CIM)
        require(item.tag.startswith(CIM) and key in allowed and key not in result, "cim-field")
        result[key] = _id(_ref(item), "#") if key in (VOLTAGE, CONDUCTOR, NODE) else _text(item)
    return result


def _equipment(nodes):
    index = {}
    for node in nodes:
        kind = node.tag.removeprefix(CIM)
        require(node.tag.startswith(CIM) and kind in KINDS and len(node.attrib) == 1, "cim-class")
        identity = _id(node.get(RDF+"ID"))
        require(identity not in index, "cim-duplicate")
        keys = (NAME, *EXTRA.get(kind, ())) + (() if kind in MODELS else (VOLTAGE,))
        props = _props(node, keys)
        require(set(EXTRA.get(kind, ())) <= props.keys(), "cim-required-properties")
        index[identity] = kind, props
    require(0 < len(index) <= 80, "cim-equipment-count")
    return index


def _key(ref):
    return "EQ-" + digest(ref)[:18]


def convert(doc, data):
    fields(data, "equipment hypothesis", "cim-pair")
    parent, equipment = _model(data["equipment"], EQ)
    _, hypothesis = _model(data["hypothesis"], SSH, parent)
    index = _equipment(equipment)
    doc["lane"] = "modeled"
    agent = "CIM"
    source = doc["reference"]
    doc["assets"].append(dict(ex.asset(agent, "CIM equipment model", "asset-register", "exchange",
                              ports=[ex.port("cim/v1")]), source=source, owner=doc["owner"],
                              stage="unverified"))
    seen = set()

    def add(key, label, unit, raw, exponent):
        tag = "M" + str(len(doc["points"])+1)
        value = milli(raw, exponent)
        if key not in seen:
            doc["links"].append(ex.link(agent, key, "measures"))
            seen.add(key)
        doc["points"].append(ex.point(tag, label, key, "cim/v1", unit, dict(tag=tag), agent))
        doc["samples"].append(ex.sample(tag, dict(tag=tag, unit=unit, milli=value), at=doc["now"]))

    for ref, (kind, props) in index.items():
        key = _key(ref)
        value = ex.asset(key, label(props.get(NAME, ref)), KINDS[kind], "exchange", profile=ref)
        value.update(owner=doc["owner"], source=source, stage="unverified")
        doc["assets"].append(value)
        if VOLTAGE in props:
            target = props[VOLTAGE]
            require(target in index and index[target][0] == "BaseVoltage", "cim-voltage-link")
            doc["links"].append(ex.link(key, _key(target), "depends-on"))
        if kind == "Terminal":
            equipment, joint = props[CONDUCTOR], props[NODE]
            require(equipment in index and index[equipment][0] not in MODELS and
                    joint in index and index[joint][0] == "ConnectivityNode", "cim-terminal")
            value["parent"] = _key(equipment)
            doc["links"].append(ex.link(key, _key(joint), "connects"))
        if kind == "BaseVoltage":
            raw = props["BaseVoltage.nominalVoltage"]
            require(number(raw) > 0, "cim-voltage")
            add(key, "Nominal voltage", "V", raw, 3)
        if kind == "ACLineSegment":
            require(number(props["ACLineSegment.r"]) >= 0, "cim-resistance")
            add(key, "Series resistance", "ohm", props["ACLineSegment.r"], 0)
            add(key, "Series reactance", "ohm", props["ACLineSegment.x"], 0)

    loaded = set()
    for node in hypothesis:
        require(node.tag == CIM+"EnergyConsumer" and len(node.attrib) == 1, "cim-hypothesis")
        ref = _id(node.get(RDF+"about"), "#")
        require(ref in index and index[ref][0] == "EnergyConsumer" and ref not in loaded, "cim-load")
        loaded.add(ref)
        props = _props(node, ("EnergyConsumer.p", "EnergyConsumer.q"))
        require(len(props) == 2, "cim-demand")
        add(_key(ref), "Active load", "W", props["EnergyConsumer.p"], 6)
        add(_key(ref), "Reactive load", "var", props["EnergyConsumer.q"], 6)
    require(loaded == {ref for ref, (kind, _) in index.items() if kind == "EnergyConsumer"},
            "cim-load-coverage")
