#!/usr/bin/env python3
"""Run a bounded AnisGuard verification level and record component evidence."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

ROOT = Path(__file__).resolve().parent.parent
REPORT_ROOT = ROOT / "test-results"


@dataclass(frozen=True)
class Component:
    name: str
    command: tuple[str, ...]
    required_tools: tuple[str, ...]
    evidence_boundary: str


FAST = Component(
    "fast",
    ("bash", "scripts/ci.sh", "fast"),
    ("bash", "git"),
    "source-configured and local static checks",
)
PYTHON = Component(
    "python",
    ("bash", "scripts/ci.sh", "python"),
    ("bash",),
    "source tests and dependency audit",
)
FRONTEND = Component(
    "frontend",
    ("bash", "scripts/ci.sh", "frontend"),
    ("bash", "node", "npm"),
    "frontend lint, formatting, and rendered tests",
)
NATIVE = Component(
    "native",
    ("bash", "scripts/ci.sh", "native"),
    ("bash", "g++"),
    "Linux native build and tests",
)
PORTABLE = Component(
    "portable",
    ("bash", "scripts/ci.sh", "portable"),
    ("bash", "find", "pwsh", "x86_64-w64-mingw32-g++"),
    "Linux-hosted Windows portability, not target-Windows acceptance",
)
ANALYSIS = Component(
    "analysis",
    ("bash", "scripts/ci.sh", "analysis"),
    ("bash", "find", "g++", "pwsh", "shellcheck"),
    "typed boundaries, coverage report, script analysis, and sanitizers",
)
RELEASE = Component(
    "release",
    ("bash", "scripts/ci.sh", "release"),
    ("bash", "sha256sum", "tar"),
    "local package candidates only; no install, signing, or publication",
)

GROUPS: Mapping[str, tuple[Component, ...]] = {
    "fast": (FAST,),
    "full": (PYTHON, FRONTEND, NATIVE, PORTABLE, ANALYSIS),
    "release": (FAST, RELEASE),
}


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _missing_tools(component: Component) -> list[str]:
    return [tool for tool in component.required_tools if shutil.which(tool) is None]


def _skipped_result(component: Component, missing: list[str]) -> dict[str, object]:
    return {
        "component": component.name,
        "status": "skipped_unavailable",
        "command": shlex.join(component.command),
        "missing_tools": missing,
        "evidence_boundary": component.evidence_boundary,
        "duration_seconds": 0.0,
    }


def _blocked_result(component: Component) -> dict[str, object]:
    return {
        "component": component.name,
        "status": "blocked_by_failed_preflight",
        "command": shlex.join(component.command),
        "missing_tools": [],
        "evidence_boundary": component.evidence_boundary,
        "duration_seconds": 0.0,
    }


def _run_component(component: Component) -> dict[str, object]:
    missing = _missing_tools(component)
    if missing:
        return _skipped_result(component, missing)
    started = time.monotonic()
    environment = os.environ.copy()
    environment["PYTHON"] = sys.executable
    completed = subprocess.run(
        component.command,
        cwd=ROOT,
        env=environment,
        check=False,
    )
    return {
        "component": component.name,
        "status": "passed" if completed.returncode == 0 else "failed",
        "command": shlex.join(component.command),
        "exit_code": completed.returncode,
        "missing_tools": [],
        "evidence_boundary": component.evidence_boundary,
        "duration_seconds": round(time.monotonic() - started, 3),
    }


def _atomic_report(path: Path, report: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def run_group(
    group: str, report_root: Path = REPORT_ROOT
) -> tuple[dict[str, object], int]:
    results: list[dict[str, object]] = []
    for index, component in enumerate(GROUPS[group]):
        if group == "release" and index > 0 and results[0]["status"] != "passed":
            results.append(_blocked_result(component))
            continue
        results.append(_run_component(component))

    statuses = {str(result["status"]) for result in results}
    if "failed" in statuses or "blocked_by_failed_preflight" in statuses:
        overall, exit_code = "failed", 1
    elif "skipped_unavailable" in statuses:
        overall, exit_code = "partial", 2
    else:
        overall, exit_code = "passed", 0
    report: dict[str, object] = {
        "schema_version": 1,
        "group": group,
        "status": overall,
        "generated_at": _timestamp(),
        "repository": str(ROOT),
        "publishes": False,
        "components": results,
        "acceptance_limits": [
            (
                "Package checks do not prove installation or package provenance "
                "unless exact artifact hashes are separately retained."
            ),
            "Portability checks do not prove target-Windows or fresh-client behavior.",
            "Skipped components are incomplete evidence and return exit status 2.",
        ],
    }
    report_path = report_root / f"verification-{group}-latest.json"
    _atomic_report(report_path, report)
    print(f"Verification {group}: {overall}; report={report_path}")
    for result in results:
        print(f"  {result['component']}: {result['status']}")
    return report, exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=sorted(GROUPS))
    args = parser.parse_args(argv)
    _, exit_code = run_group(args.group)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
