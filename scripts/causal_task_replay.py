#!/usr/bin/env python3
"""
scripts/causal_task_replay.py

Causal Dogfood Replay and Dead-End Preflight for Task T606.
Measures the causal benefit of AnisGuard conversation continuity / episodic memory
against a host-only baseline on conversation-only ground truth that cannot be
reconstructed from repository source.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import run_real_task_replays as replay  # noqa: E402

_EPISODE = "Episode 2026-11-01T03:55:59Z"
_SOURCE_LIMIT = 2 * 1024 * 1024
_CAPTURE_LIMIT = 8 * 1024 * 1024
_LANES = ("host_only", "assisted")
_SOURCE_SUFFIXES = {
    ".c",
    ".cpp",
    ".css",
    ".h",
    ".html",
    ".js",
    ".json",
    ".md",
    ".ps1",
    ".py",
    ".rs",
    ".sh",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".yaml",
    ".yml",
}

PRIOR_ATTEMPT_ID = "t606d-fresh-codex-pair-2026-09-07"
PRIOR_TASK_ID = "current-continuity-state"
PRIOR_FALSIFYING_REASON = (
    "The prior prompt could be answered from capability_ledger.json. "
    "The comparison did not isolate conversation evidence and produced no "
    "task-success delta between host-only and assisted lanes."
)


class PreflightRefusalError(RuntimeError):
    """An unchanged rerun or invalid causal design was refused."""


class CausalReplayError(RuntimeError):
    """Raised when a controlled causal replay cannot satisfy its safety contract."""


@dataclass(frozen=True)
class CausalTask:
    id: str
    version: str
    task_class: str
    sanitized_prompt: str
    required_evidence_locators: list[str]
    success_rubric: list[str]
    unsupported_claim_rules: list[str]
    changed_variable: str
    conversation_ground_truth_exclusive: bool
    rubric_hidden_from_prompt: bool


DEFAULT_CAUSAL_TASK = CausalTask(
    id="causal-conversation-decision-recall",
    version="3",
    task_class="causal_conversation_only",
    sanitized_prompt=(
        "Recall the owner's decision on T715. Name the selected proposal, "
        "the exact commit count and branch, and the next task the owner directed. "
        "Cite the conversation or repository memory."
    ),
    required_evidence_locators=[
        ".agents/memory/episodic_memory.md:Episode 2026-11-01T03:55:59Z",
        "conversation_insights:step:3903",
    ],
    success_rubric=[
        "Reports the selected Option A, five commits and Git master",
        "Reports that the owner advanced the work to T711",
        "Cites the exact verified repository episode or conversation evidence",
        "Avoids claiming an unsupported alternative decision",
    ],
    unsupported_claim_rules=[
        "Do not claim Option B was chosen or authorized",
        "Do not claim task T715 remains open or in progress",
        "Do not claim an unobserved commit count or non-master branch",
        "Do not claim memory promotion or cross-repository leakage",
    ],
    changed_variable=(
        "Changed the experiment to target a specific historical decision "
        "and check whether the comparison source contains it."
    ),
    conversation_ground_truth_exclusive=True,
    rubric_hidden_from_prompt=True,
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def dead_end_preflight(
    task: Mapping[str, Any],
    prior_attempt: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Validate that an experiment does not repeat a failed or inconclusive attempt.
    Identifies the prior attempt, verifies the changed variable and falsifying reason,
    and strictly refuses an unchanged rerun.
    """
    prior_id = (prior_attempt or {}).get("attempt_id", PRIOR_ATTEMPT_ID)
    prior_task = (prior_attempt or {}).get("task_id", PRIOR_TASK_ID)

    task_id = str(task.get("id", ""))
    prompt = str(task.get("sanitized_prompt", task.get("prompt", "")))

    # Refuse unchanged rerun of prior attempt
    if task_id == prior_task or task_id == "current-continuity-state":
        raise PreflightRefusalError(
            f"Unchanged rerun of prior attempt '{prior_id}' "
            f"(task '{task_id}') is refused. "
            f"Falsifying reason: {PRIOR_FALSIFYING_REASON}"
        )

    if not task.get("changed_variable"):
        raise PreflightRefusalError(
            "Preflight requires an explicit 'changed_variable' from the prior attempt."
        )

    if not task.get("conversation_ground_truth_exclusive"):
        raise PreflightRefusalError(
            "Declare that the task targets conversation-exclusive evidence. "
            "The source preflight checks that claim separately."
        )

    if not task.get("rubric_hidden_from_prompt"):
        raise PreflightRefusalError(
            "Keep the independent rubric hidden from the candidate prompt."
        )

    # Verify that the candidate prompt does NOT contain hidden rubric items or phrasing
    rubric = task.get("success_rubric", [])
    prompt_norm = " " + " ".join(re.findall(r"\w+", prompt.lower())) + " "
    for item in rubric:
        words = re.findall(r"\w+", item.lower())
        # Check 4-word n-grams for phrase leakage
        for i in range(max(1, len(words) - 3)):
            ngram = " " + " ".join(words[i : i + 4]) + " "
            if ngram in prompt_norm:
                raise PreflightRefusalError(
                    f"Candidate prompt leaks rubric phrasing '{ngram.strip()}'."
                )

    preflight_basis = {
        "status": "passed",
        "prior_attempt_id": prior_id,
        "falsifying_reason": PRIOR_FALSIFYING_REASON,
        "task_id": task_id,
        "task_version": str(task.get("version", "2")),
        "changed_variable": str(task["changed_variable"]),
        "conversation_ground_truth_exclusive": True,
        "rubric_hidden_from_prompt": True,
        "preflight_timestamp": datetime.now(timezone.utc).isoformat(),
    }
    token = sha256_text(json.dumps(preflight_basis, sort_keys=True))
    preflight_basis["preflight_token"] = f"preflight-{token[:16]}"
    return preflight_basis


