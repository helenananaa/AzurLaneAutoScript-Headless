#!/usr/bin/env python3
"""Launch from a checkout without installing ALAS, ADB or the game adapter."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
    from alas_headless.tui.__main__ import main

    raise SystemExit(main())
