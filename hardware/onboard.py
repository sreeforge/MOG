"""Passive import of sanitized engineering and historian files. No network configuration."""
import csv
import io
import re

from lfe.catalog import encode, require
from . import cim, components, disturbance, examples as ex, series
from .markup import tree
from .site import CODECS, Site
from .values import (MAX_ASSETS, MAX_INPUT, MAX_POINTS, MAX_SAMPLES, choice, code, digest, fields, flag,
                     integer, items, label, milli, timestamp)

REVISION = "mog.hardware-import/v1"
SCL = "{http://www.iec.ch/61850/2003/SCL}"
COLUMNS = ("tag", "asset", "family", "name", "unit", "ttl_ms", "high", "reset", "sequence",
           "source_time", "receipt_time", "event", "quality", "value")


def _asset(doc, key, name, kind, parent=None, **extra):
    require(len(doc["assets"]) < MAX_ASSETS, "asset-count")
    asset = dict(ex.asset(key, name, kind, "exchange", parent, **extra), stage="unverified",
                 source=doc["reference"], owner=doc["owner"])
    doc["assets"].append(asset)
    return asset


def _historian_port(codec, error):
    # File timestamp precision does not establish synchronization accuracy.
    reader = CODECS[codec]
    port = dict(id="signal", link="file", protocol=reader.protocol, version=reader.version,
                clock="export", security="unknown")
    if error is not None:
        port["uncertainty_ms"] = integer(error, 1, 86_400_000, "export-clock-bound")
    return port


def history(doc, data, *, clock_error_ms=None):
    """Repeated tag metadata must agree exactly. Never interpolate gaps or sort out late data."""
    require(type(data) is str and len(data) <= 60000 and data.isascii() and "\x00" not in data,
            "history-text")
    try:
        rows = list(csv.reader(io.StringIO(data, newline=""), strict=True))
    except csv.Error:
        raise ValueError("invalid-csv") from None
    require(2 <= len(rows) <= MAX_SAMPLES + 1 and tuple(rows[0]) == COLUMNS, "history-header")
    _asset(doc, "Historian", "Historian", "historian", ports=[_historian_port("historian/v1", clock_error_ms)])
    tags, targets = {}, {}
    for row in rows[1:]:
        require(len(row) == len(COLUMNS), "history-row")
        tag, target, family, name, unit, ttl, high, reset, seq, at, receipt, op, quality, value = row
        code(tag)
        code(target)
        require(target != "Historian" and targets.get(target, family) == family, "asset-binding")
        if target not in targets:
            targets[target] = family
            _asset(doc, target, target, family)
            doc["links"].append(ex.link("Historian", target, "measures"))
        require(re.fullmatch(r"[1-9][0-9]{0,8}", ttl) and re.fullmatch(r"[1-9][0-9]{0,9}", seq),
                "history-number")
        require(tags.get(tag, row[:8]) == row[:8], "tag-definition-changed")
        if tag not in tags:
            tags[tag] = row[:8]
            p = ex.point(tag, name, target, "historian/v1", unit, dict(tag=tag), "Historian", int(ttl))
            if high or reset:
                p["alarm"] = dict(high_milli=milli(high), reset_milli=milli(reset))
            doc["points"].append(p)
        event = dict(point=tag, seq=int(seq), at=timestamp(at), received=timestamp(receipt),
                     op=choice(op, ("sample", "down", "up"), "history-event"))
        if op == "sample":
            event.update(quality=quality, raw=dict(tag=tag, unit=unit, milli=milli(value)))
        else:
            require(not quality and not value, "link-data")
        doc["samples"].append(event)


def snapshots(doc, data, *, clock_error_ms=None):
    """One explicit out-of-band stream map for previously exported historian samples."""
    fields(data, "tag name unit ttl_ms samples", "stream-snapshot")
    tag = code(data["tag"])
    _asset(doc, "Historian", "Historian", "historian", ports=[_historian_port("snapshot/v1", clock_error_ms)])
    doc["points"].append(ex.point(tag, data["name"], "Historian", "snapshot/v1",
                                  data["unit"], dict(tag=tag), ttl=data["ttl_ms"]))
    for row in items(data["samples"], MAX_SAMPLES, "stream-count", 1):
        fields(row, "seq received value", "stream-sample")
        require(type(row["value"]) is dict, "stream-value")
        event = ex.sample(tag, row["value"], row["seq"], timestamp(row["value"].get("Timestamp")))
        event["received"] = timestamp(row["received"])
        doc["samples"].append(event)


def _configuration(obj):
    fields(obj, "MajorVersion MinorVersion", "ua-metadata")
    for component in obj.values():
        integer(component, 0, 2**32-1, "ua-version")
    return obj


