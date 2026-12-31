#!/usr/bin/env python3
"""Print the read-only T503 client capability and version matrix."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from anisguard.platform import client_capability  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--home")
    parser.add_argument("--contract", default=str(client_capability.CONTRACT_PATH))
    args = parser.parse_args()
    try:
        report = client_capability.build_report(
            args.repo,
            home=args.home,
            contract_path=args.contract,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"available": False, "reason": str(exc)}, indent=2))
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
