"""Package only the radial benchmark and adapters on an approved Python base."""
import argparse
import io
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo

from batch import offline_image
from .radial import encode

# In isolated -S mode, expose only the interpreter's own two package directories
# for a native run. Never run user site startup, .pth files or path discovery tools.
BOOT = b"""import sys
if sys.argv[1:] == ["native"]:
    import sysconfig
    for key in ("purelib", "platlib"):
        folder = sysconfig.get_path(key)
        if folder not in sys.path:
            sys.path.append(folder)
from electrical.__main__ import main
raise SystemExit(main())
"""
FILES = ("LICENSE", "electrical/__init__.py", "electrical/__main__.py",
         "electrical/radial.py", "electrical/native.py")


def portable():
    out = io.BytesIO()
    with ZipFile(out, "w") as archive:
        archive.writestr(ZipInfo("__main__.py"), BOOT)
        for name in FILES:
            path = offline_image.ROOT / name
            offline_image.check(path.resolve() == path and path.is_file(), "invalid source")
            archive.writestr(ZipInfo(name), path.read_bytes())
    return out.getvalue()


def bundle(base, pin):
    app = portable()
    layer = offline_image.layer_bytes({"opt/mog": None, "opt/mog/electrical.pyz": app})
    raw, meta = offline_image.assemble(base, pin, layer, "localhost/mog-radial",
                                       "electrical.pyz", ["native"])
    report = {"image": meta, "app": offline_image.digest(app), "native_import_verified": False}
    return {"electrical.pyz": app, "electrical.tar": raw,
            "manifest.json": encode(report).encode()}, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("build", "verify"))
    parser.add_argument("base", type=Path)
    parser.add_argument("pin")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        parts, result = bundle(args.base, args.pin)
        dest = args.directory
        if args.operation == "build":
            dest.mkdir(mode=0o700)
            for name, data in parts.items():
                with (dest / name).open("xb") as output:
                    output.write(data)
        offline_image.check(dest.is_dir() and not dest.is_symlink(), "bad directory")
        offline_image.check({p.name for p in dest.iterdir()} == set(parts), "unexpected contents")
        for name, data in parts.items():
            path = dest / name
            offline_image.check(path.is_file() and not path.is_symlink()
                                and path.stat().st_size == len(data)
                                and path.read_bytes() == data, "changed file")
    except offline_image.INVALID:
        print('{"status":"bundle-withheld"}', file=sys.stderr)
        return 2
    print(encode(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
