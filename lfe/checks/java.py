"""Compile pinned Java inputs without build plugins, annotation processors or user settings."""
import os
import subprocess
from tempfile import TemporaryDirectory

from lfe.worker import ASSETS, ROOT


def execute(name, *numbers):
    with TemporaryDirectory() as out:
        java = ASSETS / "jdk/bin"
        cp = os.pathsep.join(map(str, [out, *sorted((ASSETS / "jars").glob("*.jar"))]))
        env = {"HOME": out, "LANG": "C.UTF-8", "TZ": "UTC"}
        sources = sorted((ASSETS / "src").rglob("*.java"))
        sources.append(ROOT / "lfe/checks" / (name + ".java"))
        # Both JVMs exit after one request. Avoid the optimizing JIT warmup on a single CPU.
        vm = ["-Xmx384m", "-XX:TieredStopAtLevel=1"]
        compiler = [java / "javac", *("-J" + option for option in vm), "-encoding", "UTF-8",
                    "-proc:none", "--release", "17", "-classpath", cp, "-d", out, *sources]
        subprocess.run(compiler, check=True, cwd=out, env=env, timeout=65, stdin=subprocess.DEVNULL)
        command = [java / "java", *vm, "-classpath", cp, name, *map(str, numbers)]
        return subprocess.check_output(command, cwd=out, env=env, timeout=40, stdin=subprocess.DEVNULL)
