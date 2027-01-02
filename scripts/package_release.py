#!/usr/bin/env python3
"""Build clean public AnisGuard archives from one explicit allowlist."""

from __future__ import annotations

import argparse
import ast
import gzip
import hashlib
import importlib
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE_ROOT = "AnisGuard-Release"
CURRENT_BUILD_PROVENANCE = json.loads(
    (ROOT / "capability_ledger.json").read_text(encoding="utf-8")
)["registry"]["build_provenance"]
NATIVE_STEP2_MARKERS = (
    b"get_workflow_profile",
    b"checkpoint_interval",
    b"outer_envelope_allowance_bytes",
    b"max_response_bytes",
    b"forensic",
)
NATIVE_CURRENT_MARKERS = NATIVE_STEP2_MARKERS + (
    b"agent_launch_manifest",
    b"working_set",
    b"global_context",
    b"get_global_context",
    b"memory_lifecycle",
    b"conversation_context",
    b"current_request",
    b"query_decomposition",
    b"structural-v1",
    b"evidence_gap_plan",
    b"explicit-gap-v1",
    b"evidence_selection",
    b"liaison_inspect",
    b"liaison_preview",
    b"liaison_apply",
    b"liaison_reverse",
    b"preliminary_query_id",
    b"real_task_replay",
    b"client_capability",
    b"memory-spatial-clusters",
    b"settings_inspect",
    b"settings_preview",
    b"settings_apply",
    b"live_settings_revision",
    b"session_overrides",
    b"repository_library_inspect",
    b"get_repository_dossier",
    b"query_repository_library",
    b"record_repository_library_usage",
    b"source_scope_filter_v1",
    CURRENT_BUILD_PROVENANCE.encode("ascii"),
)


def source_lens_files() -> tuple[str, ...]:
    """Use the reviewed portable closure, never discover installed tool trees."""
    relative = "tools/source-lens/DISTRIBUTION_FILES.json"
    manifest = ROOT / relative
    if manifest.is_symlink():
        raise SystemExit("Source Lens distribution manifest must not be a symlink.")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    paths = data.get("files")
    excluded = {"node_modules", ".runtime", "tests", ".codex", ".git"}
    if (
        data.get("schema_version") != 1
        or data.get("package_root") != "tools/source-lens"
        or not isinstance(paths, list)
        or not paths
        or len(paths) > 1000
        or any(
            not isinstance(path, str)
            or path.startswith("/")
            or "\\" in path
            or any(part in {"", ".", ".."} | excluded for part in path.split("/"))
            for path in paths
        )
        or len(set(paths)) != len(paths)
    ):
        raise SystemExit("Invalid Source Lens portable file allowlist.")
    return tuple(f"tools/source-lens/{path}" for path in paths)


