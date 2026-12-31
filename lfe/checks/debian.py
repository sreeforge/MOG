"""Unpack pinned Debian data archives only, without installation or maintainer scripts."""
import os
from pathlib import Path
import subprocess

from lfe.worker import ASSETS, SCRATCH

TREE = SCRATCH / "root"
USR = TREE / "usr"
TRIPLET = os.uname().machine + "-linux-gnu"
LIB = USR / "lib" / TRIPLET


def prepare(*folders):
    TREE.mkdir(mode=0o700)
    for item in sorted((ASSETS / "debian").glob("*.deb")):
        subprocess.run(["/usr/bin/dpkg-deb", "-x", item, TREE], check=True, timeout=60)
    paths = [LIB, TREE / "lib" / TRIPLET, USR / "lib", *folders]
    return dict(os.environ, LD_LIBRARY_PATH=":".join(map(str, paths)))


def toolchain():
    """Use the base image's libc, libstdc++ and loader inside a temporary compiler sysroot."""
    env = prepare()
    directory = USR / "bin"
    for name in ("ld", "as"):
        (directory / name).symlink_to(TRIPLET + "-" + name)
    libraries = [f"/lib/{TRIPLET}/libc.so.6", f"/lib/{TRIPLET}/libm.so.6",
                 f"/lib/{TRIPLET}/libgcc_s.so.1", f"/usr/lib/{TRIPLET}/libstdc++.so.6",
                 f"/usr/lib/{TRIPLET}/libgcc_s.so.1"]
    if TRIPLET == "x86_64-linux-gnu":
        # Debian's x86 libm linker script also looks up the vector math library.
        libraries.extend(["/lib64/ld-linux-x86-64.so.2", f"/lib/{TRIPLET}/libmvec.so.1"])
    else:
        libraries.append("/lib/ld-linux-aarch64.so.1")
    for path in libraries:
        dest = TREE / path[1:]
        dest.parent.mkdir(exist_ok=True, parents=True)
        if not dest.exists():
            dest.symlink_to(path)
    env["PATH"] = str(directory) + ":" + env["PATH"]
    return env, ["--sysroot=" + str(TREE), "-B" + str(directory) + "/", "-L" + str(LIB)]
