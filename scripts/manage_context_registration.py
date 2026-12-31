#!/usr/bin/env python3
"""Preview, apply, inspect, and reverse the reviewed context runtime routes."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow the normal `python3 path/to/script.py` entry point from any directory.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.platform import deployment_transaction as tx  # noqa: E402
from anisguard.platform import runtime_registration as registration  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", default=".", help="Repository root; defaults to current directory"
    )
    commands = parser.add_subparsers(dest="action", required=True)
    p = commands.add_parser("preview")
    p.add_argument("--runtime", required=True)
    p.add_argument("--qualification", required=True)
    p.add_argument(
        "--workspace-controller-only",
        action="store_true",
        help="Repair just the workspace controller binding",
    )
    p.add_argument(
        "--exact-repo",
        action="store_true",
        help="Preserve runtime bindings for other repositories",
    )
    p.add_argument(
        "--unified",
        action="store_true",
        help="Include unified Antigravity plugin, hooks, and global targets",
    )
    p = commands.add_parser("apply")
    p.add_argument("--preview-id", required=True)
    p.add_argument("--preview-sha256", required=True)
    p = commands.add_parser("inspect")
    p.add_argument("--preview-id", required=True)
    p = commands.add_parser("reverse")
    p.add_argument("--preview-id", required=True)
    args = parser.parse_args()
    root = tx.safe(Path(args.repo)).resolve(strict=True)
    caller_root = tx.safe(Path.cwd()).resolve(strict=True)
    if root != caller_root:
        raise ValueError("--repo must name the current canonical repository")
    if args.action == "preview":
        result = registration.preview(
            root,
            Path(args.runtime),
            Path(args.qualification),
            workspace_controller_only=args.workspace_controller_only,
            unified=args.unified,
            include_siblings=not args.exact_repo,
        )
    elif args.action == "apply":
        result = registration.apply(root, args.preview_id, args.preview_sha256)
    elif args.action == "inspect":
        result = registration.inspect(root, args.preview_id)
    else:
        result = registration.reverse(root, args.preview_id)
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
