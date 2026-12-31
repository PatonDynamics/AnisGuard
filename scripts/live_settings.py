#!/usr/bin/env python3
"""Bounded JSON bridge for native chat and installed HTTP settings interfaces."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from anisguard.core import live_settings
from anisguard.platform import preference_transaction


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--saved-config")
    request_group = parser.add_mutually_exclusive_group()
    request_group.add_argument("--request-hex")
    request_group.add_argument("--request-file")
    args = parser.parse_args()
    try:
        if args.request_hex is not None:
            if len(args.request_hex) > 2 * preference_transaction.MAX_BYTES:
                raise ValueError("Settings request exceeds bound")
            raw = bytes.fromhex(args.request_hex)
        elif args.request_file:
            _before, raw = preference_transaction._snapshot(args.request_file)
            if raw is None:
                raise ValueError("Missing settings request")
        else:
            raw = sys.stdin.buffer.read(preference_transaction.MAX_BYTES + 1)
        request = preference_transaction.parse(raw)
        result = live_settings.dispatch(args.repo, request, args.saved_config)
        print(json.dumps(result, allow_nan=False))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"success": False, "error": str(exc)[:500]}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