COMMON_FILES = (
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "ABOUT.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "CONTRIBUTORS.md",
    "Makefile",
    "ARCHITECTURE.md",
    "scripts/README.md",
    "gem-core.cpp",
    "anisguard_contract.hpp",
    "src/core/dense_semantic_clustering.hpp",
    "src/core/experimental_controller_dynamics.hpp",
    "src/core/index_exclusions.hpp",
    "src/core/bitemporal.hpp",
    "src/core/hybrid_rrf.hpp",
    "src/core/query_focus.hpp",
    "src/core/fuzzy_fallback.hpp",
    "src/core/flyhash_experiment.hpp",
    "src/core/graph_pagerank.hpp",
    "src/core/continuous_ranker.hpp",
    "src/core/bundle_optimizer.hpp",
    "src/core/mmap_index.hpp",
    "src/core/static_embeddings.hpp",
    "src/core/compiled_tier_circuit.hpp",
    "src/core/mcp_tool_catalog.hpp",
    "anisguard/__init__.py",
    "anisguard/paths.py",
    "anisguard/core/__init__.py",
    "anisguard/controller/__init__.py",
    "anisguard/platform/__init__.py",
    "anisguard/liaison/__init__.py",
    "anisguard/sourcelens/__init__.py",
    "anisguard/work_tree.py",
    "anisguard/presence.py",
    ".agents/skills/clear-context/SKILL.md",
    ".agents/skills/clear-context/references/finite-context.md",
    ".agents/skills/clear-context/references/save-before-compaction.md",
    ".agents/skills/clear-context/references/UPSTREAM_LICENSE.txt",
    ".agents/skills/clear-context/agents/openai.yaml",
    "README.md",
    "docs/assets/anisguard-banner.jpg",
    "docs/assets/anisguard-icon.png",
    "docs/assets/paton-dynamics.jpg",
    "docs/REPO_LAYOUT.md",
    "docs/REPOSITORY_GUIDE.md",
    "docs/RELEASE_MODEL.md",
    "docs/ATTENTION_KIND_STYLE.md",
    "docs/LAN_TAILSCALE_GUIDE.md",
    "RELEASE_README.txt",
    "package.json",
    "pyproject.toml",
    "capability_ledger.json",
    "anisguard/core/adaptive_lod.py",
    "anisguard_contract.py",
    "anisguard/core/capability_backpack.py",
    "capability_backpack_contract.json",
    "capability_broker.py",
    "cold_archive.py",
    "anisguard/core/compaction_pipeline.py",
    "anisguard/core/dynamic_scope_gate.py",
    "anisguard/core/liaison_learning_bridge.py",
    "anisguard/core/elastic_budget.py",
    "anisguard/core/exploratory_diffusion.py",
    "anisguard/core/mcp_param_coercion.py",
    "anisguard/core/rank_fusion.py",
    "anisguard/core/secret_guard.py",
    "anisguard/core/static_embeddings_py.py",
    "anisguard/platform/hook_harnesses.py",
    "anisguard/controller/context_controller_circuit.py",
    "anisguard/core/nuance_harvest.py",
    "anisguard/core/skill_vault.py",
    "anisguard/core/model_context.py",
    "anisguard/core/token_budget.py",
    "anisguard/core/turn_router.py",
    "unified_learning.py",
    "anisguard/core/live_pulse.py",
    "scripts/anisguard_doctor.py",
    "scripts/fetch_static_embeddings.py",
    "scripts/hook_capture.py",
    "scripts/live_pulse.py",
    "scripts/prepare_context_runtime.py",
    "scripts/qualify_context_runtime.py",
    "scripts/audit_context_overhead.py",
    "scripts/spot_check_ritual.py",
    "scripts/verification_harness_kit.py",
    "docs/ANISGUARD_VERIFICATION_HARNESS.md",
    "docs/ANISGUARD_PLAIN_ENGLISH_GUIDE.md",
    "plugins/anisguard-antigravity/plugin.json",
    "plugins/anisguard-antigravity/mcp_config.json",
    "plugins/anisguard-antigravity/mcp_app_server.py",
    "plugins/anisguard-antigravity/ui_app.html",
    "plugins/anisguard-antigravity/install_plugin.py",
    "scripts/check_mcp_schema_safety.py",
    "workflow_contract.json",
    "anisguard/core/workflow_profiles.py",
    "anisguard/platform/client_context.py",
    "agent_launch_contract.json",
    "agent_launch.py",
    "working_set_contract.json",
    "working_set.py",
    "conversation_insights.py",
    "liaison.py",
    "anisguard/liaison/liaison_host.py",
    "anisguard/core/managed_change_validation.py",
    "scripts/shield_dependency_guard.py",
    "scripts/shield_migration_guard.py",
    "scripts/shield_negative_invariants.py",
    "scripts/shield_route_auth.py",
    "scripts/shield_shell_injection.py",
    "scripts/shield_socket_guard.py",
    "scripts/preflight_syntax_check.py",
    "scripts/check_call_invariants.py",
    "scripts/long_turn_orchestrator.py",
    "scripts/async_test_runner.py",
    "scripts/run_liaison_circuit_breaker.py",
    "anisguard/platform/antigravity_cli.py",
    "scripts/antigravity_cli.py",
    "docs/ANTIGRAVITY_CLI.md",
    "scripts/liaison_host.py",
    "anisguard/liaison/liaison_adapter.py",
    "scripts/liaison_adapter.py",
    "docs/ANISGUARD_LOCAL_LIAISON_HOST.md",
    "docs/ANISGUARD_LIVE_SETTINGS.md",
    "scripts/compaction_guard.py",
    "docs/ANISGUARD_COMPACTION_GUARD.md",
    "memory_lifecycle_contract.json",
    "memory_lifecycle.py",
    "anisguard/platform/relevance_gold.py",
    "anisguard/platform/groundedness_eval.py",
    "evaluation/relevance_gold_v1.json",
    "evaluation/real_task_replays_v1.json",
    "evaluation/real_task_replay_results_v1.json",
    "evaluation/conversation_continuity_gold_v1.json",
    "global_context_contract.json",
    "anisguard/core/global_context.py",
    "requirements.txt",
    "server.py",
    "anisguard/platform/launch_readiness.py",
    "anisguard/platform/client_binding.py",
    "anisguard/platform/client_capability.py",
    "client_capability_contract.json",
    "anisguard/platform/guided_journey.py",
    "anisguard/platform/programme_verification.py",
    "anisguard/core/hela_graph.py",
    "scripts/task_close_check.py",
    "anisguard/core/source_graph.py",
    "anisguard/core/repository_library.py",
    "anisguard/platform/repository_onboarding.py",
    "anisguard/platform/repository_records.py",
    "anisguard/core/repository_library_controls.py",
    "repository_library_mcp.py",
    "desktop_diagnostics.py",
    "docs/PROJECT_FLOW_GUIDE.md",
    "docs/research/PROJECT_FLOW_TOOLS_2026-10-18.md",
    "scripts/source-lens.sh",
    "scripts/source-lens-rea.sh",
    "anisguard/platform/antigravity_hooks.py",
    "anisguard/platform/plugin_context.py",
    "plugin_context_contract.json",
    "anisguard/core/backup_manager.py",
    "anisguard/platform/context_estimator.py",
    "anisguard/platform/settings_optimizer.py",
    "project_detector.py",
    "mcp_server.py",
    "anisguard/platform/runtime_resolver.py",
    "anisguard/platform/settings_state.py",
    "anisguard/core/live_settings.py",
    "anisguard/core/task_guidance.py",
    "anisguard/core/task_focus.py",
    "anisguard/core/developer_profile.py",
    "anisguard/controller/context_controller.py",
    "anisguard/controller/context_controller_config.py",
    "context_controller_contract.py",
    "anisguard/controller/context_controller_engine.py",
    "anisguard/controller/context_controller_graph.py",
    "context_controller_host.py",
    "context_controller_lab.py",
    "anisguard/controller/context_controller_learning.py",
    "anisguard/controller/context_controller_library.py",
    "anisguard/controller/context_controller_meaning.py",
    "anisguard/controller/context_controller_intent.py",
    "anisguard/controller/context_controller_native.py",
    "anisguard/controller/context_controller_policy.py",
    "anisguard/controller/context_controller_runtime.py",
    "context_controller_presets.json",
    "anisguard/core/storage_layout.py",
    "storage_layout_contract.json",
    "anisguard/platform/capability_activation.py",
    "capability_activation_contract.json",
    "anisguard/platform/behavior_pack.py",
    "behavior_pack_contract.json",
    "packs/clean-review-pack/behavior_pack.json",
    "scripts/live_settings.py",
    "anisguard/platform/preference_transaction.py",
    "anisguard/platform/deployment_transaction.py",
    "anisguard/platform/scheduler_transaction.py",
    "docs/RESEARCH_ATTRIBUTION.md",
    "docs/ANISGUARD_RELEVANCE_MODEL.md",
    "docs/ANISGUARD_CLIENT_HOST_BINDING.md",
    "docs/ANISGUARD_CAPABILITIES.md",
    "docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md",
    "docs/ANISGUARD_USER_PROCESSES.md",
    "docs/research/anisguard-hybrid-research-2026-10-06.json",
    "docs/ANISGUARD_DOCUMENT_REGISTER.md",
    "docs/SYSTEM_OVERVIEW.md",
    "scripts/compress_memory.py",
    "scripts/librarian.py",
    "docs/ANISGUARD_MEMORY_MAINTENANCE.md",
    "scripts/local_acceptance.py",
    "scripts/evaluate_anisguard.py",
    "scripts/evaluate_local_skills.py",
    "scripts/evaluate_groundedness.py",
    "docs/ANISGUARD_GROUNDEDNESS_EVAL.md",
    "scripts/evaluate_conversation_continuity.py",
    "scripts/audit_codex_session_context.py",
    "scripts/run_real_task_replays.py",
    "scripts/manage_client_binding.py",
    "scripts/probe_client_capabilities.py",
    "scripts/antigravity_hook_guard.py",
    "scripts/antigravity_workflow_guard_v2.py",
    "context_flow.py",
    "launcher.py",
    "anisguard/platform/runtime_registration.py",
    "scripts/manage_context_registration.py",
    "scripts/save_before_compaction.py",
) + source_lens_files()

