"""Read a synthetic five-file NODE Collective incentive dataset against the pinned dictionary."""
import csv
from decimal import Decimal
import io
import re

from lfe.worker import ASSETS, check


def dictionary(text, name):
    """The technology enumeration spans several level-four headings."""
    section = text.split("\n### " + name + "\n", 1)[1]
    section = re.split(r"\n#{1,3} ", section, maxsplit=1)[0]
    rows = [[item.strip().strip("`") for item in line.split("|")[1:-1]]
            for line in section.splitlines() if line.startswith("|")]
    return [row for row in rows if row[0] not in ("Value", "Field") and not row[0].startswith("-")]


def tables(count):
    """Exercise the CSV quoting rules for lists and ranges as well as ordinary fields."""
    rows = {"authorities.csv": [dict(id="provider", name="Example utility", level="UtilityServiceProvider")],
            "programs.csv": [], "incentives.csv": [], "geographies.csv": [], "amounts.csv": []}
    for i in range(count):
        ref = f"storage{i}"
        rows["programs.csv"].append(dict(id=f"item{i}", administrator_id="provider",
                                        name=f"Storage, example {i}", source_url=f"https://synthetic.invalid/item{i}"))
        rows["incentives.csv"].append(dict(id=ref, program_id=f"item{i}", mechanisms="Rebate",
                                          property_types="SingleFamily,Multifamily",
                                          technologies="BatteryEnergyStorage", status="Active", income_qualified="0"))
        rows["geographies.csv"].append(dict(id=f"area{i}", incentive_id=ref, type="State",
                                           identifier="OR", include="1"))
        rows["amounts.csv"].append(dict(id=f"amount{i}", incentive_id=ref, type="FlatAmount",
                                       value="250,250", income_qualified="0"))
    for file, records in rows.items():
        data = io.StringIO(newline="")
        writer = csv.DictWriter(data, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
        data.seek(0)
        rows[file] = list(csv.DictReader(data, strict=True))
    return rows


def valid(tables, fields, enums):
    """Check required fields, keys, references, and the types used by these flat rebates."""
    ids = {file: {row.get("id") for row in rows} for file, rows in tables.items()}
    for file, schema in fields.items():
        rows = tables[file]
        if not rows or len(ids[file]) != len(rows):
            return False
        for row in rows:
            if set(row) != set(schema) or not all(row.values()):
                return False
            for field, kind in schema.items():
                value = row[field]
                ref = re.fullmatch(r"ID \(([^)]+)\)", kind)
                enum = re.search(r"enum \((\w+)\)", kind)
                if ref and value not in ids[ref[1]]:
                    return False
                if enum:
                    values = value.split(",") if kind.startswith("list of ") else [value]
                    if not set(values) <= enums[enum[1]]:
                        return False
                if kind == "boolean" and value not in ("0", "1"):
                    return False
                if kind == "URL" and not re.fullmatch(r"https://synthetic\.invalid/\w+", value):
                    return False
                if kind == "range":
                    limits = value.split(",")
                    if len(limits) != 2 or not all(re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", n) for n in limits):
                        return False
                    # Unequal bounds require range_reason, absent from this example.
                    if Decimal(limits[0]) != Decimal(limits[1]) or row["type"] != "FlatAmount":
                        return False
    return all(row["type"] == "State" and row["identifier"] == "OR" for row in tables["geographies.csv"])


def run():
    return study(1)


def study(incentive_count):
    text = (ASSETS / "data/spec.md").read_text(encoding="utf-8")
    rows = tables(incentive_count)
    fields = {name: {field: kind for field, kind, flag, *_ in dictionary(text, name) if flag == "**Required**"}
              for name in rows}
    enums = {name: {row[0] for row in dictionary(text, name)}
             for name in ("amount_type", "authority_level", "geography_type", "mechanism",
                          "property_type", "status", "technology")}
    check(valid(rows, fields, enums), "linked-incentives")
    for file, field, bad in (("programs", "administrator_id", "absent"), ("incentives", "program_id", "missing"),
                             ("amounts", "incentive_id", "missing"), ("geographies", "include", "true"),
                             ("incentives", "technologies", "unknown"), ("amounts", "value", "250,200")):
        row = rows[file + ".csv"][0]
        original = row[field]
        row[field] = bad
        check(not valid(rows, fields, enums), "invalid-incentive")
        row[field] = original
    amounts = rows["amounts.csv"]
    check(not valid(dict(rows, **{"amounts.csv": amounts + amounts[:1]}), fields, enums), "duplicate-id")
    return dict(programs=len(rows["programs.csv"]), authorities=len(rows["authorities.csv"]),
                authority_level=rows["authorities.csv"][0]["level"], incentives=len(rows["incentives.csv"]),
                geographies=len(rows["geographies.csv"]), amounts=len(amounts), required_tables=len(fields),
                missing_administrator_refused=True, rejected_examples=7)
