#!/usr/bin/env python3
"""Reproduce controller latency without enabling repository learning.

The timing report retains bounded metadata, operation probes, and hashes. The
optional isolated learning mode writes experimental captures only inside its
new selected directory. Startup is separate from the configured per-turn
deadline; route wall time includes the first startup. Run on a quiet repository
to avoid intentionally invalidating native source identity during measurement.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anisguard.controller.context_controller_engine import (  # noqa: E402
    ControllerEngine,
)
from context_controller_host import (  # noqa: E402
    HOST_CLIENT_ID,
    build_host_request,
    host_run_result,
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def process_memory(pid):
    """Linux native-process resident/high-water memory, sampled outside timing."""
    try:
        lines = Path(f"/proc/{pid}/status").read_text().splitlines()
    except (FileNotFoundError, PermissionError):
        return {}
    wanted = {"VmRSS", "VmHWM", "VmSize"}
    return {
        key: int(value.split()[0])
        for line in lines
        if ":" in line
        for key, value in [line.split(":", 1)]
        if key in wanted
    }


def instrument(native, records):
    original = native._request

    def measured(payload, deadline_s=None):
        began = time.perf_counter()
        record = {"operation": payload.get("op"), "allowance_s": deadline_s}
        if "query" in payload:
            record["query"] = payload["query"]
        if "tier" in payload:
            record["tier"] = payload["tier"]
        record["selected_count"] = len(payload.get("selected_ids", []))
        try:
            result = original(payload, deadline_s)
            record.update(
                {
                    "success": True,
                    "native_timings_ms": result.get("timings_ms", {}),
                    "counters": result.get("counters", {}),
                    "candidate_count": len(result.get("candidates", [])),
                    "candidate_paths": sorted(
                        {x["path"] for x in result.get("candidates", [])}
                    ),
                    "emitted_paths": sorted(
                        {x["path"] for x in result.get("emitted", [])}
                    ),
                    "emitted_spans": result.get("emitted", []),
                    "native_packet_sha256": hashlib.sha256(
                        result["packet"].encode()
                    ).hexdigest()
                    if "packet" in result
                    else None,
                    "candidate_evidence_sha256": hashlib.sha256(
                        json.dumps(result["candidates"], sort_keys=True).encode()
                    ).hexdigest()
                    if "candidates" in result
                    else None,
                }
            )
            return result
        except Exception as error:
            record.update(
                {
                    "success": False,
                    "error_type": type(error).__name__,
                    "error": str(error),
                }
            )
            raise
        finally:
            record["wall_ms"] = (time.perf_counter() - began) * 1000
            records.append(record)

    native._request = measured


def trial(args, ordinal):
    records = []
    began = time.perf_counter()
    try:
        engine = ControllerEngine(args.repo, args.native, enable_learning=False)
    except Exception as error:
        return {
            "ordinal": ordinal,
            "success": False,
            "failure_stage": "engine_construction",
            "engine_construction_ms": (time.perf_counter() - began) * 1000,
            "error_type": type(error).__name__,
            "error": str(error),
            "operations": [],
            "turns": [],
        }
    constructed = time.perf_counter()
    out = {
        "ordinal": ordinal,
        "engine_construction_ms": (constructed - began) * 1000,
        "native_startup_ms": engine.native.startup_ms,
        "startup_timings_ms": engine.native.startup_timings_ms,
        "prepared_index": engine.native.prepared_index,
        "index_revision": engine.native.index_revision,
        "native_process_id": engine.native._process.pid,
        "native_memory_ready_kib": process_memory(engine.native._process.pid),
        "learning_enabled": engine.learning is not None,
        "operations": records,
        "turns": [],
    }
    instrument(engine.native, records)
    try:
        open_began = time.perf_counter()
        opened = engine.dispatch(
            {"op": "open", "repo_scope": str(args.repo), "client_id": HOST_CLIENT_ID}
        )
        out["context_open_ms"] = (time.perf_counter() - open_began) * 1000
        handle = opened["context_handle"]
        out["configuration_ack"] = engine.scopes.freeze(handle, HOST_CLIENT_ID)
        out["selection_preparation"] = opened.get("preparation")
        out["selection_preparation_ms"] = engine.preparation_ms
        for repeat in range(args.turns):
            turn_began = time.perf_counter()
            row = {"repeat": repeat, "operation_offset": len(records)}
            out["turns"].append(row)
            try:
                request = build_host_request(engine, args.request)
                row["request_id"] = request["request_id"]
                result = engine.run(
                    handle,
                    HOST_CLIENT_ID,
                    request,
                    turn_override={"deadline_ms": args.deadline_ms},
                )
                delivered_began = time.perf_counter()
                host_result = host_run_result(result, context_handle=handle)
                serialized = json.dumps(
                    host_result, ensure_ascii=False, allow_nan=False
                ).encode()
                row.update(
                    {
                        "success": True,
                        "host_envelope_ms": (time.perf_counter() - delivered_began)
                        * 1000,
                        "total_ms": result["total_ms"],
                        "retrieval_end_to_end_ms": result["retrieval_end_to_end_ms"],
                        "queue_ms": result["queue_ms"],
                        "personal_context_ms": result["personal_context_ms"],
                        "retrieval_target_met": result["retrieval_target_met"],
                        "requirements": [x["id"] for x in result["requirements"]],
                        "stage_timings_ms": [
                            {"stage": x["stage"], "ms": x["ms"]}
                            for x in result["trace"]
                        ],
                        "selected_count": len(result["selected_ids"]),
                        "assessment_state": result["assessment"].get("state"),
                        "assessment_gaps": result["assessment"].get("gaps"),
                        "learning_capture_ms": result.get("learning_capture_ms"),
                        "packet_sha256": host_result["delivery"]["packet_sha256"],
                        "packet_bytes": host_result["delivery"]["packet_utf8_bytes"],
                        "host_envelope_bytes": len(serialized),
                        "delivery_boundary": (
                            "in-process ordinary host adapter envelope serialized; "
                            "no real MCP client acceptance"
                        ),
                    }
                )
            except Exception as error:
                row.update(
                    {
                        "success": False,
                        "error_type": type(error).__name__,
                        "error": str(error),
                    }
                )
            finally:
                row["wall_ms"] = (time.perf_counter() - turn_began) * 1000
                row["operation_count"] = len(records) - row["operation_offset"]
            if engine.native._closed:
                out["stopped_reason"] = "native transport closed after request failure"
                break
        if out["turns"]:
            out["first_construction_plus_turn_ms"] = (
                out["engine_construction_ms"]
                + out["context_open_ms"]
                + out["turns"][0]["wall_ms"]
            )
    finally:
        out["native_memory_after_turns_kib"] = process_memory(
            engine.native._process.pid
        )
        close_began = time.perf_counter()
        engine.close()
        out["close_ms"] = (time.perf_counter() - close_began) * 1000
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--turns", type=int, default=2)
    parser.add_argument("--deadline-ms", type=int, default=2500)
    parser.add_argument("--request-file", type=Path)
    parser.add_argument(
        "--isolated-learning-dir",
        type=Path,
        help=(
            "Opt in only to a new learning store inside this repo; "
            "never the live .agents store"
        ),
    )
    parser.add_argument(
        "--text",
        default=(
            "Diagnose context_controller_engine.py request timeout and validate "
            "tests before changing its deadline handling."
        ),
    )
    args = parser.parse_args()
    args.repo = args.repo.resolve(strict=True)
    args.native = args.native.resolve(strict=True)
    args.request = (
        json.loads(args.request_file.read_text())
        if args.request_file
        else {
            "text": args.text,
            "project_purpose": (
                "Maintain AnisGuard scoped controller retrieval, meaningful "
                "evidence delivery and request deadlines."
            ),
        }
    )
    if args.isolated_learning_dir:
        args.isolated_learning_dir = args.isolated_learning_dir.resolve()
        args.isolated_learning_dir.relative_to(args.repo)
        if args.isolated_learning_dir.exists():
            parser.error(
                "isolated learning path must be new to prevent accidental "
                "use of real state"
            )
        if (
            args.isolated_learning_dir
            == args.repo / ".agents/experimental-controller/learning"
        ):
            parser.error("real learning store is forbidden")
    if args.trials < 1 or args.turns < 1:
        parser.error("trials and turns must be positive")
    paths = sorted(ROOT.glob("context_controller*.py"))
    paths += [ROOT / "context_controller_presets.json", ROOT / "gem-core.cpp"]
    paths += [args.native, Path(__file__).resolve()]
    before = {str(p): sha(p) for p in paths}
    document = {
        "schema_version": 1,
        "label": args.label,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "repo_scope": str(args.repo),
        "native_binary": str(args.native),
        "python": sys.version,
        "platform": platform.platform(),
        "command": sys.argv,
        "request": args.request,
        "deadline_ms": args.deadline_ms,
        "learning_enabled": bool(args.isolated_learning_dir),
        "learning_store": str(args.isolated_learning_dir)
        if args.isolated_learning_dir
        else None,
        "learning_state": (
            "isolated blank reviewed state; measured captures never enter "
            "actual learning store"
        )
        if args.isolated_learning_dir
        else "disabled",
        "source_hashes_before": before,
        "trials": [],
        "measurement_limits": [
            "Process-cold versus persistent process measured; kernel filesystem "
            "cache is not dropped.",
            "Derived native cache can be reused or refreshed; no model fitting, "
            "memory promotion or configuration writes. Optional isolated learning "
            "captures stay in the new selected directory.",
            "Includes real native corpus retrieval/rendering and in-process "
            "host serialization; actual loaded host acceptance is separate.",
        ],
    }
    for ordinal in range(args.trials):
        document["trials"].append(trial(args, ordinal))
    document["source_hashes_after"] = {str(p): sha(p) for p in paths}
    document["sources_stable_during_measurement"] = (
        before == document["source_hashes_after"]
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, indent=2) + "\n")
    print(
        json.dumps(
            {
                "output": str(args.output),
                "stable": document["sources_stable_during_measurement"],
                "trials": [
                    {
                        "startup_ms": x.get("native_startup_ms"),
                        "error": x.get("error"),
                        "turns": [
                            {k: r.get(k) for k in ("success", "wall_ms", "error")}
                            for r in x["turns"]
                        ],
                    }
                    for x in document["trials"]
                ],
            }
        )
    )


if __name__ == "__main__":
    main()