PLATFORM_FILES = {
    "linux": (
        "Setup-AnisGuard.sh",
        "scripts/linux_install_transaction.py",
        "scripts/ordinary_chat_context.py",
        "scripts/connect_anisguard.py",
        "anisguard/liaison/liaison_antigravity.py",
        "anisguard/liaison/liaison_activity_launch.py",
        "anisguard/liaison/liaison_activity_viewer.py",
        "anisguard/liaison/liaison_peer_launch.py",
        "anisguard/liaison/liaison_peer_process.py",
        "anisguard/liaison/liaison_station.py",
        "anisguard/liaison/liaison_station_service.py",
        "anisguard/liaison/liaison_peerworkstation.py",
        "scripts/liaison_station.py",
        "docs/LIAISON_ACTIVITY_VIEWER.md",
        "anisguard/sourcelens/source_lens_elf.py",
        "anisguard/sourcelens/source_lens_http.py",
        "anisguard/sourcelens/source_lens_preflight.py",
        "anisguard/sourcelens/source_lens_providers.py",
        "anisguard/sourcelens/source_lens_workbench.py",
        "anisguard/sourcelens/source_lens_reuse.py",
        "tools/source-lens/scripts/AnisGuardSelectedElfFunction.java",
        "Workspace-Shield-Pro.sh",
        "Create-Desktop-Shortcuts.sh",
        "Deploy-Shield.sh",
        "Remove-Shield.sh",
        "Enable-AutoShield.sh",
        "gem-core",
        "docs/LINUX_INSTALL_GUIDE.md",
    ),
    "windows": (
        "Setup-AnisGuard.bat",
        "Setup-AnisGuard.ps1",
        "START_HERE_WINDOWS.bat",
        "Workspace-Shield-Pro.bat",
        "Create-Desktop-Shortcuts.ps1",
        "Repair-Shield.ps1",
        "server.ps1",
        "scripts/launch_readiness.ps1",
        "scripts/verify_windows_bundle_pwsh.ps1",
        "docs/WINDOWS_AI_UPGRADE_RUNBOOK.md",
        "scripts/antigravity_hook_guard.ps1",
        "scripts/antigravity_workflow_guard_v2.ps1",
        "scripts/antigravity_hook_manager.ps1",
        "Deploy-Shield.ps1",
        "scripts/deployment_transaction.ps1",
        "scripts/scheduler_transaction.ps1",
        "scripts/runtime_transaction.ps1",
        "scripts/settings_state.ps1",
        "Remove-Shield.ps1",
        "Enable-AutoShield.ps1",
        "gem-core.exe",
        "INSTALL_WINDOWS_QUICKSTART.md",
        "WINDOWS_AI_INVENTORY_PROMPT.txt",
        "WINDOWS_AI_INSTALL_PROMPT.txt",
        "WINDOWS_AI_PROJECT_BINDING_PROMPT.txt",
        "WINDOWS_POST_ACCEPTANCE_CLEANUP_PROMPT.txt",
        "WINDOWS_ACCEPTANCE_CHECKLIST.txt",
        "docs/WINDOWS_INSTALL_GUIDE.md",
    ),
}


