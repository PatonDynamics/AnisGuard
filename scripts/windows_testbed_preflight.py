#!/usr/bin/env python3
"""Read-only readiness and privacy preflight for Windows testbeds and private Git sync.

Inspects two distinct layers without mutating files, Git remotes, or system packages:
1. Host capability for a local Windows VM sandbox (VT-x/AMD-V, /dev/kvm, RAM, disk, tools).
2. Repository hygiene for two-machine sync (Linux + Windows) and methodical private Git
   upload (machine-local tracked configs, accidental private memory/secrets, large files,
   and .gitignore rules).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

DEFAULT_REPO = Path(__file__).resolve().parents[1]

# Paths that belong to one local machine and cause cross-OS merge conflicts or
# leak local filesystem layouts if tracked in a shared two-machine Git repo.
MACHINE_LOCAL_EXACT = {
    ".codex/config.toml",
    ".codex/hooks.json",
    ".agents/hooks.json",
    ".agents/mcp_config.json",
    ".agents/shield_config.json",
    ".vscode/mcp.json",
    ".vscode/settings.json",
}

MACHINE_LOCAL_PREFIXES = (
    ".codex/recovery/",
    ".codex/cache/",
    ".agents/memory/",
    ".agents/index/",
    ".agents/library/",
    ".agents/working/",
    "runtime/releases/",
    "release-bundle/",
)

SECRET_FILENAME_PATTERNS = (
    re.compile(r"(^|/)\.env(\..+)?$"),
    re.compile(r"(^|/).*\.(pem|key|p12|pfx)$", re.IGNORECASE),
    re.compile(
        r"(^|/)(id_rsa|id_ed25519|credentials\.json|secrets\.json)$", re.IGNORECASE
    ),
)

ABSOLUTE_HOME_PATTERN = re.compile(r"(/path/to/your/home/|[A-Za-z]:\\Users\\)")

REQUIRED_GITIGNORE_TOKENS = (
    ".agents/*",
    ".codex/recovery/",
    "release-bundle/",
    "/runtime/releases/",
)

HOST_TOOLS = (
    "qemu-system-x86_64",
    "virsh",
    "virt-manager",
    "quickemu",
    "swtpm",
    "docker",
    "podman",
    "remmina",
    "wine64",
    "pwsh",
    "gh",
    "git",
)

LARGE_TRACKED_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB


def _run_git(repo: Path, args: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def inspect_host_capabilities(target_path: Path) -> dict[str, Any]:
    cpu_cores = os.cpu_count() or 0
    is_linux = sys.platform.startswith("linux")
    has_hw_virt = False
    kvm_exists = False
    kvm_rw = False
    mem_total_mb = 0
    mem_avail_mb = 0
    ovmf_present = False

    if is_linux:
        cpuinfo_path = Path(os.sep, "proc", "cpuinfo")
        if cpuinfo_path.is_file():
            cpuinfo = cpuinfo_path.read_text(encoding="utf-8", errors="ignore")
            has_hw_virt = bool(re.search(r"\b(vmx|svm)\b", cpuinfo))

        kvm_path = Path(os.sep, "dev", "kvm")
        kvm_exists = kvm_path.exists()
        kvm_rw = os.access(str(kvm_path), os.R_OK | os.W_OK) if kvm_exists else False

        meminfo_path = Path(os.sep, "proc", "meminfo")
        if meminfo_path.is_file():
            for line in meminfo_path.read_text(
                encoding="utf-8", errors="ignore"
            ).splitlines():
                if line.startswith("MemTotal:"):
                    mem_total_mb = int(line.split()[1]) // 1024
                elif line.startswith("MemAvailable:"):
                    mem_avail_mb = int(line.split()[1]) // 1024

        ovmf_candidates = (
            Path(os.sep, "usr", "share", "OVMF", "OVMF_CODE.fd"),
            Path(os.sep, "usr", "share", "OVMF", "OVMF_CODE_4M.fd"),
            Path(os.sep, "usr", "share", "ovmf", "OVMF.fd"),
        )
        ovmf_present = any(p.exists() for p in ovmf_candidates)

    usage = shutil.disk_usage(str(target_path if target_path.exists() else Path.home()))
    disk_free_gb = round(usage.free / (1024**3), 1)
    disk_total_gb = round(usage.total / (1024**3), 1)

    tools = {name: bool(shutil.which(name)) for name in HOST_TOOLS}
    tools["ovmf_uefi"] = ovmf_present

    kvm_ready_hardware = (
        is_linux and has_hw_virt and kvm_exists and kvm_rw and disk_free_gb >= 55.0
    )
    kvm_ready_software = tools["qemu-system-x86_64"] and (
        tools["swtpm"] or tools["quickemu"]
    )
    if not is_linux:
        ram_profile = f"non_linux_host_{sys.platform}"
    elif mem_total_mb >= 30000:
        ram_profile = "comfortable_simultaneous_heavy_workloads"
    elif mem_total_mb >= 14000:
        ram_profile = "suitable_6gb_win11_vm_avoid_heavy_local_llm_simultaneously"
    else:
        ram_profile = "tight_for_win11_vm_prefer_ci_or_lan_box"

    return {
        "platform": sys.platform,
        "cpu_cores": cpu_cores,
        "hardware_virtualization": has_hw_virt,
        "kvm_device_present": kvm_exists,
        "kvm_device_rw": kvm_rw,
        "mem_total_mb": mem_total_mb,
        "mem_available_mb": mem_avail_mb,
        "ram_profile": ram_profile,
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "tools": tools,
        "kvm_hardware_ready": kvm_ready_hardware,
        "kvm_software_installed": kvm_ready_software,
    }


_HOME_SCAN_IGNORE_PREFIXES = ("docs/archive/", "docs/research/evidence/", "tests/")
_HOME_SCAN_IGNORE_EXACT = frozenset(
    {
        "scripts/check_public_artifacts.py",
        "scripts/export_public_source.py",
        "scripts/package_release.py",
        "scripts/windows_testbed_preflight.py",
        "capability_ledger.json",
        "docs/ANISGUARD_LIAISON_BROTHERHOOD_HANDOFF_2026-10-09.md",
        "docs/ANISGUARD_MASTER_TODO.md",
        "docs/REPO_CLEANUP_SECURITY_COMPLIANCE_AUDIT_2026-11-22.md",
        "docs/SHAME.md",
        "docs/SUPER_PLEB_BACKEND_PORT_CATALOGUE_2026-08-16.md",
        "docs/SUPER_PLEB_INTERNAL_MEMORY_NEXT_CHAT_PROMPT_2026-08-16.md",
        "docs/USB_VERSION_COMPARISON_2026-11-22.md",
        "docs/progress/evidence/controller-host-switch.json",
        "docs/research/ANISGUARD_CONTINUITY_RESEARCH_2026-10-10.md",
        "docs/research/ANISGUARD_RETRIEVAL_ARCHITECTURE_REVIEW_2026-10-18.md",
        "docs/research/BEHAVIOR_CONTEXT_AUDIT_2026-10-10.evidence.json",
        "docs/research/anisguard-module-research-2026-10-02.json",
        "evaluation/compaction_continuity_observation_2026-09-07.md",
    }
)
_HOME_SCAN_PLACEHOLDERS = (
    "/path/to/your/home",
    "/path/to/your/home",
    "/path/to/your/home",
    "/path/to/your/home",
    "/path/to/your/home",
    "/home/<",
    "/path/to/your/home",
    "/path/to/your/home",
    "/path/to/your/home",
    "/Users/<",
    "C:\\Users\\$env:USERNAME",
    "C:\\Users\\...",
    "C:\\Users\\<",
)


def _find_non_placeholder_home_paths(text: str) -> bool:
    for match in ABSOLUTE_HOME_PATTERN.finditer(text):
        snippet = text[match.start() : match.start() + 32]
        if not any(snippet.startswith(ph) for ph in _HOME_SCAN_PLACEHOLDERS):
            return True
    return False


def _inspect_tracked_files(
    repo: Path, tracked: list[str]
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]], list[str]]:
    machine_local_tracked: list[dict[str, Any]] = []
    secret_named_tracked: list[str] = []
    large_tracked: list[dict[str, Any]] = []
    home_path_leaks: list[str] = []
    for rel in tracked:
        full = repo / rel
        if rel in MACHINE_LOCAL_EXACT or rel.startswith(MACHINE_LOCAL_PREFIXES):
            has_abs_home = False
            if full.is_file() and full.stat().st_size <= 256 * 1024:
                text = full.read_text(encoding="utf-8", errors="ignore")
                has_abs_home = bool(ABSOLUTE_HOME_PATTERN.search(text))
            machine_local_tracked.append(
                {
                    "path": rel,
                    "contains_absolute_home_path": has_abs_home,
                    "remediation": (
                        f"git rm --cached {rel}  # keeps local file on disk, stops cross-OS conflicts"
                    ),
                }
            )
        elif (
            rel not in _HOME_SCAN_IGNORE_EXACT
            and not rel.startswith(_HOME_SCAN_IGNORE_PREFIXES)
            and full.is_file()
            and full.stat().st_size <= 1024 * 1024
            and full.suffix.lower()
            not in {".png", ".jpg", ".gif", ".ico", ".woff2", ".bin", ".zst", ".exe"}
        ):
            text = full.read_text(encoding="utf-8", errors="ignore")
            if _find_non_placeholder_home_paths(text):
                home_path_leaks.append(rel)
        if any(pat.search(rel) for pat in SECRET_FILENAME_PATTERNS):
            secret_named_tracked.append(rel)
        if full.is_file():
            size = full.stat().st_size
            if size >= LARGE_TRACKED_FILE_BYTES:
                large_tracked.append(
                    {"path": rel, "size_mb": round(size / (1024**2), 2)}
                )
    return machine_local_tracked, secret_named_tracked, large_tracked, home_path_leaks


def inspect_repo_sync_readiness(repo: Path) -> dict[str, Any]:
    repo = repo.resolve()
    code, remotes_out, _ = _run_git(repo, ["remote", "-v"])
    remotes = (
        [line.strip() for line in remotes_out.splitlines() if line.strip()]
        if code == 0
        else []
    )

    code, files_out, files_err = _run_git(repo, ["ls-files"])
    if code != 0:
        return {
            "git_repository": False,
            "error": files_err.strip() or "git ls-files failed",
        }
    tracked = [line for line in files_out.splitlines() if line]
    (
        machine_local_tracked,
        secret_named_tracked,
        large_tracked,
        home_path_leaks,
    ) = _inspect_tracked_files(repo, tracked)

    gitignore_path = repo / ".gitignore"
    gitignore_text = (
        gitignore_path.read_text(encoding="utf-8", errors="ignore")
        if gitignore_path.is_file()
        else ""
    )
    gitignore_lines = {
        line.strip()
        for line in gitignore_text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    missing_gitignore = [
        tok for tok in REQUIRED_GITIGNORE_TOKENS if tok not in gitignore_lines
    ]

    _, status_out, _ = _run_git(repo, ["status", "--short"])
    dirty_entries = [line for line in status_out.splitlines() if line.strip()]

    blockers: list[str] = []
    warnings: list[str] = []
    if secret_named_tracked:
        blockers.append(
            f"Potential secret/credential files tracked in Git: {', '.join(secret_named_tracked)}"
        )
    if machine_local_tracked:
        paths = ", ".join(item["path"] for item in machine_local_tracked)
        warnings.append(
            f"Machine-local config tracked in Git ({paths}); untrack with 'git rm --cached' "
            "before two-machine sync or private GitHub push so Linux/Windows paths never conflict."
        )
    if missing_gitignore:
        warnings.append(
            f".gitignore is missing recommended local-state rules: {', '.join(missing_gitignore)}"
        )
    if large_tracked:
        summary = ", ".join(
            f"{item['path']} ({item['size_mb']} MB)" for item in large_tracked
        )
        warnings.append(f"Large tracked files (>=10 MB): {summary}")

    if home_path_leaks:
        warnings.append(
            f"Tracked source/docs contain personal absolute home paths ({len(home_path_leaks)} files): "
            f"{', '.join(home_path_leaks[:10])}"
        )

    return {
        "git_repository": True,
        "repo_path": str(repo),
        "remotes_configured": remotes,
        "tracked_file_count": len(tracked),
        "working_tree_dirty_count": len(dirty_entries),
        "machine_local_tracked": machine_local_tracked,
        "tracked_home_path_leaks": home_path_leaks,
        "secret_named_tracked": secret_named_tracked,
        "large_tracked": large_tracked,
        "missing_gitignore_rules": missing_gitignore,
        "upload_blockers": blockers,
        "warnings": warnings,
        "ready_for_private_sync_without_blockers": len(blockers) == 0,
        "clean_for_two_machine_sync": len(blockers) == 0
        and len(machine_local_tracked) == 0,
    }


def build_report(repo: Path) -> dict[str, Any]:
    host = inspect_host_capabilities(repo)
    sync = inspect_repo_sync_readiness(repo)
    return {
        "schema_version": 1,
        "read_only": True,
        "host": host,
        "repository": sync,
    }


def render_human(report: dict[str, Any]) -> str:
    host = report["host"]
    repo = report["repository"]
    lines = [
        "=== Windows Testbed & Two-Machine Sync Preflight (Read-Only) ===",
        "",
        "[Host Virtualization & Sandbox Readiness]",
        f"  CPU cores / HW virt:  {host['cpu_cores']} cores | VT-x/AMD-V={host['hardware_virtualization']}",
        f"  /dev/kvm:             present={host['kvm_device_present']} | rw={host['kvm_device_rw']}",
        f"  RAM:                  {host['mem_total_mb']} MB total ({host['mem_available_mb']} MB available) [{host['ram_profile']}]",
        f"  Disk free:            {host['disk_free_gb']} GB / {host['disk_total_gb']} GB",
        f"  KVM hardware ready:   {host['kvm_hardware_ready']}",
        f"  KVM packages ready:   {host['kvm_software_installed']}",
        "  Installed tools:      "
        + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in host["tools"].items()),
        "",
        "[Repository Two-Machine & Pre-GitHub Privacy Audit]",
    ]
    if not repo.get("git_repository"):
        lines.append(f"  ERROR: {repo.get('error', 'not a git repository')}")
        return "\n".join(lines)

    lines.extend(
        [
            f"  Repository:           {repo['repo_path']}",
            f"  Git remotes:          {len(repo['remotes_configured'])} configured",
            f"  Tracked files:        {repo['tracked_file_count']} (dirty entries: {repo['working_tree_dirty_count']})",
            f"  Upload blockers:      {len(repo['upload_blockers'])}",
            f"  Sync warnings:        {len(repo['warnings'])}",
        ]
    )
    for item in repo["upload_blockers"]:
        lines.append(f"  [BLOCK] {item}")
    for item in repo["warnings"]:
        lines.append(f"  [WARN]  {item}")
    for item in repo["machine_local_tracked"]:
        lines.append(
            f"          -> {item['path']} (abs_home={item['contains_absolute_home_path']}): {item['remediation']}"
        )
    if not repo["upload_blockers"] and not repo["warnings"]:
        lines.append(
            "  [PASS]  No privacy blockers or cross-OS tracked-config conflicts found."
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", type=Path, default=DEFAULT_REPO, help="Repository path to inspect"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if upload blockers OR machine-local tracked configs exist",
    )
    args = parser.parse_args(argv)
    report = build_report(args.repo)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render_human(report))
    repo = report["repository"]
    if not repo.get("git_repository"):
        return 1
    if repo["upload_blockers"]:
        return 1
    if args.strict and not repo["clean_for_two_machine_sync"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
