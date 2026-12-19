"""Build a portable Python application using only the standard library."""

from pathlib import Path
from zipfile import ZipFile


def build(target):
    root = Path(__file__).resolve().parent
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "w") as app:
        app.write(root / "mog.py", "__main__.py")
        for path in ("LICENSE", "examples/__init__.py", "examples/cells.py", "examples/community.py", "examples/study.py"):
            app.write(root / path, path)


if __name__ == "__main__":
    build(Path("dist/mog.pyz"))
