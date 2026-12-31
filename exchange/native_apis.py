"""Qualify the APIS Main and Web inventory services in a disconnected Linux guest."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from capacity.study import Invalid, digest, encoded
from . import convert, decode

ROOT = Path(__file__).resolve().parents[1]
INPUTS = Path("/opt/apis")
JDK = Path("/opt/jdk")
JAVA_VERSION = "11.0.33.1+1"
# SHA-256 of sorted lines containing file SHA-256, two spaces, relative path and LF.
GROUPS = {
    "apis-common": (24, "765139ec96438296d409f3546b7f71e9d4b68041e0eefa5655ff54a34931debc"),
    "apis-main": (116, "e3eda4be34558b0069afdc1944264d19ab4de809d5d3a5dfbdc3ebb09564af3c"),
    "apis-web": (8, "15c4420d77fd2458dda27ccad082d5ca1ca11e311b30ff2b9d1dec8f9931bee0"),
    "lib": (16, "d26edaaaf406ade41e7e514d9efe2f006684878d3bacfe985eecc04c6423e56e"),
}


class Withheld(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Withheld(reason)


def checked_files(root, group):
    folder = root / group if group == "lib" else root / group / "src/main/java"
    pattern = "*.jar" if group == "lib" else "*.java"
    paths = sorted(folder.rglob(pattern), key=lambda p: p.as_posix())
    count, expected = GROUPS[group]
    require(len(paths) == count, "incomplete-input")
    listing = hashlib.sha256()
    for path in paths:
        require(path.resolve() == path and path.is_file() and path.stat().st_size < 10_000_000,
                "invalid-input")
        pin = hashlib.sha256(path.read_bytes()).hexdigest()
        listing.update(f"{pin}  {path.relative_to(root).as_posix()}\n".encode())
    require(listing.hexdigest() == expected, "input-mismatch")
    return paths


def run_java(work, records, *, assets=None):
    inputs = INPUTS if assets is None else assets / "apis"
    jdk = JDK if assets is None else assets / "jdk"
    groups = {key: checked_files(inputs, key) for key in GROUPS}
    classpath = os.pathsep.join(map(str, [work, *groups["lib"]]))
    # Use explicit files only. No build plugins, source downloads or annotation processing.
    env = {"HOME": str(work), "LANG": "C.UTF-8", "TZ": "UTC"}
    for release, sources in (("8", groups["apis-common"] + groups["apis-main"]),
                             ("11", groups["apis-web"] + [ROOT / "exchange/ApisLab.java"])):
        subprocess.run([jdk / "bin/javac", "-J-Xmx384m", "-encoding", "UTF-8", "-proc:none",
                        "--release", release, "-classpath", classpath, "-d", work, *sources],
                       check=True, cwd=work, timeout=45, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    result = subprocess.run([jdk / "bin/java", "-Xmx256m", "-Djava.net.preferIPv4Stack=true",
                             "-classpath", classpath, "ApisLab"], input=encoded(records),
                            check=True, capture_output=True, cwd=work, timeout=35, env=env)
    return decode(result.stdout)


def inspect_result(result, fixture):
    require(result["java"] == JAVA_VERSION and result["members"] == fixture["unit_ids"] == ["A", "B"],
            "wrong-runtime-or-roster")
    require(result["cold"] == {} and result["complete"] == result["replayed"] == fixture["records"],
            "cache-mismatch")
    require(result["partial"] == {"A": result["complete"]["A"]}, "unexpected-partial")

    def inventory(key):
        request = dict(fixture, records=result[key], unit_ids=result["members"])
        return json.loads(convert("hyphae-inventory", encoded(request)))

    for key, reason in (("cold", "roster-mismatch"), ("partial", "roster-mismatch"),
                        ("incomplete", "invalid-remaining-wh")):
        try:
            inventory(key)
        except Invalid as exc:
            require(str(exc) == reason, "unexpected-rejection")
        else:
            raise Withheld("incomplete-inventory-accepted")

    totals = []
    for key, wh, percent in (("complete", 375, 37.5), ("replayed", 375, 37.5),
                             ("recovered", 500, 50)):
        report = inventory(key)
        data = report["snapshot"]
        require(report["revision"] == "mog.storage-snapshot/v1"
                and data["profile"] == "hyphae.apis-web/v1"
                and report["mode"] == "synthetic" and report["freshness"] == "unknown"
                and report["roster_matched"] is True and report["native_import_verified"] is False
                and report["operational_authority"] is False and report["telemetry"] is False
                and report["snapshot_sha256"] == digest(data), "invalid-scope")
        require(data["community_id"] == "harbor" and data["cluster_id"] == "demo"
                and data["unit_count"] == 2 and data["remaining_wh"] == 750 + wh
                and data["min_rsoc_percent"] == percent and data["max_rsoc_percent"] == 75
                and data["units"] == [{"id": "A", "remaining_wh": 750, "rsoc_percent": 75},
                                      {"id": "B", "remaining_wh": wh, "rsoc_percent": percent}],
                "reading-mismatch")
        totals.append(data["remaining_wh"])
    return {"status": "matched", "mode": "synthetic", "native_services_tested": True,
            "operational_authority": False, "java": JAVA_VERSION, "vertx": "3.7.1",
            "services": ["DataCollection", "DataResponding", "EmulatorEmulator"],
            "unit_count": 2, "complete_wh": totals[0], "cache_replay_wh": totals[1],
            "recovered_wh": totals[2], "freshness": "unknown", "rejected_inventories": 3}


def qualify(*, assets=None):
    # APIS Web listens on all guest interfaces. Never launch on a connected host.
    require(sys.platform == "linux" and os.geteuid() != 0, "non-root-linux-required")
    require(os.statvfs("/").f_flag & os.ST_RDONLY
            and os.listdir("/sys/class/net") == ["lo"], "disconnected-read-only-guest-required")
    fixture = decode((ROOT / "examples/hyphae-inventory.json").read_bytes())
    with tempfile.TemporaryDirectory(prefix="mog-apis-", dir="/tmp") as folder:
        result = run_java(Path(folder), fixture["records"], assets=assets)
    return inspect_result(result, fixture)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-disposable-lab", action="store_true", required=True)
    parser.parse_args()
    try:
        result = qualify()
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Withheld) else type(exc).__name__
        print(json.dumps({"status": "withheld", "native_services_tested": False, "reason": reason}))
        return 2
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
