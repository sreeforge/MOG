"""Trusted entry point for an isolated interpreter, including MCP child processes."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from agents.__main__ import main

    raise SystemExit(main())
