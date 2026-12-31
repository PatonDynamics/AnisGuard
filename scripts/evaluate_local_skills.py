#!/usr/bin/env python3
"""Inventory repository skills and measure two verification schedules locally."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import run_liaison_circuit_breaker as circuit  # noqa: E402

_PAPER = "https://arxiv.org/html/2602.12670v4"
_MAX_FILE = 256 * 1024
_COMPARE = threading.Lock()
_STEP = re.compile(r"^\s*(?:\d+\.|[-*])\s+\S")
_CASES = (
    (
        "normalise-owner-status",
        (
            "return text.lower()",
            "return text.strip().lower()",
            "return ' '.join(text.lower().split())",
        ),
        "assert apply('  READY  Now ') == 'ready now'",
    ),
    (
        "clamp-context-budget",
        (
            "return min(value, 64)",
            "return max(0, min(value, 64))",
            "return max(0, min(value, 64)) if type(value) is int else 0",
        ),
        "assert apply(87) == 64 and apply(-7) == 0 and apply(None) == 0",
    ),
)


def _scope(repo: Path | str) -> Path:
    root = Path(repo)
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Use the exact canonical repository directory.")
    return root


def _read_skill_file(repo: Path, path: Path) -> bytes | None:
    try:
        initial = path.lstat()
        if (
            not stat.S_ISREG(initial.st_mode)
            or initial.st_nlink != 1
            or initial.st_size > _MAX_FILE
        ):
            return None
        raw = circuit._read_candidate(repo, path.relative_to(repo).as_posix())
        return raw if len(raw) <= _MAX_FILE else None
    except (OSError, ValueError):
        return None


def _skill_modules(folder: Path):
    yield folder / "SKILL.md"
    for name in ("references", "scripts"):
        area = folder / name
        if area.is_symlink() or not area.is_dir():
            continue
        for parent, directories, names in os.walk(area, followlinks=False):
            depth = len(Path(parent).relative_to(area).parts)
            directories[:] = (
                sorted(d for d in directories if not d.startswith("."))
                if depth < 3
                else []
            )
            for filename in sorted(names):
                if not filename.startswith("."):
                    yield Path(parent) / filename


def _skill_inventory(repo: Path, folder: Path) -> dict | None:
    rows = []
    from itertools import islice

    for path in islice(_skill_modules(folder), 64):
        raw = _read_skill_file(repo, path)
        if raw is None:
            if path.name == "SKILL.md" and not rows:
                return None
            continue
        steps = sum(
            bool(_STEP.match(line))
            for line in raw.decode("utf-8", "replace").splitlines()
        )
        rows.append((len(raw), steps, hashlib.sha256(raw).hexdigest()))
    if not rows:
        return None
    modules = len(rows)
    size = sum(row[0] for row in rows)
    steps = sum(row[1] for row in rows)
    return {
        "skill": folder.name,
        "module_count": modules,
        "bytes": size,
        "estimated_tokens": (size + 3) // 4,
        "instruction_list_items": steps,
        "instruction_list_items_per_kib": round(steps * 1024 / max(1, size), 2),
        "footprint": "single_module"
        if modules == 1
        else "2_or_3_modules"
        if modules <= 3
        else "larger_bundle",
        "content_sha256": hashlib.sha256(
            "".join(row[2] for row in rows).encode()
        ).hexdigest(),
    }


def inventory(repo: Path | str) -> dict:
    root = _scope(repo)
    directory = root / ".agents" / "skills"
    if any(path.is_symlink() for path in (directory, directory.parent)):
        raise ValueError("Skill directory must stay inside this repository.")
    from itertools import islice

    rows = [
        row
        for path in islice(
            sorted(directory.iterdir()) if directory.is_dir() else (), 100
        )
        if path.is_dir()
        and not path.is_symlink()
        and (row := _skill_inventory(root, path))
    ]
    return {
        "success": True,
        "repo_scope": str(root),
        "skills": rows,
        "paper": _PAPER,
        "basis": "Repository SKILL.md files and bounded references/scripts. Token counts use a four-byte estimate.",
    }


def _gate_sample(root: Path, before: bytes) -> dict:
    started = time.perf_counter()
    source = root / "exercise.py"
    files, identities, errors = circuit._candidate_records(
        root, [source], {"exercise.py": before}
    )
    if errors:
        raise ValueError("The exercise could not bind its candidate bytes.")
    report, error = circuit._candidate_validation_report(root, files)
    if error:
        raise ValueError("The exercise shield analysis could not run.")
    argv, tests, test_error = circuit._bound_test_selection(
        root, None, None, [sys.executable, "-m", "pytest", "tests/test_exercise.py"]
    )
    manifest = {
        "schema": "circuit_candidate_manifest.v1",
        "repo_scope": str(root),
        "candidate_files": identities,
        "test_files": tests,
        "tests_argv": argv,
        "test_binding_error": test_error,
    }
    manifest["manifest_sha256"] = circuit._digest(manifest)
    gates = [
        circuit.run_gate1_syntax(root, files),
        circuit.run_gate2_call_invariants(root, files),
        circuit.run_gate3_backend_shields(root, report, identities),
        circuit.run_gate4_integration_tests(root, argv, manifest),
    ]
    run = gates[-1].get("runner", {})
    return {
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        "verifier_processes": int(type(run.get("process_pid")) is int),
        "log_bytes": run.get("output_bytes_seen", 0),
        "gates": [gate["status"] for gate in gates],
    }


def _measure(case, schedule, root):
    name, changes, assertion = case
    root.mkdir()
    core = root / ".agents" / "memory"
    core.mkdir(parents=True)
    (core / "core_memory.md").write_text("# Benchmark fixture\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests/test_exercise.py").write_text(
        "from exercise import apply\n\ndef test_outcome():\n    " + assertion + "\n",
        encoding="utf-8",
    )
    candidate = root / "exercise.py"
    history = []
    parameter = "text" if name == "normalise-owner-status" else "value"
    before = f"def apply({parameter}):\n    return {parameter}\n".encode()
    for index, revision in enumerate(changes, 1):
        candidate.write_text(
            f"def apply({parameter}):\n    {revision}\n", encoding="utf-8"
        )
        if schedule == "per_item_verification" or index == len(changes):
            history.append(_gate_sample(root, before))
    return {
        "schedule": schedule,
        "fixture": name,
        "candidate_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest(),
        "verification_ms": round(sum(row["elapsed_ms"] for row in history), 2),
        "verification_processes": sum(row["verifier_processes"] for row in history),
        "test_log_bytes": sum(row["log_bytes"] for row in history),
        "final_gates": history[-1]["gates"],
        "checks": history,
    }


def compare(repo: Path | str) -> dict:
    root = _scope(repo)
    if getattr(sys, "frozen", False) or os.name != "posix":
        return {
            "success": False,
            "status": "unavailable",
            "repo_scope": str(root),
            "reason": "This comparison requires the source Python development backend.",
        }
    if not _COMPARE.acquire(blocking=False):
        return {
            "success": False,
            "status": "busy",
            "repo_scope": str(root),
            "reason": "A local verification comparison is already running.",
        }
    try:
        results = []
        schedules = ("per_item_verification", "agglomerated_verification")
        with tempfile.TemporaryDirectory(
            prefix="anisguard-skill-evaluation-"
        ) as directory:
            for index, case in enumerate(_CASES):
                for schedule in schedules if index % 2 == 0 else reversed(schedules):
                    results.append(
                        _measure(
                            case, schedule, Path(directory) / f"{index}-{schedule}"
                        )
                    )
        same = all(
            rows[0]["candidate_sha256"] == rows[1]["candidate_sha256"]
            and rows[0]["final_gates"] == rows[1]["final_gates"]
            for rows in (results[i : i + 2] for i in range(0, len(results), 2))
        )
        return {
            "success": True,
            "repo_scope": str(root),
            "basis": "Identical scripted changes and four local verification gates. Log bytes are tool output size.",
            "same_final_files_and_gates": same,
            "all_final_gates_pass": all(
                row["final_gates"] == ["pass"] * 4 for row in results
            ),
            "provider_trials": 0,
            "results": results,
            "paper": _PAPER,
        }
    finally:
        _COMPARE.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("inventory", "compare"))
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    print(
        json.dumps(
            inventory(args.repo) if args.mode == "inventory" else compare(args.repo),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