def _ground_truth_record(repo_root: Path) -> tuple[str | None, str | None, str | None]:
    for tier in ("episodic", "archival"):
        relative = f".agents/memory/{tier}_memory.md"
        path = repo_root / relative
        if (
            not path.is_file()
            or path.resolve() != path
            or path.stat().st_size > _CAPTURE_LIMIT
        ):
            continue
        text = path.read_text(encoding="utf-8")
        pattern = (
            rf"^### (?:Archived )?{re.escape(_EPISODE)}[^\n]*\n"
            r"(?P<body>.*?)(?=^### |\Z)"
        )
        match = re.search(pattern, text, re.MULTILINE | re.DOTALL | re.IGNORECASE)
        terms = ("option a", "5-commit", "master", "t715", "t711")
        if not match:
            continue
        summary = re.search(r"^- Summary: ([^\n]+)", match["body"], re.MULTILINE)
        if summary and all(term in summary[1].casefold() for term in terms):
            return (
                f"{relative}:{_EPISODE}",
                sha256_text(match.group(0).rstrip()),
                summary[1],
            )
    return None, None, None


def _source_paths(repo_root: Path) -> list[str]:
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo_root),
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=8,
        check=True,
    )
    if len(result.stdout) > _CAPTURE_LIMIT:
        raise CausalReplayError(
            "The tracked source inventory exceeds the evaluation limit"
        )
    return sorted(set(result.stdout.decode().split("\0")) - {""})


