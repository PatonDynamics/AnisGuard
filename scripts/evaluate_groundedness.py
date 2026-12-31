#!/usr/bin/env python3
"""Prepare isolated evidence-use challenges or grade captured client answers."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from anisguard.platform.groundedness_eval import evaluate, make_suite  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--output-dir", type=Path, required=True)
    grade = commands.add_parser("grade")
    grade.add_argument("--suite", type=Path, required=True)
    grade.add_argument("--observations", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        args.output_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
        suite = make_suite()
        for case in suite["cases"]:
            path = args.output_dir / (case["id"] + ".input.json")
            path.write_text(
                json.dumps(case["input"], indent=2) + "\n", encoding="utf-8"
            )
            os.chmod(path, 0o600)
        path = args.output_dir / "gold.private.json"
        path.write_text(json.dumps(suite, indent=2) + "\n", encoding="utf-8")
        os.chmod(path, 0o600)
        print(
            json.dumps(
                {
                    "status": "prepared_not_run",
                    "cases": len(suite["cases"]),
                    "directory": str(args.output_dir),
                    "warning": (
                        "Keep gold.private.json and other arms outside each "
                        "responding client's context/filesystem scope. "
                        "No model or MCP calls have been made."
                    ),
                }
            )
        )
        return 0
    suite = json.loads(args.suite.read_text(encoding="utf-8"))
    observations = json.loads(args.observations.read_text(encoding="utf-8"))
    report = evaluate(suite, observations)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
