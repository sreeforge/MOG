"""Opt-in cross-check using an explicitly supplied, locally built panel checker."""
import argparse
from pathlib import Path
import random
import subprocess

from hardware.twin import examples, model, trace
from lfe.catalog import decode, require, sha


def exercise(checker):
    require(checker.is_file() and checker.resolve() == checker, "checker-path")
    counts = {"matched": 0, "withheld": 0}

    def compare(doc):
        f = model.Facility(doc)
        payload = trace.export(f)
        raw = payload["text"].encode("ascii")
        require(sha(raw) == payload["sha256"] and len(raw) <= trace.MAX_BYTES, "export")
        p = subprocess.run([checker], input=raw, capture_output=True, timeout=5)
        require(p.returncode == 0 and not p.stderr, "result-required")
        require(decode(p.stdout) == dict(revision="mog.panel-check/v1", basis=f.head,
                power_model_sha256=f.power["power_model_sha256"], verified_minutes=f.power["minutes"],
                unserved_w_min=f.power["unserved_w_min"], authenticated=False,
                operational_authority=False), "different-result")
        counts["matched"] += 1
        return raw

    def reject(raw):
        p = subprocess.run([checker], input=raw, capture_output=True, timeout=5)
        require(p.returncode == 2 and not p.stdout and p.stderr.startswith(b"Withheld."), "unexpected-output")
        counts["withheld"] += 1

    rng = random.Random(6917)
    for name in ("ridge", "compute", "warehouse", "aviation"):
        doc = examples.example(name)
        plan = doc["power"]
        cases = model.Facility(doc).view()["report"]["cases"]
        for case in cases:
            compare(dict(doc, case=case))
        for i in range(12):
            a = rng.randint(1, 100_000_000)
            initial = rng.randint(0, a)
            plan["minutes"] = rng.choice([1, 5, 120])
            plan["grid_w"] = rng.choice([1, 8400, 100_000_000])
            plan["ups"].update(capacity_wh=a, eta_out=rng.choice([1, 935, 1000]), initial_wh=initial,
                               reserve_wh=rng.randint(0, initial), discharge_w=rng.randint(1, 100_000_000))
            plan["standby"].update(fuel_wh=rng.choice([400, 1_000_000_000, 0]),
                start_wh=rng.choice([451, 1, 0]), eta_out=rng.choice([1, 260, 1000]),
                rated_w=rng.randint(1, 100_000_000), ramp_w_per_min=rng.randint(1, 88000),
                delay_min=i)
            for load in plan["loads"]:
                load["watts"] = rng.choice([1, 501, 100_000_000])
                load["priority"] = rng.randint(1, 2)
            compare(dict(doc, case=rng.choice(cases)))

    for key in ("BUS", "TANK", "ATS", "GEN", "UPS", "PDU", "CHILL", "HOST"):
        doc = examples.example()
        next(item for item in doc["site"]["assets"] if item["id"] == key)["stage"] = "maintenance"
        compare(dict(doc, case="normal" if key=="BUS" else "grid-loss"))
    doc = examples.example("ridge")
    doc["power"].update(standby=None, ups=None)
    doc["site"]["links"].append({"from":"ATS", "to":"PDU", "relation":"feeds"})
    compare(dict(doc, case="grid-loss"))
    compare(doc)

    doc = examples.example()
    valid = compare(dict(doc, case="grid-loss"))
    for invalid in (b"", valid+b"\n", valid[:-1], valid[1:], valid*100, valid+b"\x00", valid.replace(b" ", b"\t"),
                    valid.replace(b"\n", b"\r\n"), valid.replace(b"v1", b"v2"), valid.replace(b"HOST", b"CHILL"),
                    valid.replace(b"HOST", b"leak\x00"), valid.replace(b"load LAN 3", b"load LAN 1"),
                    valid.replace(b"panel 15", b"panel 015"), valid.replace(b"panel 15", b"panel 121"),
                    valid.replace(b" 950\n", b" 0\n"), valid.replace(b"grid-loss", b"normal"),
                    valid.replace(b"minute 2", b"minute 1"), valid.replace(b"starting", b"generating"),
                    valid.replace(b"40000", b"+40000"), valid.replace(b"40000", b"18446744073709551616")):
        require(valid != invalid, "invalid-fixture")
        reject(invalid)
    # Per-column mutation covers both sources, storage, fuel, aggregate and allocation.
    for line in valid.splitlines():
        if not line.startswith((b"minute 2 ", b"total ")):
            continue
        values = line.split()
        for i, v in enumerate(values):
            if v.isdigit():
                changed = values.copy()
                changed[i] = str(int(v)+1).encode()
                reject(valid.replace(line+b"\n", b" ".join(changed)+b"\n", 1))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("checker", type=Path)
    print(exercise(parser.parse_args().checker))