SOURCE_REMAP: dict[str, str] = {
    "Setup-AnisGuard.sh": "scripts/linux/Setup-AnisGuard.sh",
    "Workspace-Shield-Pro.sh": "scripts/linux/Workspace-Shield-Pro.sh",
    "Create-Desktop-Shortcuts.sh": "scripts/linux/Create-Desktop-Shortcuts.sh",
    "Deploy-Shield.sh": "scripts/linux/Deploy-Shield.sh",
    "Remove-Shield.sh": "scripts/linux/Remove-Shield.sh",
    "Enable-AutoShield.sh": "scripts/linux/Enable-AutoShield.sh",
    "Setup-AnisGuard.bat": "scripts/windows/Setup-AnisGuard.bat",
    "Setup-AnisGuard.ps1": "scripts/windows/Setup-AnisGuard.ps1",
    "START_HERE_WINDOWS.bat": "scripts/windows/START_HERE_WINDOWS.bat",
    "Workspace-Shield-Pro.bat": "scripts/windows/Workspace-Shield-Pro.bat",
    "Create-Desktop-Shortcuts.ps1": "scripts/windows/Create-Desktop-Shortcuts.ps1",
    "Repair-Shield.ps1": "scripts/windows/Repair-Shield.ps1",
    "Deploy-Shield.ps1": "scripts/windows/Deploy-Shield.ps1",
    "Remove-Shield.ps1": "scripts/windows/Remove-Shield.ps1",
    "Enable-AutoShield.ps1": "scripts/windows/Enable-AutoShield.ps1",
    "INSTALL_WINDOWS_QUICKSTART.md": "docs/windows-prompts/INSTALL_WINDOWS_QUICKSTART.md",
    "WINDOWS_AI_INVENTORY_PROMPT.txt": "docs/windows-prompts/WINDOWS_AI_INVENTORY_PROMPT.txt",
    "WINDOWS_AI_INSTALL_PROMPT.txt": "docs/windows-prompts/WINDOWS_AI_INSTALL_PROMPT.txt",
    "WINDOWS_AI_PROJECT_BINDING_PROMPT.txt": "docs/windows-prompts/WINDOWS_AI_PROJECT_BINDING_PROMPT.txt",
    "WINDOWS_POST_ACCEPTANCE_CLEANUP_PROMPT.txt": "docs/windows-prompts/WINDOWS_POST_ACCEPTANCE_CLEANUP_PROMPT.txt",
    "WINDOWS_ACCEPTANCE_CHECKLIST.txt": "docs/windows-prompts/WINDOWS_ACCEPTANCE_CHECKLIST.txt",
}


