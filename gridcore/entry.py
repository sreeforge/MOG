"""Linux image entry point under Python -I -B -S."""
import sys

if __name__ == "__main__":
    sys.path.extend(["/opt/mog", "/opt/lfe/python"])
    from gridcore.__main__ import main

    raise SystemExit(main())
