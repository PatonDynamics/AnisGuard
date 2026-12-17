#!/usr/bin/env python3
"""Repository-local CLI for reusable explicit liaison host preparation/recovery."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from anisguard.liaison.liaison_adapter import (
    main,  # noqa: E402 - load the repository implementation
)

if __name__ == "__main__":
    raise SystemExit(main())