def _source_path_for(relative: str) -> Path:
    return ROOT / SOURCE_REMAP.get(relative, relative)


def copy_file(relative: str, destination: Path) -> None:
    source = _source_path_for(relative)
    if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
        raise SystemExit(f"Release source symlink requires review: {relative}")
    if not source.is_file():
        raise SystemExit(f"Missing required release file: {relative}")
    target = destination / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def copy_ui(destination: Path) -> None:
    source = ROOT / "ui"
    if source.is_symlink() or not source.is_dir():
        raise SystemExit("Missing required release directory: ui")
    if any(path.is_symlink() for path in source.rglob("*")):
        raise SystemExit("Release UI symlinks require review before packaging.")
    shutil.copytree(
        source,
        destination / "ui",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "*.bak"),
    )


# These exact examples are public substitutions, never edits to canonical state.
# Any new private marker remains a build failure under the unchanged scanner.
PUBLIC_SUBSTITUTIONS = {
    "capability_ledger.json": (
        ("/home/developer/peer-workstation", "/exact/selected/integration-repository"),
        ("/home/developer/.codex/config.toml", "~/.codex/config.toml"),
        (
            "/home/developer/.gemini/config/mcp_config.json",
            "~/.gemini/config/mcp_config.json",
        ),
        (
            "/home/developer/Documents/ide-archive.tar.gz",
            "~/Documents/ide-archive.tar.gz",
        ),
    ),
    "docs/ANISGUARD_COMPACTION_GUARD.md": (
        ("/home/developer/workspace-shield", "/exact/repository"),
        ("/home/developer/.codex/config.toml", "~/.codex/config.toml"),
    ),
    "docs/research/anisguard-hybrid-research-2026-10-06.json": (
        ("/home/developer/workspace-shield", "/exact/repository"),
    ),
}
# Backtick code spans and fenced examples are documentation, not live links.
MARKDOWN_LINK = re.compile(
    r"(?P<code>(?<!`)(?P<ticks>`+)(?!`)[\s\S]*?(?<!`)(?P=ticks)(?!`))"
    r"|\[(?P<label>[^]\n]+)\]\((?P<link>[^)\n]+)\)"
)
# This notice was copied from the upstream repository root. Its relative links
# retain that origin when projected into a portable package, not this app root.
UPSTREAM_DOCUMENT_BASES = {
    "tools/source-lens/engines/rea/licenses/REA-THIRD-PARTY-NOTICES.md": (
        "https://github.com/morluto/rea/blob/3b79af28e80785afce9f5998d8f03289402a1847/"
    ),
}


def runtime_guide(platform: str) -> str:
    guide = (
        "LINUX_INSTALL_GUIDE.md" if platform == "linux" else "WINDOWS_INSTALL_GUIDE.md"
    )
    return (
        "# Finding your way around this AnisGuard package\n\n"
        "This is a runtime candidate derived from the canonical source checkout. "
        "It contains the application and reviewed instructions; repository memory, "
        "client bindings, private receipts and development tools stay outside it.\n\n"
        f"Start with [installation and upgrade]({guide}). "
        "Use [the capability view](ANISGUARD_CAPABILITIES.md) to distinguish "
        "implemented features from open platform and client acceptance gates. "
        "The [release model](RELEASE_MODEL.md) explains the distribution boundary.\n\n"
        "The [master source of truth](ANISGUARD_MASTER_SOURCE_OF_TRUTH.md) describes "
        "the architecture. A reference labelled `source-only` needs the maintained "
        "source checkout; a private evidence reference is deliberately absent. "
        "These references do not prove acceptance of this candidate.\n\n"
        "`RELEASE_MANIFEST.json` records the export profile, source and packaged "
        "file hashes, and every derived file. Public export substitutions affect "
        "copies only; canonical source and personal state remain intact. "
        "Keep the exact candidate checksum with its dated acceptance report.\n"
    )


