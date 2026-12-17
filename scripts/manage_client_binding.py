#!/usr/bin/env python3
"""Preview, apply, or reverse one receipt-bound desktop MCP binding."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_client_binding():
    """Load the repository module when this file is run as a script."""
    sys.path.insert(0, str(ROOT))
    from anisguard.platform import client_binding

    return client_binding


client_binding = _load_client_binding()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("preview", "apply", "reverse"))
    parser.add_argument("--client", choices=client_binding.SUPPORTED_CLIENTS)
    parser.add_argument("--repo")
    parser.add_argument("--runtime-root", default=str(ROOT))
    parser.add_argument("--global-memory-root")
    parser.add_argument("--home")
    parser.add_argument("--expected-pre-hash")
    parser.add_argument("--expected-post-hash")
    parser.add_argument("--receipt-dir")
    parser.add_argument("--show-post-content", action="store_true")
    args = parser.parse_args()

    if args.operation == "reverse":
        if not args.receipt_dir:
            parser.error("reverse requires --receipt-dir")
        result = client_binding.reverse(args.receipt_dir)
    else:
        required = {
            "--client": args.client,
            "--repo": args.repo,
            "--global-memory-root": args.global_memory_root,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            parser.error(f"{args.operation} requires {', '.join(missing)}")
        if args.operation == "preview":
            result = client_binding.preview(
                args.repo,
                args.client,
                args.runtime_root,
                args.global_memory_root,
                home=args.home,
            )
            if not args.show_post_content:
                result.pop("post_content", None)
        else:
            if not (
                args.expected_pre_hash and args.expected_post_hash and args.receipt_dir
            ):
                parser.error(
                    "apply requires --expected-pre-hash, --expected-post-hash, "
                    "and --receipt-dir"
                )
            result = client_binding.apply(
                args.repo,
                args.client,
                args.runtime_root,
                args.global_memory_root,
                home=args.home,
                expected_pre_hash=args.expected_pre_hash,
                expected_post_hash=args.expected_post_hash,
                receipt_dir=args.receipt_dir,
            )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result.get("available", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
