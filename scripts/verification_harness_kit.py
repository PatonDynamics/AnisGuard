#!/usr/bin/env python3
"""Opt-in AnisGuard Verification Harness Kit.

Scaffolds and runs a self-contained, SHA-256-locked external verification harness
(.anisguard-harness/) for any opted-in repository:
  1. Immutable SHA-256 lock manifest (JUDGE_MANIFEST.sha256)
  2. Zero-dependency Python AST anti-amputation & silent-fallback checker
  3. External black-box judge runner (run_judge.py)
  4. Append-only engineering flight log (flight-logs/FLIGHT_LOG.md)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HARNESS_DIRNAME = ".anisguard-harness"
LOCKED_RELATIVE_FILES = (
    "anti_amputation_check.py",
    "run_judge.py",
    "judge_config.json",
)

ANTI_AMPUTATION_SCRIPT = '''#!/usr/bin/env python3
"""Zero-dependency AST checker preventing silent fallbacks and unapproved test skips."""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

EXCLUDED_DIRS = {
    ".git",
    ".agents",
    ".anisguard-harness",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "runtime",
}


def _iter_python_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for dp, dns, fns in os.walk(root, followlinks=False):
        dns[:] = [d for d in dns if d not in EXCLUDED_DIRS]
        for fn in fns:
            if fn.endswith(".py"):
                p = Path(dp) / fn
                if not p.is_symlink():
                    out.append(p)
    return sorted(out)


def _is_silent_body(body: list[ast.stmt]) -> bool:
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
        return stmt.value.value is Ellipsis
    return False


def _line_has_allow_comment(lines: list[str], lineno: int) -> bool:
    start = max(0, lineno - 1)
    end = min(len(lines), lineno + 2)
    window = "\\n".join(lines[start:end])
    return "silent-fallback-allow:" in window or "skip-allow:" in window


def _is_broad_handler(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    return isinstance(handler.type, ast.Name) and handler.type.id in {
        "Exception",
        "BaseException",
    }


def _is_skip_decorator(dec: ast.expr) -> bool:
    text = ast.unparse(dec) if hasattr(ast, "unparse") else ""
    return any(
        marker in text
        for marker in ("pytest.mark.skip", "unittest.skip", "mark.skip(")
    )


def scan_file(path: Path, root: Path) -> list[str]:
    findings: list[str] = []
    rel = path.relative_to(root).as_posix()
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        return [f"{rel}:{exc.lineno or 1}: syntax error prevents audit ({exc.msg})"]
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if (
                _is_broad_handler(node)
                and _is_silent_body(node.body)
                and not _line_has_allow_comment(lines, node.lineno)
            ):
                findings.append(
                    f"{rel}:{node.lineno}: unannotated silent broad except"
                )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if _is_skip_decorator(dec) and not _line_has_allow_comment(
                    lines, getattr(dec, "lineno", node.lineno)
                ):
                    findings.append(
                        f"{rel}:{node.lineno}: unapproved test skip decorator on {node.name}"
                    )
    return findings


def main(argv: list[str] | None = None) -> int:
    target = Path(argv[1] if argv and len(argv) > 1 else ".").resolve()
    all_findings: list[str] = []
    for py_file in _iter_python_files(target):
        all_findings.extend(scan_file(py_file, target))
    if all_findings:
        print(f"[ANTI-AMPUTATION] FAIL ({len(all_findings)} findings):")
        for item in all_findings[:50]:
            print(f"  - {item}")
        return 1
    print("[ANTI-AMPUTATION] PASS (0 unannotated silent fallbacks, 0 unapproved skips)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
'''

RUN_JUDGE_SCRIPT = '''#!/usr/bin/env python3
"""SHA-256-locked external black-box verification judge."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

JUDGE_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = JUDGE_DIR / "JUDGE_MANIFEST.sha256"
CONFIG_PATH = JUDGE_DIR / "judge_config.json"


def verify_lock() -> tuple[bool, list[str]]:
    if not MANIFEST_PATH.is_file():
        return False, ["missing JUDGE_MANIFEST.sha256"]
    errors: list[str] = []
    checked = 0
    for raw in MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            errors.append(f"malformed manifest line: {line}")
            continue
        expected_sha, rel = parts[0].strip(), parts[1].strip()
        target = JUDGE_DIR / rel
        if not target.is_file() or target.is_symlink():
            errors.append(f"missing locked file: {rel}")
            continue
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != expected_sha:
            errors.append(f"SHA-256 mismatch for {rel}")
        checked += 1
    if checked == 0:
        errors.append("empty JUDGE_MANIFEST.sha256")
    return len(errors) == 0, errors


def run_judge(repo_root: Path) -> int:
    ok, lock_errors = verify_lock()
    if not ok:
        print("[LOCK CHECK] FAIL:")
        for err in lock_errors:
            print(f"  - {err}")
        return 2
    print("[LOCK CHECK] PASS: immutable judge files verified")

    anti = subprocess.run(
        [sys.executable, str(JUDGE_DIR / "anti_amputation_check.py"), str(repo_root)],
        check=False,
    )
    if anti.returncode != 0:
        return anti.returncode

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    for cmd in cfg.get("commands") or []:
        if not isinstance(cmd, list) or not all(isinstance(x, str) for x in cmd):
            continue
        proc = subprocess.run(cmd, cwd=repo_root, check=False)
        if proc.returncode != 0:
            print(f"[JUDGE COMMAND] FAIL ({proc.returncode}): {' '.join(cmd)}")
            return proc.returncode
    print("[EXTERNAL JUDGE] PASS: all locked gates satisfied")
    return 0


