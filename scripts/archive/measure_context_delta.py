#!/usr/bin/env python3
"""Print aggregate local context estimates for one explicit repository."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_estimators():
    """Load repository estimators when this file is run as a script."""
    sys.path.insert(0, str(ROOT))
    from anisguard.platform.context_estimator import (
        estimate_repository_context,
        estimate_token_range,
    )

    return estimate_repository_context, estimate_token_range


estimate_repository_context, estimate_token_range = _load_estimators()


def _request(process, payload):
    process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
    process.stdin.flush()
    response = process.stdout.readline()
    if not response:
        raise RuntimeError("gem-core MCP closed before returning a response")
    return json.loads(response)


def measure_query_packets(
    repo: Path, binary: Path, queries: list[str], context_percent: int
) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="anisguard-context-measure-") as temp:
        temporary = Path(temp)
        (temporary / ".agents").mkdir()
        (temporary / ".agents" / "shield_config.json").write_text(
            json.dumps({"context_limit_percent": context_percent}),
            encoding="utf-8",
        )
        process = subprocess.Popen(
            [str(binary), "mcp"],
            cwd=temporary,
            env={
                **os.environ,
                "ANISGUARD_REPO_ROOT": str(repo),
                "GEM_CORE_INDEX_PATH": str(temporary / "index.bin"),
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        packet_sizes = []
        try:
            _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {},
                },
            )
            process.stdin.write(
                '{"jsonrpc":"2.0","method":"notifications/initialized","params":{}}\n'
            )
            process.stdin.flush()
            for request_id, query in enumerate(queries, start=2):
                response = _request(
                    process,
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "method": "tools/call",
                        "params": {
                            "name": "query_memory",
                            "arguments": {
                                "repo_scope": str(repo),
                                "query": query,
                            },
                        },
                    },
                )
                packet = response["result"]["content"][0]["text"]
                packet_sizes.append(len(packet.encode("utf-8")))
        finally:
            if process.stdin:
                process.stdin.close()
            process.wait(timeout=30)
    return {
        "queries": len(packet_sizes),
        "packet_bytes": {
            "minimum": min(packet_sizes, default=0),
            "maximum": max(packet_sizes, default=0),
            "mean": round(sum(packet_sizes) / max(1, len(packet_sizes))),
        },
        "packet_estimated_tokens": {
            "minimum": estimate_token_range(min(packet_sizes, default=0)),
            "maximum": estimate_token_range(max(packet_sizes, default=0)),
        },
        "status": "observed_local_packets_not_provider_prompt_usage",
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Measure local indexable text, detected instruction surfaces, and "
            "the AnisGuard evidence-packet cap. This does not measure provider usage."
        )
    )
    parser.add_argument("--repo", required=True, help="exact repository path")
    parser.add_argument(
        "--context-percent",
        type=int,
        default=20,
        help="AnisGuard context setting from 0 to 100 (default: 20)",
    )
    parser.add_argument(
        "--binary",
        help=(
            "optional gem-core path; required when one or more --query values are used"
        ),
    )
    parser.add_argument(
        "--query",
        action="append",
        default=[],
        help="safe representative query; repeat to measure multiple local packets",
    )
    args = parser.parse_args()
    repo = Path(args.repo).resolve()
    report = estimate_repository_context(repo, args.context_percent)
    if args.query:
        if not args.binary:
            parser.error("--binary is required when --query is supplied")
        report["observed_query_packets"] = measure_query_packets(
            repo,
            Path(args.binary).resolve(),
            args.query,
            args.context_percent,
        )
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