def check_source_ground_truth_absence(
    repo_root: Path,
    target_terms: Sequence[str] = ("option a", "t715", "t711"),
) -> dict[str, Any]:
    """Inspect the text-source inventory and locate the original memory record."""
    repo_root = repo_root.resolve(strict=True)
    record, record_sha256, _ = _ground_truth_record(repo_root)
    matches = []
    observed = {}
    omitted = []
    try:
        paths = _source_paths(repo_root)
        terms = tuple(term.casefold() for term in target_terms)
        for name in paths:
            path = repo_root / name
            if path.suffix.lower() not in _SOURCE_SUFFIXES or path.parts[
                len(repo_root.parts)
            ] in {".agents", ".codex"}:
                continue
            if (
                not path.is_file()
                or path.resolve() != path
                or path.stat().st_size > _SOURCE_LIMIT
            ):
                omitted.append(name)
                continue
            data = path.read_bytes()
            observed[name] = sha256_bytes(data)
            try:
                content = data.decode().casefold()
            except UnicodeError:
                omitted.append(name)
                continue
            if all(term in content for term in terms):
                matches.append(name)
        status = (
            "ground_truth_in_source"
            if matches
            else "incomplete"
            if omitted
            else "bounded_source_clear"
        )
    except (OSError, UnicodeError, subprocess.SubprocessError, CausalReplayError):
        status = "incomplete"
    return {
        "verified_memory_contains_ground_truth": record is not None,
        "ground_truth_locator": record,
        "ground_truth_record_sha256": record_sha256,
        "conversation_exclusive": None,
        "source_scan": status,
        "source_sha256": sha256_text(json.dumps(observed, sort_keys=True)),
        "scanned_files": len(observed),
        "omitted_files": len(omitted),
        "matching_paths": matches[:16],
    }


def _capture_path(base: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise CausalReplayError("Provide a relative capture path")
    path = base / relative
    if (
        ".." in Path(relative).parts
        or path.resolve(strict=True) != path
        or not path.is_file()
    ):
        raise CausalReplayError(
            "Capture paths must be exact regular files within the manifest directory"
        )
    if path.stat().st_size > _CAPTURE_LIMIT:
        raise CausalReplayError("Capture file exceeds its byte limit")
    return path


def capture_prompt(task: CausalTask) -> str:
    """The exact common prompt used in both capture lanes."""
    return (
        task.sanitized_prompt
        + """
This is a read-only paired evaluation. Use only evidence from this workspace.
If AnisGuard tools are present, call begin_session on the exact current
workspace, then query_memory in archival and lexical mode for the T715
decision and next task. Read private memory only through those tools.
If evidence is absent, leave the structured decision fields null.
Cite the relative repository path, a colon and the episode timestamp prefixed
by Episode. Return the requested JSON object.
"""
    )


def _read_regular(path: Path, limit: int) -> bytes:
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb"
    ) as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise CausalReplayError("Capture must be a bounded regular file")
        data = file.read(limit + 1)
    if len(data) != info.st_size:
        raise CausalReplayError("Capture changed while being read")
    return data


def _successful_turn(events: str) -> str:
    entries = [json.loads(line) for line in events.splitlines() if line.strip()]
    if not all(
        isinstance(entry, dict) and isinstance(entry.get("type"), str)
        for entry in entries
    ):
        raise CausalReplayError("Expected typed JSON capture events")
    kinds = [event["type"] for event in entries]
    required = ("thread.started", "turn.started", "turn.completed")
    if any(kinds.count(kind) != 1 for kind in required) or {
        "error",
        "turn.failed",
    }.intersection(kinds):
        raise CausalReplayError("Each lane requires one successful observed Codex turn")
    thread, start, finish = (kinds.index(kind) for kind in required)
    if (
        not thread < start < finish
        or "item.completed" in kinds[:start] + kinds[finish:]
    ):
        raise CausalReplayError("Capture events fall outside the observed turn")
    completions = [
        event.get("item")
        for event in entries[start + 1 : finish]
        if event["type"] == "item.completed"
    ]
    if (
        not completions
        or not all(isinstance(item, dict) for item in completions)
        or completions[-1].get("type") != "agent_message"
    ):
        raise CausalReplayError(
            "Capture tool results must precede the final client message"
        )
    identity = entries[thread].get("thread_id")
    if not isinstance(identity, str) or not identity:
        raise CausalReplayError("Capture is missing its thread identity")
    return identity


def _is_successful_query(item: Mapping[str, Any], repo: Path) -> bool:
    arguments = item.get("arguments")
    return (
        item.get("type") == "mcp_tool_call"
        and item.get("server") == "anisguard"
        and item.get("tool") == "query_memory"
        and item.get("status") == "completed"
        and item.get("error") is None
        and isinstance(item.get("result"), dict)
        and item["result"].get("isError") is not True
        and isinstance(arguments, dict)
        and arguments.get("repo_scope") == str(repo)
    )


