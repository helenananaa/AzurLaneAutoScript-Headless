#!/usr/bin/env python3
"""Launch the prebuilt console without importing the game runtime."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
    from alas_headless.webui.__main__ import main

    raise SystemExit(main())