def project_document_links(staging: Path, relative: str, text: str) -> str:
    """Retain source-only references as text instead of broken runtime links."""

    def replace(match: re.Match[str]) -> str:
        if match.group("code") is not None:
            return match.group(0)
        label, link = match.group("label", "link")
        target = link.split("#", 1)[0].strip("<>")
        if not target or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
            return match.group(0)
        if relative in UPSTREAM_DOCUMENT_BASES:
            return f"[{label}]({UPSTREAM_DOCUMENT_BASES[relative]}{link})"
        path = posixpath.normpath(posixpath.join(posixpath.dirname(relative), target))
        if (staging / path).is_file():
            return match.group(0)
        source = (ROOT / path).resolve()
        if not source.is_relative_to(ROOT) or not source.exists():
            raise SystemExit(f"Unresolved release document link: {relative}: {link}")
        kind = (
            "private evidence excluded"
            if path.startswith((".codex/", "drafts/"))
            else "source-only"
        )
        return f"{label} ({kind}: `{path}`)"

    return MARKDOWN_LINK.sub(replace, text)


def derive_public_files(staging: Path, platform: str) -> None:
    for relative, substitutions in PUBLIC_SUBSTITUTIONS.items():
        target = staging / relative
        if not target.is_file():
            continue
        text = target.read_text(encoding="utf-8")
        for original, portable in substitutions:
            text = text.replace(original, portable)
        target.write_text(text, encoding="utf-8")
    guide = staging / "docs/REPOSITORY_GUIDE.md"
    if guide.is_file():
        guide.write_text(runtime_guide(platform), encoding="utf-8")
    for path in sorted(staging.rglob("*.md")):
        relative = path.relative_to(staging).as_posix()
        text = path.read_text(encoding="utf-8")
        projected = project_document_links(staging, relative, text)
        if projected != text:
            path.write_text(projected, encoding="utf-8")