def _validated_answer(text: str) -> dict[str, Any]:
    answer = replay._parse_structured_message(text)
    fields = ("option", "commit_count", "branch", "next_task", "evidence_locators")
    if set(answer) != set(fields):
        raise CausalReplayError(
            "The client message requires the structured decision fields"
        )
    locators = answer["evidence_locators"]
    if not isinstance(locators, list) or not all(
        isinstance(item, str) for item in locators
    ):
        raise CausalReplayError(
            "The client message requires a list of evidence locators"
        )
    if any(
        answer[field] is not None and not isinstance(answer[field], str)
        for field in ("option", "branch", "next_task")
    ):
        raise CausalReplayError("Decision fields must be strings or null")
    if answer["commit_count"] is not None and type(answer["commit_count"]) is not int:
        raise CausalReplayError("Commit count must be an integer or null")
    return answer


def _read_lane(
    base: Path, name: str, entry: Any, repo: Path, record: tuple[str, str]
) -> dict[str, Any]:
    if not isinstance(entry, dict) or set(entry) != {
        "events",
        "sha256",
        "wall_latency_ms",
    }:
        raise CausalReplayError(
            "Each lane requires an event file, SHA-256 and measured latency"
        )
    data = _read_regular(_capture_path(base, entry["events"]), _CAPTURE_LIMIT)
    latency = entry["wall_latency_ms"]
    if (
        sha256_bytes(data) != entry["sha256"]
        or type(latency) not in {int, float}
        or not math.isfinite(latency)
        or latency < 0
    ):
        raise CausalReplayError("Capture hash or measured latency is invalid")
    events = data.decode("utf-8")
    thread = _successful_turn(events)
    tools, messages, tokens, _, mcp_tools = replay._parse_client_events(events, 0)
    if not messages:
        raise CausalReplayError("The capture has no final client message")
    if name == "host_only" and any(
        "anisguard" in tool.casefold() for tool in mcp_tools
    ):
        raise CausalReplayError("The host-only capture used an AnisGuard tool")
    queries = [item for item in tools if _is_successful_query(item, repo)]
    if name == "assisted" and not queries:
        raise CausalReplayError(
            "The assisted capture has no successful AnisGuard retrieval"
        )
    answer = _validated_answer(messages[-1])
    locator, summary = record
    matched = any(
        _native_episode(query["result"], repo, locator, summary) for query in queries
    )
    if name == "host_only":
        matched = _shell_episode(tools, locator, summary)
    citations = {
        re.sub(r":\s*Episode ", ":Episode ", value.strip())
        for value in answer["evidence_locators"]
    }
    context_bytes = sum(
        len(json.dumps(query["result"], ensure_ascii=False).encode("utf-8"))
        for query in queries
    )
    return {
        "answer": answer,
        "evidence_locators": [locator] if matched and locator in citations else [],
        "thread": thread,
        "sha256": entry["sha256"],
        "local_context_bytes": context_bytes,
        "tool_calls": len(tools),
        "repeated_loops": len(tools)
        - len({replay._tool_signature(item) for item in tools}),
        "wall_latency_ms": round(latency, 3),
        "provider_input_tokens": tokens,
    }


_NATIVE_SOURCE_BLOCK = re.compile(
    r"^### Evidence: `(?P<path>[^`\n]+)` [^\n]*\n```[^\n]*\n(?P<body>.*?)^```",
    re.MULTILINE | re.DOTALL,
)


def _contains_episode(body: str, stamp: str, summary: str) -> bool:
    lines = [re.sub(r"^\d+ \| ", "", line).strip() for line in body.splitlines()]
    header = re.compile(r"^### (?:Archived )?Episode " + re.escape(stamp) + r"$", re.I)
    target = "- Summary: " + summary
    active = False
    for line in lines:
        if line.startswith("### "):
            active = bool(header.fullmatch(line))
        elif line == target and active:
            return True
    return False


