#!/usr/bin/env python3
"""Explicit CLI management; installation requires the exact printed preview ID."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from anisguard.platform import antigravity_cli  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation",
        choices=["status", "preview-install", "install", "probe", "connection"],
    )
    parser.add_argument("--acknowledge-preview")
    args = parser.parse_args()
    try:
        if args.operation == "preview-install":
            result = antigravity_cli.install_preview(ROOT)
        elif args.operation == "install":
            result = antigravity_cli.install(ROOT, args.acknowledge_preview)
        else:
            import server

            enabled = server.load_config().get("antigravity-cli-checks", False)
            if args.operation == "probe":
                result = antigravity_cli.probe(ROOT, enabled)
            elif args.operation == "connection":
                result = antigravity_cli.connection_probe(ROOT, enabled)
            else:
                result = antigravity_cli.status(ROOT, enabled)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, TimeoutError) as exc:
        print(json.dumps({"success": False, "error": str(exc)}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