def write_release_manifest(
    staging: Path, platform: str, profile: str, native: Path
) -> None:
    entries = []
    for path in sorted(staging.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(staging).as_posix()
        source = (
            native
            if relative == ("gem-core.exe" if platform == "windows" else "gem-core")
            else _source_path_for(relative)
        )
        source_hash = (
            hashlib.sha256(source.read_bytes()).hexdigest()
            if source.is_file()
            else None
        )
        packaged_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append(
            {
                "path": relative,
                "source_sha256": source_hash,
                "packaged_sha256": packaged_hash,
                "derived": source_hash != packaged_hash,
            }
        )
    manifest = {
        "schema_version": 1,
        "platform": platform,
        "profile": profile,
        "build_provenance": CURRENT_BUILD_PROVENANCE,
        "scope": "runtime_allowlist_only",
        "files": entries,
    }
    (staging / "RELEASE_MANIFEST.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


def require_public_staging(staging: Path) -> None:
    # Both script execution and namespace imports use the maintained scanner.
    module_name = (
        f"{__package__}.check_public_artifacts"
        if __package__
        else "check_public_artifacts"
    )
    checker = importlib.import_module(module_name)
    try:
        extra_markers = checker.load_private_markers()
    except ValueError as exc:
        raise SystemExit(f"Public export refused: {exc}") from exc
    problems: list[str] = []
    for path in sorted(staging.rglob("*")):
        if path.is_file():
            member_name = f"{ARCHIVE_ROOT}/{path.relative_to(staging).as_posix()}"
            problems.extend(
                checker.check_member(
                    member_name, path.read_bytes(), extra_markers=extra_markers
                )
            )
    if problems:
        raise SystemExit("Public export refused:\n" + "\n".join(problems))


def prepare_staging(staging: Path, platform: str, native: Path, profile: str) -> None:
    copy_ui(staging)
    native_name = "gem-core.exe" if platform == "windows" else "gem-core"
    for relative in COMMON_FILES + PLATFORM_FILES[platform]:
        if relative != native_name:
            copy_file(relative, staging)
    shutil.copy2(native, staging / native_name)
    if profile == "public":
        derive_public_files(staging, platform)
    write_release_manifest(staging, platform, profile, native)
    if profile == "public":
        require_public_staging(staging)


def portable_tar_metadata(info: tarfile.TarInfo) -> tarfile.TarInfo:
    """Remove machine identity and transient times from distributable metadata."""
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mtime = 0
    info.pax_headers = {}
    return info


def write_archive(staging: Path, platform: str, output: Path) -> None:
    # Publish only the complete archive, with no replacement of an older artifact.
    with tempfile.TemporaryDirectory(
        prefix=".anisguard-archive-", dir=output.parent
    ) as temporary:
        candidate = Path(temporary) / output.name
        if platform == "windows":
            with zipfile.ZipFile(candidate, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in sorted(staging.rglob("*")):
                    if path.is_file():
                        name = (
                            Path(ARCHIVE_ROOT) / path.relative_to(staging)
                        ).as_posix()
                        info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                        info.create_system = 3
                        info.compress_type = zipfile.ZIP_DEFLATED
                        info.external_attr = (
                            stat.S_IFREG | stat.S_IMODE(path.stat().st_mode)
                        ) << 16
                        archive.writestr(info, path.read_bytes())
        else:
            with candidate.open("wb") as raw:
                with gzip.GzipFile(
                    filename="", mode="wb", fileobj=raw, mtime=0
                ) as compressed:
                    with tarfile.open(fileobj=compressed, mode="w") as archive:
                        archive.add(
                            staging, arcname=ARCHIVE_ROOT, filter=portable_tar_metadata
                        )
        try:
            os.link(candidate, output)
        except FileExistsError as exc:
            raise SystemExit(
                f"Refusing to overwrite existing release artifact: {output.name}"
            ) from exc


def require_current_native_capabilities(path: Path) -> None:
    """Refuse binaries that predate the current generated runtime contract."""
    content = path.read_bytes()
    missing = [
        marker.decode("ascii")
        for marker in NATIVE_CURRENT_MARKERS
        if marker not in content
    ]
    if missing:
        raise SystemExit(
            f"Native binary is stale ({path.name}); missing current capability "
            f"markers: {', '.join(missing)}. Compile gem-core.cpp from the "
            "current capability ledger before packaging."
        )


def release_output_path(platform: str, requested: str | None = None) -> Path:
    """Resolve a new release target without allowing an old archive to be lost."""
    default_names = {
        "windows": "AnisGuard-Windows.zip",
        "linux": "AnisGuard-Linux.tar.gz",
        "deb": "anisguard_3.5.0_amd64.deb",
    }
    default_name = default_names.get(platform, "AnisGuard-Linux.tar.gz")
    output = (ROOT / (requested or default_name)).resolve()
    try:
        output.relative_to(ROOT)
    except ValueError as exc:
        raise SystemExit("Release output must stay inside this repository.") from exc
    if output.exists():
        raise SystemExit(
            f"Refusing to overwrite existing release artifact: {output.name}. "
            "Choose a new --output path."
        )
    return output


def write_deb_package(staging: Path, output: Path) -> None:
    """Build a scrubbed Debian .deb from the verified public staging directory."""
    nfpm_bin = shutil.which("nfpm")
    if not nfpm_bin:
        raise SystemExit("nfpm executable not found on PATH; cannot build .deb.")
    pkg_dir = staging / "packaging"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    for rel in ("packaging/nfpm.yaml", "packaging/anisguard-doctor-wrapper.sh"):
        shutil.copy2(ROOT / rel, staging / rel)
    subprocess.run(
        [
            nfpm_bin,
            "package",
            "--config",
            "packaging/nfpm.yaml",
            "--packager",
            "deb",
            "--target",
            str(output),
        ],
        cwd=staging,
        check=True,
    )


def build(
    platform: str,
    output: Path,
    native_binary: Path | None = None,
    profile: str = "public",
) -> Path:
    if profile not in {"public", "personal"}:
        raise SystemExit(f"Unsupported release profile: {profile}")
    output = release_output_path(platform, str(output))
    stage_platform = "linux" if platform == "deb" else platform
    native_name = "gem-core.exe" if stage_platform == "windows" else "gem-core"
    native = native_binary.resolve() if native_binary else ROOT / native_name
    if not native.is_file():
        raise SystemExit(f"Missing required release native binary: {native}")
    require_current_native_capabilities(native)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="anisguard-release-") as temporary:
        staging = Path(temporary) / ARCHIVE_ROOT
        staging.mkdir()
        prepare_staging(staging, stage_platform, native, profile)
        if platform == "deb":
            write_deb_package(staging, output)
        else:
            write_archive(staging, stage_platform, output)
    print(f"Built {platform} {profile} release-candidate archive: {output.name}")
    return output


# Lazy Linux-only station / floating-viewer / ELF-workbench modules intentionally
# excluded from Windows portable bundles (verified by package_release tests).
WINDOWS_EXCLUDED_LINUX_IMPORTS = frozenset(
    {
        "anisguard/liaison/liaison_activity_launch.py",
        "anisguard/liaison/liaison_activity_viewer.py",
        "anisguard/liaison/liaison_peer_launch.py",
        "anisguard/liaison/liaison_peer_process.py",
        "anisguard/liaison/liaison_station.py",
        "anisguard/liaison/liaison_station_service.py",
        "anisguard/liaison/liaison_peerworkstation.py",
        "anisguard/sourcelens/source_lens_http.py",
        "scripts/ordinary_chat_context.py",
    }
)


def _load_prepare_runtime_module() -> ModuleType:
    module_name = (
        f"{__package__}.prepare_context_runtime"
        if __package__
        else "prepare_context_runtime"
    )
    return importlib.import_module(module_name)


def _missing_local_imports_for_file(
    root: Path,
    rel: str,
    packaged: set[str],
    allowed_missing: frozenset[str],
    extractor: Callable[[ast.AST], Iterable[str]],
) -> list[str]:
    source = root / SOURCE_REMAP.get(rel, rel)
    tree = ast.parse(source.read_bytes(), filename=rel)
    problems: list[str] = []
    seen: set[str] = set()
    for node in ast.walk(tree):
        for module in extractor(node):
            base = module.replace(".", "/")
            for candidate in (base + ".py", base + "/__init__.py"):
                if (
                    (root / candidate).is_file()
                    and candidate not in packaged
                    and candidate not in allowed_missing
                    and candidate not in seen
                ):
                    seen.add(candidate)
                    problems.append(f"{rel} imports unpackaged module: {candidate}")
    return problems


def verify_python_import_closure(
    platform: str,
    *,
    root: Path | None = None,
    files: Iterable[str] | None = None,
) -> list[str]:
    """Verify every sealed runtime dependency and local Python import is packaged."""
    base_root = (root or ROOT).resolve()
    packaged = set(
        files if files is not None else (COMMON_FILES + PLATFORM_FILES[platform])
    )
    allowed_missing = (
        WINDOWS_EXCLUDED_LINUX_IMPORTS if platform == "windows" else frozenset()
    )
    runtime_mod = _load_prepare_runtime_module()
    problems: list[str] = []
    for member in sorted(runtime_mod.code_closure(base_root)):
        if member not in packaged and member not in allowed_missing:
            problems.append(
                f"sealed runtime dependency missing from {platform}: {member}"
            )
    for rel in sorted(packaged):
        if not rel.endswith(".py"):
            continue
        problems.extend(
            _missing_local_imports_for_file(
                base_root,
                rel,
                packaged,
                allowed_missing,
                runtime_mod._runtime_import_names,
            )
        )
    return sorted(set(problems))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("platform", choices=sorted((*PLATFORM_FILES, "deb")))
    parser.add_argument(
        "--output",
        help=(
            "new repository-relative archive path; existing artifacts are never "
            "overwritten"
        ),
    )
    parser.add_argument(
        "--native-binary",
        type=Path,
        help=(
            "explicit current-source native binary to package as gem-core or "
            "gem-core.exe"
        ),
    )
    parser.add_argument(
        "--profile",
        choices=("public", "personal"),
        default="public",
        help=(
            "public derives portable copies; personal retains canonical "
            "allowlisted text"
        ),
    )
    args = parser.parse_args()
    closure_platform = "linux" if args.platform == "deb" else args.platform
    closure_problems = verify_python_import_closure(closure_platform)
    if closure_problems:
        raise SystemExit(
            "Release Python import closure incomplete:\n" + "\n".join(closure_problems)
        )
    build(
        args.platform,
        release_output_path(args.platform, args.output),
        args.native_binary,
        args.profile,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
