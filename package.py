"""Build a portable Python application using only the standard library."""

from pathlib import Path
from zipfile import ZipFile, ZipInfo


def build(target):
    root = Path(__file__).resolve().parent
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "w") as app:
        # OCI layers may date sources to 1970. Use the fixed ZIP epoch for every entry.
        for name in ("mog.py", "LICENSE", "examples/__init__.py", "examples/cells.py",
                     "examples/community.py", "examples/study.py"):
            entry = "__main__.py" if name == "mog.py" else name
            app.writestr(ZipInfo(entry), (root / name).read_bytes())


if __name__ == "__main__":
    build(Path("dist/mog.pyz"))