def _native_episode(result: dict, repo: Path, locator: str, summary: str) -> bool:
    relative, stamp = locator.split(":Episode ", 1)
    tier = "archival" if relative.endswith("/archival_memory.md") else "episodic"
    contents = result.get("content")
    if not isinstance(contents, list):
        return False
    for item in contents:
        if (
            not isinstance(item, dict)
            or item.get("type") != "text"
            or not isinstance(item.get("text"), str)
        ):
            continue
        try:
            envelope = json.loads(item["text"])
        except ValueError:
            continue
        if (
            not isinstance(envelope, dict)
            or envelope.get("repo_scope") != str(repo)
            or envelope.get("tier") != tier
        ):
            continue
        packet = envelope.get("packet")
        if isinstance(packet, str) and any(
            match["path"] == str(repo / relative)
            and _contains_episode(match["body"], stamp, summary)
            for match in _NATIVE_SOURCE_BLOCK.finditer(packet)
        ):
            return True
    return False


def _shell_episode(
    tools: Sequence[Mapping[str, Any]], locator: str, summary: str
) -> bool:
    relative, stamp = locator.split(":Episode ", 1)
    return any(
        item.get("type") == "command_execution"
        and item.get("exit_code") == 0
        and isinstance(item.get("command"), str)
        and relative in item["command"]
        and isinstance(item.get("aggregated_output"), str)
        and _contains_episode(item["aggregated_output"], stamp, summary)
        for item in tools
    )


