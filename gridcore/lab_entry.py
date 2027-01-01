"""Isolated image entry point. A lab cannot start from the default command."""
import os
from pathlib import Path
import sys
import time


LABS = {"transport": ("transport", "browser-sqlite"),
        "postgres": ("postgres", "replication", "browser-postgres"), "kafka": ("kafka",)}


def run(name):
    if name in ("browser-sqlite", "browser-postgres"):
        from gridcore import browser_lab
        return browser_lab.exercise(name.removeprefix("browser-"))
    if name == "postgres":
        from gridcore import qualification as pg
        return pg.lab.disposable(pg.exercise, pg.lab.DRIVER)
    if name == "replication":
        from gridcore import replication_lab
        return replication_lab.exercise()
    if name == "transport":
        from gridcore import transport_lab
        return transport_lab.exercise()
    if name == "kafka":
        from gridcore import kafka_lab
        return kafka_lab.exercise()
    raise ValueError("lab-name")


def main(args):
    from lfe.catalog import encode, require
    from lfe.worker import architecture, preflight

    try:
        profile, *request = args
        if request == ["version"]:
            print(encode(dict(status="disabled", tests=list(LABS[profile]))).decode())
            return 0
        require(len(request) == 2 and request[0] in LABS[profile]
                and request[1] == "--run-disposable-lab", "explicit-test-required")
        os.umask(0o077)
        preflight()
        require(not Path("/var/run/secrets/kubernetes.io/serviceaccount").exists()
                and set(os.getgroups()) <= {65532}, "guest-credentials")
        start = time.monotonic()
        result = run(request[0])
        require(result["status"] == "matched", "incomplete-lab")
        receipt = dict(revision="mog.private-lab/v1", arch=architecture(), test=request[0],
                       elapsed_ms=round(1000 * (time.monotonic() - start)), result=result,
                       mode="synthetic", authenticated=False, operational_authority=False)
        print(encode(receipt).decode())
        return 0
    except (Exception, KeyboardInterrupt):
        print('{"status":"withheld"}')
        return 2


if __name__ == "__main__":
    sys.path.extend(["/opt/mog", "/opt/lfe/python"])
    raise SystemExit(main(sys.argv[1:]))
