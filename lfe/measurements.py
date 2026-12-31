"""Read typed fields from a verified event without copying database or cluster metadata."""
import csv
import io

from .catalog import decode, encode, require
from .events import unpack

SQLITE = """
    SELECT json_extract(r.value, '$.project'), json_extract(r.value, '$.architecture'),
           json_extract(r.value, '$.record_sha256'), json_extract(r.value, '$.result')
    FROM {table} e CROSS JOIN json_each(e.payload, '$.receipts') r
    WHERE e.event_id = ? AND e.payload = ?
"""
POSTGRES = """
    SELECT r.value ->> 'project', r.value ->> 'architecture',
           r.value ->> 'record_sha256', CAST(r.value -> 'result' AS text)
    FROM {table} e CROSS JOIN LATERAL json_array_elements(CAST(e.payload AS json) -> 'receipts') r
    WHERE e.event_id = ? AND e.payload = ?
"""
TYPES = {int: "integer", float: "number", bool: "boolean", str: "string",
         type(None): "null", list: "array", dict: "object"}


def fields(value, pointer=""):
    """Preserve array order, empty collections and RFC 6901 object keys."""
    if type(value) is dict and value:
        for key in sorted(value):
            token = key.replace("~", "~0").replace("/", "~1")
            yield from fields(value[key], pointer + "/" + token)
    elif type(value) is list and value:
        for index, item in enumerate(value):
            yield from fields(item, pointer + "/" + str(index))
    else:
        yield pointer, TYPES[type(value)], value


def read(journal, key, *, inbox=False):
    """Compare the SQL engine's individual results with the fully verified envelope."""
    payload = journal.lookup(key)
    event = unpack(key, payload)
    source = "mog_lfe_inbox" if inbox else "mog_lfe_event"
    sql = (SQLITE if journal.sqlite else POSTGRES).format(table=source)
    cursor = journal.execute(sql, (key, payload.decode("ascii")))
    actual = sorted(cursor.fetchall(), key=lambda r: r[0])
    results = []
    require(len(actual) == len(event["receipts"]), "measurement-count")
    for (project, arch, digest, body), receipt in zip(actual, event["receipts"], strict=True):
        data = decode(body.encode("utf-8"))
        require(project == receipt["project"] and arch == receipt["architecture"]
                and digest == receipt["record_sha256"] and encode(data) == encode(receipt["result"]),
                "measurement-mismatch")
        for pointer, kind, value in fields(data):
            results.append(dict(project=project, architecture=arch, record_sha256=digest,
                                pointer=pointer, kind=kind, value=value))
    return results


def report(journal, key, *, project=None, pointer=None, output="json"):
    rows = read(journal, key)
    if project is not None:
        rows = [r for r in rows if r["project"] == project]
    if pointer is not None:
        rows = [r for r in rows if r["pointer"] == pointer or r["pointer"].startswith(pointer + "/")]
    require(rows, "no-matching-measurements")
    if output == "json":
        return dict(revision="mog.lfe-measurements/v1", event_id=key, rows=rows, mode="synthetic",
                    operational_authority=False)
    require(output == "csv", "measurement-format")
    text = io.StringIO(newline="")
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(["event_id", "project", "architecture", "record_sha256", "pointer", "kind", "value_json"])
    for row in rows:
        writer.writerow([key, row["project"], row["architecture"], row["record_sha256"],
                         row["pointer"], row["kind"], encode(row["value"]).decode("ascii")])
    return text.getvalue().removesuffix("\n")