def pubsub(doc, data, *, clock_error_ms=None):
    """One explicitly mapped OPC UA Part 14 JSON writer. No delta frames or live subscription."""
    fields(data, "publisher writer metadata points frames", "ua-capture")
    publisher = code(data["publisher"], "ua-publisher")
    writer = integer(data["writer"], 1, 65535, "ua-writer")
    version = _configuration(data["metadata"])
    port = _historian_port("ua/v1", clock_error_ms)
    port.update(transport="PubSub JSON key frames", model="DataValue",
                vendor_profile=f"Writer {writer} metadata {version['MajorVersion']}.{version['MinorVersion']}")
    source = _asset(doc, "Publisher", publisher, "gateway", ports=[port])
    targets, points = {}, {}
    for m in items(data["points"], MAX_POINTS, "ua-point-count", 1):
        fields(m, "id name asset family unit type ttl_ms", "ua-point", "alarm")
        field, target = code(m["id"]), code(m["asset"])
        require(field not in points and target != "Publisher", "ua-binding")
        if target not in targets:
            targets[target] = _asset(doc, target, target, m["family"])
            doc["links"].append(ex.link("Publisher", target, "measures"))
        require(targets[target]["kind"] == m["family"], "asset-binding")
        p = ex.point(field, m["name"], target, "ua/v1", m["unit"], dict(type=m["type"]),
                     "Publisher", m["ttl_ms"])
        if "alarm" in m:
            p["alarm"] = m["alarm"]
        doc["points"].append(p)
        points[field] = p
    first = None
    ids, sequences = {}, {}
    for frame in items(data["frames"], MAX_SAMPLES // len(points), "ua-frame-count", 1):
        fields(frame, "received message", "ua-envelope")
        received = timestamp(frame["received"])
        msg = fields(frame["message"], "MessageId MessageType PublisherId Messages", "ua-network")
        require(msg["MessageType"] == "ua-data" and msg["PublisherId"] == publisher, "ua-network-source")
        uid = label(msg["MessageId"], 64)
        dataset, = items(msg["Messages"], 1, "ua-single-dataset", 1)
        fields(dataset, "MessageType DataSetWriterId SequenceNumber MetaDataVersion Timestamp Payload",
               "ua-dataset")
        require(dataset["MessageType"] == "ua-keyframe", "ua-keyframe-required")
        require(integer(dataset["DataSetWriterId"], 1, 65535, "ua-writer") == writer, "ua-other-writer")
        require(_configuration(dataset["MetaDataVersion"]) == version, "ua-metadata-changed")
        at = timestamp(dataset["Timestamp"])
        require(at <= received, "ua-publication-time")
        seq = integer(dataset["SequenceNumber"], 0, 2**32-1, "ua-sequence")
        if first is None:
            first = seq
            source["profile"] = f"PubSub first sequence {seq}"
        require(0 <= seq - first < 2**31-1, "ua-new-window-required")
        fingerprint = digest(msg)
        require(ids.setdefault(uid, fingerprint) == sequences.setdefault(seq, fingerprint) == fingerprint,
                "ua-conflicting-frame")
        payload = fields(dataset["Payload"], " ".join(points), "ua-field-set")
        for key in points:
            value = payload[key]
            require(type(value) is dict, "ua-field")
            sample_at = timestamp(value.get("SourceTimestamp"))
            latest = timestamp(value["ServerTimestamp"]) if "ServerTimestamp" in value else sample_at
            require(sample_at <= latest <= at, "ua-source-time")
            doc["samples"].append(dict(ex.sample(key, value, seq-first+1, sample_at), received=received))


def _id(prefix, path):
    return prefix + "-" + digest(path)[:18]


def tags(doc, data):
    """Ignition 8.1 JSON tag inventory subset. Exclude scripts, paths, values and inherited UDTs."""
    fields(data, "tags", "tag-root")

    def walk(nodes, parent, path):
        require(len(path) < 10, "folder-depth")
        for obj in items(nodes, MAX_ASSETS, "tag-count", 1):
            fields(obj, "name tagType", "tag-fields", "tags dataType enabled")
            name = label(obj["name"])
            kind = choice(obj["tagType"], ("Folder", "AtomicTag"), "tag-type")
            child = path + [name]
            key = _id("Tag", child)
            if kind == "Folder":
                fields(obj, "name tagType tags", "tag-folder")
                _asset(doc, key, name, "tag-folder", parent)
                walk(obj["tags"], key, child)
            else:
                require("tags" not in obj, "nested-tag")
                profile = label(obj.get("dataType", "unspecified"), 32)
                asset = _asset(doc, key, name, "scada-tag", parent, profile=profile)
                if "enabled" in obj:
                    asset["enabled"] = flag(obj["enabled"])

    _asset(doc, "SCADA", "Tag inventory", "scada", profile="Ignition 8.1 JSON projection")
    walk(data["tags"], "SCADA", [])


def scl(doc, data):
    """Allow only a small redacted SCL tree. Never resolve schemas or external entities."""
    root = tree(data, SCL+"SCL", "scl")
    require(root.attrib == {"version": "2007", "revision": "B", "release": "4"}, "scl-edition")
    allowed = {
        "SCL": ("Header Substation IED", "version revision release"),
        "Header": ("", "id"),
        "Substation": ("VoltageLevel", "name"),
        "VoltageLevel": ("Voltage Bay", "name"),
        "Voltage": ("", "unit multiplier"),
        "Bay": ("", "name"),
        "IED": ("AccessPoint", "name type manufacturer configVersion"),
        "AccessPoint": ("Server", "name"),
        "Server": ("LDevice", ""),
        "LDevice": ("LN0 LN", "inst"),
        "LN0": ("", "lnClass inst lnType"),
        "LN": ("", "lnClass inst lnType prefix"),
    }
    kinds = {"Substation": "substation", "VoltageLevel": "voltage-level", "Bay": "bay",
             "IED": "automation-ied", "AccessPoint": "logical-access-point", "LDevice": "logical-device",
             "LN0": "logical-node", "LN": "logical-node"}

    def walk(parent, name, current, path):
        require(not (parent.text or "").strip() or name == "Voltage", "scl-content")
        require(parent.attrib.keys() <= set(allowed[name][1].split()), "scl-attributes")
        for singleton in ("Voltage", "Server", "LN0"):
            require(len(parent.findall(SCL + singleton)) <= 1, "scl-conflict")
        for node in parent:
            kind = node.tag.removeprefix(SCL)
            require(node.tag.startswith(SCL) and kind in allowed[name][0].split(), "scl-section")
            require(not (node.tail or "").strip(), "scl-content")
            info = node.attrib
            if kind in ("Header", "Voltage"):
                if kind == "Voltage":
                    require(info.get("unit") == "V" and info.get("multiplier", "") in ("", "k")
                            and re.fullmatch(r"[0-9]{1,6}", (node.text or "").strip())
                            and int(node.text.strip()) > 0,
                            "scl-voltage")
                    current["profile"] = node.text.strip() + " " + info.get("multiplier", "") + "V"
                walk(node, kind, current, path)
                continue
            if kind == "Server":
                walk(node, kind, current, path)
                continue
            if kind in ("LN", "LN0"):
                cls = info.get("lnClass", "")
                require(re.fullmatch("[A-Z][A-Z0-9]{3}", cls) and (kind == "LN0") == (cls == "LLN0"),
                        "logical-node-class")
                inst = info.get("inst", "")
                require((kind == "LN0" and not inst) or
                        (kind == "LN" and re.fullmatch("[0-9]{1,4}", inst)), "logical-node-instance")
                label(info.get("lnType"))
                value = info.get("prefix", "") + cls + inst
            else:
                value = label(info.get("inst" if kind == "LDevice" else "name"))
            child = path + [kind, value]
            entry = _asset(doc, _id("SCL", child), value, kinds[kind],
                           current["id"] if current else None)
            if kind == "IED":
                entry["profile"] = "SCL 2007B4"
                for supplied, field in (("type", "product"), ("manufacturer", "manufacturer"),
                                        ("configVersion", "config_version")):
                    if supplied in info:
                        entry[field] = label(info[supplied])
            if kind in ("LN", "LN0"):
                entry["profile"] = info["lnType"]
            walk(node, kind, entry, child)

    headers = root.findall(SCL + "Header")
    require(len(headers) == 1 and headers[0].get("id"), "scl-header")
    walk(root, "SCL", None, [])


FORMATS = {disturbance.FORMAT: lambda doc, data: disturbance.convert(doc, data, _asset),
           "cyclonedx-16/v1": lambda doc, data: components.convert(doc, data, _asset),
           "ua-pubsub/v1": pubsub, "cim16-pair/v1": cim.convert, "history-csv/v1": history, "pi-snapshot/v1": snapshots,
           "tag-inventory/v1": tags, "scl-2007b4/v1": scl}


def _window(envelope):
    fields(envelope, "revision format id name owner reference now data", "import-fields", "clock_error_ms")
    require(envelope["revision"] == REVISION and len(encode(envelope)) <= MAX_INPUT,
            "import-revision-or-size")
    doc = ex.empty(envelope["name"], envelope["id"], "observed-export", envelope["now"])
    doc.update(reference=label(envelope["reference"], 96), owner=code(envelope["owner"]),
               source_sha256=digest(envelope))
    fmt = choice(envelope["format"], FORMATS, "unsupported-import")
    if fmt in series.FORMATS:
        FORMATS[fmt](doc, envelope["data"], clock_error_ms=envelope.get("clock_error_ms"))
    else:
        require("clock_error_ms" not in envelope, "export-clock-format")
        FORMATS[fmt](doc, envelope["data"])
    return Site(doc).doc


def convert(envelope):
    if type(envelope) is dict and envelope.get("revision") == series.REVISION:
        return Site(series.join(envelope, _window)).doc
    return _window(envelope)