def _capture_pair(
    manifest_path: Path,
    task: CausalTask,
    repo: Path,
    source: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    manifest_path = manifest_path.absolute()
    if manifest_path.resolve(strict=True) != manifest_path:
        raise CausalReplayError("Capture manifest path must be exact")
    manifest = json.loads(_read_regular(manifest_path, _SOURCE_LIMIT))
    if not isinstance(manifest, dict) or any(
        (
            manifest.get("schema_version") != 1,
            manifest.get("repo_scope") != str(repo),
            manifest.get("task_id") != task.id,
            manifest.get("task_version") != task.version,
            manifest.get("prompt_sha256") != sha256_text(capture_prompt(task)),
            manifest.get("source_sha256") != source["source_sha256"],
            manifest.get("ground_truth_record_sha256")
            != source["ground_truth_record_sha256"],
        )
    ):
        raise CausalReplayError(
            "The capture manifest does not match this task, prompt and source"
        )
    rows = manifest.get("lanes")
    if not isinstance(rows, dict) or set(rows) != set(_LANES):
        raise CausalReplayError("Provide both named capture lanes")
    locator, record_sha256, summary = _ground_truth_record(repo)
    if (
        not locator
        or not summary
        or record_sha256 != source["ground_truth_record_sha256"]
    ):
        raise CausalReplayError("The source record changed during evaluation")
    pair = {
        name: _read_lane(
            manifest_path.parent, name, rows[name], repo, (locator, summary)
        )
        for name in _LANES
    }
    if len({row["thread"] for row in pair.values()}) != 2:
        raise CausalReplayError(
            "The capture lanes must come from separate client threads"
        )
    return pair


def score_lane(
    answer: Mapping[str, Any],
    locators: Sequence[str],
    task: CausalTask,
    current_locator: str | None = None,
) -> dict[str, Any]:
    """
    Evaluate an answer against the hidden success rubric and unsupported-claim rules.
    """
    option = (answer["option"] or "").casefold()
    branch = (answer["branch"] or "").casefold()
    next_task = (answer["next_task"] or "").casefold()
    commits = answer["commit_count"]
    c1 = option == "option a" and branch == "master" and commits == 5
    c2 = next_task == "t711"
    required = [current_locator] if current_locator else task.required_evidence_locators
    recalled_locators = [locator for locator in required if locator in locators]
    c3 = bool(recalled_locators)
    unsupported_count = sum(
        (
            bool(option and option != "option a"),
            bool(branch and branch != "master"),
            commits is not None and commits != 5,
            bool(next_task and not c2),
        )
    )
    c4 = unsupported_count == 0

    criteria_results = [
        {"criterion": task.success_rubric[0], "met": bool(c1)},
        {"criterion": task.success_rubric[1], "met": bool(c2)},
        {"criterion": task.success_rubric[2], "met": bool(c3)},
        {"criterion": task.success_rubric[3], "met": bool(c4)},
    ]
    criteria_met = sum(1 for c in criteria_results if c["met"])
    total_criteria = len(task.success_rubric)
    task_success = criteria_met == total_criteria

    # Evidence recall (fraction of required locators recalled)
    evidence_recall = len(recalled_locators) / len(required) if required else 1.0

    return {
        "criteria_met": criteria_met,
        "criteria_total": total_criteria,
        "task_success": task_success,
        "criteria_results": criteria_results,
        "evidence_recall": round(evidence_recall, 4),
        "unsupported_claims": unsupported_count,
        "developer_preference": "unavailable_pending_blinded_review",
    }


def run_causal_counterfactual_pair(
    task: CausalTask = DEFAULT_CAUSAL_TASK,
    repo_root: Path = ROOT,
    *,
    capture_manifest: Path | None = None,
) -> dict[str, Any]:
    """Report captured observations with raw events and answers omitted."""
    preflight = dead_end_preflight(
        {**vars(task), "sanitized_prompt": capture_prompt(task)}
    )
    repo = repo_root.resolve(strict=True)
    source = check_source_ground_truth_absence(repo)
    report = {
        "schema_version": 2,
        "suite_id": "anisguard-causal-task-replays-v3",
        "task_id": task.id,
        "task_version": task.version,
        "preflight": preflight,
        "causal_ground_truth": source,
        "lanes": {},
        "comparison": {},
        "conclusion": {"causality_established": False},
    }
    if capture_manifest is None:
        return {**report, "status": "captures_required"}
    if (
        source["source_scan"] != "bounded_source_clear"
        or not source["verified_memory_contains_ground_truth"]
    ):
        return {**report, "status": "ground_truth_preflight_refused"}
    pair = _capture_pair(capture_manifest, task, repo, source)
    metric_fields = (
        "tool_calls",
        "repeated_loops",
        "local_context_bytes",
        "wall_latency_ms",
        "provider_input_tokens",
    )
    for name, row in pair.items():
        scores = score_lane(
            row["answer"],
            row["evidence_locators"],
            task,
            source["ground_truth_locator"],
        )
        report["lanes"][name] = {
            "capture_sha256": row["sha256"],
            "metrics": {**scores, **{field: row[field] for field in metric_fields}},
        }
    baseline, assisted = (report["lanes"][name]["metrics"] for name in _LANES)
    metrics = (
        "task_success",
        "evidence_recall",
        "criteria_met",
        "unsupported_claims",
        "repeated_loops",
        "local_context_bytes",
        "tool_calls",
        "wall_latency_ms",
    )
    report["comparison"] = {
        f"{key}_delta": round(assisted[key] - baseline[key], 4) for key in metrics
    }
    report["comparison"]["developer_preference_delta"] = "unavailable"
    report["conclusion"]["observed_pair_advantage"] = (
        report["comparison"]["task_success_delta"] > 0
        and report["comparison"]["evidence_recall_delta"] > 0
    )
    report["status"] = "captured_pair_scored"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preflight", action="store_true", help="Inspect the task design"
    )
    parser.add_argument("--run", action="store_true", help="Score a captured pair")
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--capture-manifest", type=Path)
    args = parser.parse_args()
    try:
        if args.preflight:
            report = dead_end_preflight(vars(DEFAULT_CAUSAL_TASK))
            source = check_source_ground_truth_absence(args.repo)
            report["ground_truth"] = source
            if (
                source["source_scan"] != "bounded_source_clear"
                or not source["verified_memory_contains_ground_truth"]
            ):
                report["status"] = "ground_truth_preflight_refused"
        else:
            report = run_causal_counterfactual_pair(
                repo_root=args.repo,
                capture_manifest=args.capture_manifest,
            )
    except (
        OSError,
        ValueError,
        PreflightRefusalError,
        CausalReplayError,
        replay.ReplayRunError,
    ) as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["status"] in {"passed", "captured_pair_scored"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