def main() -> int:
    repo = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else JUDGE_DIR.parent.parent
    return run_judge(repo)


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_manifest(judge_dir: Path) -> Path:
    lines: list[str] = []
    for rel in LOCKED_RELATIVE_FILES:
        target = judge_dir / rel
        digest = _sha256_bytes(target.read_bytes())
        lines.append(f"{digest}  {rel}")
    manifest = judge_dir / "JUDGE_MANIFEST.sha256"
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest


def init_harness(
    repo_root: str | Path, *, project_name: str | None = None, force: bool = False
) -> dict[str, Any]:
    """Scaffold an opt-in .anisguard-harness/ verification kit inside repo_root."""
    repo = Path(repo_root).resolve()
    if not repo.is_dir():
        raise ValueError(f"Repository directory does not exist: {repo}")
    harness_root = repo / HARNESS_DIRNAME
    judge_dir = harness_root / "eval-judge"
    logs_dir = harness_root / "flight-logs"
    if harness_root.exists() and not force:
        return {
            "status": "already_exists",
            "harness_root": str(harness_root),
            "hint": "Pass --force to re-scaffold.",
        }
    judge_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    name = (project_name or repo.name).strip() or "project"
    config_obj = {
        "schema_version": 1,
        "project": name,
        "created_at": _utc_now(),
        "commands": [],
    }
    (judge_dir / "anti_amputation_check.py").write_text(
        ANTI_AMPUTATION_SCRIPT, encoding="utf-8"
    )
    (judge_dir / "run_judge.py").write_text(RUN_JUDGE_SCRIPT, encoding="utf-8")
    (judge_dir / "judge_config.json").write_text(
        json.dumps(config_obj, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    manifest = _write_manifest(judge_dir)
    flight_log = logs_dir / "FLIGHT_LOG.md"
    if not flight_log.exists() or force:
        flight_log.write_text(
            f"# {name} — Verification Flight Log\n\n"
            f"Append-only engineering evidence log initialized at `{_utc_now()}`.\n",
            encoding="utf-8",
        )
    return {
        "status": "initialized",
        "harness_root": str(harness_root),
        "manifest": str(manifest),
        "flight_log": str(flight_log),
        "locked_files": list(LOCKED_RELATIVE_FILES),
    }


def lock_harness(repo_root: str | Path) -> dict[str, Any]:
    """Recompute JUDGE_MANIFEST.sha256 after an owner-approved judge/config update."""
    repo = Path(repo_root).resolve()
    judge_dir = repo / HARNESS_DIRNAME / "eval-judge"
    if not judge_dir.is_dir():
        raise ValueError(f"Harness not initialized in {repo}")
    manifest = _write_manifest(judge_dir)
    return {"status": "locked", "manifest": str(manifest)}


def verify_harness(repo_root: str | Path) -> dict[str, Any]:
    """Run the SHA-256-locked external judge against repo_root."""
    repo = Path(repo_root).resolve()
    runner = repo / HARNESS_DIRNAME / "eval-judge" / "run_judge.py"
    if not runner.is_file():
        return {
            "status": "missing",
            "returncode": 2,
            "stdout": "",
            "stderr": f"Harness not initialized at {runner}",
        }
    proc = subprocess.run(
        [sys.executable, str(runner), str(repo)],
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "status": "pass" if proc.returncode == 0 else "fail",
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def append_flight_log(
    repo_root: str | Path,
    *,
    title: str,
    summary: str,
    commit_sha: str = "",
) -> dict[str, Any]:
    """Append an immutable UTC-stamped verification entry to FLIGHT_LOG.md."""
    repo = Path(repo_root).resolve()
    flight_log = repo / HARNESS_DIRNAME / "flight-logs" / "FLIGHT_LOG.md"
    if not flight_log.is_file():
        raise ValueError(f"Flight log not initialized at {flight_log}")
    clean_title = (title or "").strip()[:160]
    clean_summary = (summary or "").strip()[:1200]
    if not clean_title or not clean_summary:
        raise ValueError("title and summary are required")
    sha_bit = f" (`{commit_sha.strip()[:12]}`)" if commit_sha.strip() else ""
    entry = f"\n## {_utc_now()} — {clean_title}{sha_bit}\n- {clean_summary}\n"
    with flight_log.open("a", encoding="utf-8") as handle:
        handle.write(entry)
    return {"status": "appended", "flight_log": str(flight_log)}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Opt-in AnisGuard Verification Harness Kit"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_init = sub.add_parser("init", help="Scaffold .anisguard-harness/ in a repository")
    p_init.add_argument("--repo", required=True)
    p_init.add_argument("--name", default=None)
    p_init.add_argument("--force", action="store_true")

    p_lock = sub.add_parser("lock", help="Re-lock JUDGE_MANIFEST.sha256")
    p_lock.add_argument("--repo", required=True)

    p_verify = sub.add_parser("verify", help="Verify lock and run external judge")
    p_verify.add_argument("--repo", required=True)

    p_log = sub.add_parser("log", help="Append entry to FLIGHT_LOG.md")
    p_log.add_argument("--repo", required=True)
    p_log.add_argument("--title", required=True)
    p_log.add_argument("--summary", required=True)
    p_log.add_argument("--commit", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "init":
        res = init_harness(args.repo, project_name=args.name, force=args.force)
        print(json.dumps(res, indent=2))
        return 0
    if args.command == "lock":
        print(json.dumps(lock_harness(args.repo), indent=2))
        return 0
    if args.command == "verify":
        res = verify_harness(args.repo)
        print(json.dumps(res, indent=2))
        return int(res["returncode"])
    res = append_flight_log(
        args.repo, title=args.title, summary=args.summary, commit_sha=args.commit
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
