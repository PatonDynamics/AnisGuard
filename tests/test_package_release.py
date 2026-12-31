"""Focused checks for preservation-first release artifact paths."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from scripts import check_public_artifacts, package_release


@pytest.mark.parametrize("platform", ["linux", "windows"])
@pytest.mark.parametrize("profile", ["public", "personal"])
def test_clear_context_guide_links_and_upstream_notices_survive_packaging(
    platform, profile, tmp_path, monkeypatch
):
    required = {
        ".agents/skills/clear-context/SKILL.md",
        ".agents/skills/clear-context/references/finite-context.md",
        ".agents/skills/clear-context/references/save-before-compaction.md",
        ".agents/skills/clear-context/references/UPSTREAM_LICENSE.txt",
        "docs/ATTENTION_KIND_STYLE.md",
    }
    assert required <= set(package_release.COMMON_FILES)
    canonical_root = package_release.ROOT
    source = tmp_path / "source"
    source.mkdir()
    for relative in required | {"docs/ANISGUARD_COMMUNICATION_GUIDE.md"}:
        target = source / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((canonical_root / relative).read_bytes())
    monkeypatch.setattr(package_release, "ROOT", source)
    monkeypatch.setattr(package_release, "COMMON_FILES", tuple(sorted(required)))
    native_name = "gem-core.exe" if platform == "windows" else "gem-core"
    monkeypatch.setattr(package_release, "PLATFORM_FILES", {platform: (native_name,)})
    monkeypatch.setattr(
        package_release, "copy_ui", lambda destination: (destination / "ui").mkdir()
    )
    (source / native_name).write_bytes(
        b"\0".join(package_release.NATIVE_CURRENT_MARKERS)
    )
    archive_name = "candidate.zip" if platform == "windows" else "candidate.tar.gz"
    output = source / archive_name

    package_release.build(platform, output, profile=profile)

    if platform == "windows":
        with zipfile.ZipFile(output) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}
    else:
        with tarfile.open(output) as archive:
            members = {
                member.name: archive.extractfile(member).read()
                for member in archive.getmembers()
                if member.isfile()
            }
    prefix = package_release.ARCHIVE_ROOT + "/"
    skill = members[prefix + ".agents/skills/clear-context/SKILL.md"]
    assert b"](../../../docs/ATTENTION_KIND_STYLE.md)" in skill
    for relative in required - {".agents/skills/clear-context/SKILL.md"}:
        assert members[prefix + relative] == (canonical_root / relative).read_bytes()
    guide = members[prefix + "docs/ATTENTION_KIND_STYLE.md"]
    notices = members[
        prefix + ".agents/skills/clear-context/references/UPSTREAM_LICENSE.txt"
    ]
    assert b"file://" not in skill + guide
    assert b"MIT License" in notices
    assert b"GNU AFFERO GENERAL PUBLIC LICENSE" in notices
    assert b"Version 3, 19 November 2007" in notices
    manifest = json.loads(members[prefix + "RELEASE_MANIFEST.json"])
    entry = next(
        item
        for item in manifest["files"]
        if item["path"] == "docs/ATTENTION_KIND_STYLE.md"
    )
    assert entry["source_sha256"] == hashlib.sha256(guide).hexdigest()
    assert entry["packaged_sha256"] == entry["source_sha256"]
    assert not entry["derived"]
    if profile == "public":
        assert check_public_artifacts.inspect_archives((output,)) == []


def test_plugin_context_module_is_in_the_common_release_allowlist():
    assert "anisguard/platform/plugin_context.py" in package_release.COMMON_FILES
    assert "plugin_context_contract.json" in package_release.COMMON_FILES


def test_user_host_client_binding_is_in_the_common_release_allowlist():
    assert "anisguard/platform/client_binding.py" in package_release.COMMON_FILES
    assert "scripts/manage_client_binding.py" in package_release.COMMON_FILES


def test_client_capability_probe_is_in_the_common_release_allowlist():
    assert "anisguard/platform/client_capability.py" in package_release.COMMON_FILES
    assert "client_capability_contract.json" in package_release.COMMON_FILES
    assert "docs/ANISGUARD_CLIENT_HOST_BINDING.md" in package_release.COMMON_FILES
    assert "scripts/probe_client_capabilities.py" in package_release.COMMON_FILES
    assert b"client_capability" in package_release.NATIVE_CURRENT_MARKERS


def test_live_settings_sources_and_native_contract_are_required_in_packages():
    assert {
        "anisguard/core/live_settings.py",
        "scripts/live_settings.py",
        "docs/ANISGUARD_LIVE_SETTINGS.md",
    } <= set(package_release.COMMON_FILES)
    assert {b"settings_inspect", b"settings_preview", b"settings_apply"} <= set(
        package_release.NATIVE_CURRENT_MARKERS
    )


def test_guided_journey_backend_is_in_the_common_release_allowlist():
    assert "anisguard/platform/guided_journey.py" in package_release.COMMON_FILES


def test_storage_layout_and_contracts_are_in_the_common_release_allowlist():
    assert "anisguard/core/storage_layout.py" in package_release.COMMON_FILES
    assert "storage_layout_contract.json" in package_release.COMMON_FILES


def test_capability_activation_and_behavior_pack_are_in_the_common_release_allowlist():
    assert "anisguard/platform/capability_activation.py" in package_release.COMMON_FILES
    assert "capability_activation_contract.json" in package_release.COMMON_FILES
    assert "anisguard/platform/behavior_pack.py" in package_release.COMMON_FILES
    assert "behavior_pack_contract.json" in package_release.COMMON_FILES
    assert "packs/clean-review-pack/behavior_pack.json" in package_release.COMMON_FILES


def test_source_flow_portable_closure_excludes_installed_and_private_state(tmp_path):
    required = {
        "anisguard/core/source_graph.py",
        "docs/PROJECT_FLOW_GUIDE.md",
        "scripts/source-lens.sh",
        "tools/source-lens/dist/graph-cli.js",
        "tools/source-lens/package-lock.json",
        "tools/source-lens/licenses/REA-MIT.txt",
    }
    assert required <= set(package_release.COMMON_FILES)
    portable = package_release.source_lens_files()
    assert not any(
        part in {"node_modules", ".runtime", "tests", ".codex"}
        for path in portable
        for part in path.split("/")
    )
    assert "tools/source-lens/LOCAL_PORT_PROVENANCE.json" not in portable
    for relative in portable:
        package_release.copy_file(relative, tmp_path)
        assert (
            check_public_artifacts.check_member(
                f"AnisGuard-Release/{relative}", (tmp_path / relative).read_bytes()
            )
            == []
        )
    package_release.copy_ui(tmp_path)
    for relative in (
        "ui/project-flow.js",
        "ui/project-flow.css",
        "ui/vendor/cytoscape/cytoscape.min.js",
        "ui/vendor/cytoscape/LICENSE",
        "ui/vendor/cytoscape/PROVENANCE.json",
        "ui/source-map-viewer.css",
        "ui/source-map-tool.css",
        "ui/source-map-tool.js",
        "ui/vendor/gitdiagram/LICENSE",
        "ui/vendor/gitdiagram/PROVENANCE.json",
        "ui/vendor/gitdiagram/source-map-viewer.js",
        "ui/vendor/gitdiagram/source-map-viewer.js.LEGAL.txt",
    ):
        assert (tmp_path / relative).read_bytes() == (
            package_release.ROOT / relative
        ).read_bytes()


def test_source_flow_distribution_refuses_unreviewed_installed_paths(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    folder = tmp_path / "tools/source-lens"
    folder.mkdir(parents=True)
    manifest = folder / "DISTRIBUTION_FILES.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "package_root": "tools/source-lens",
                "files": ["node_modules/private.js"],
            }
        )
    )
    with pytest.raises(SystemExit, match="Invalid Source Lens"):
        package_release.source_lens_files()


def test_copied_upstream_notice_links_retain_the_original_pinned_origin(tmp_path):
    relative = "tools/source-lens/engines/rea/licenses/REA-THIRD-PARTY-NOTICES.md"
    text = "REA-authored code is licensed under [MIT](LICENSE)."
    projected = package_release.project_document_links(tmp_path, relative, text)
    assert projected == (
        "REA-authored code is licensed under [MIT](https://github.com/morluto/rea/"
        "blob/3b79af28e80785afce9f5998d8f03289402a1847/LICENSE)."
    )


def test_local_acceptance_reporter_is_in_the_common_release_allowlist():
    assert "scripts/local_acceptance.py" in package_release.COMMON_FILES


def test_windows_family_handoff_files_are_packaged():
    required = {
        "WINDOWS_AI_INVENTORY_PROMPT.txt",
        "WINDOWS_AI_INSTALL_PROMPT.txt",
        "WINDOWS_AI_PROJECT_BINDING_PROMPT.txt",
        "WINDOWS_POST_ACCEPTANCE_CLEANUP_PROMPT.txt",
        "WINDOWS_ACCEPTANCE_CHECKLIST.txt",
    }
    assert required <= set(package_release.PLATFORM_FILES["windows"])


def test_linux_package_includes_floating_viewer_and_station_dependencies():
    required = {
        "anisguard/liaison/liaison_activity_launch.py",
        "anisguard/liaison/liaison_activity_viewer.py",
        "anisguard/liaison/liaison_peerworkstation.py",
        "anisguard/liaison/liaison_peer_launch.py",
        "anisguard/liaison/liaison_peer_process.py",
        "docs/LIAISON_ACTIVITY_VIEWER.md",
    }
    assert required <= set(package_release.PLATFORM_FILES["linux"])
    assert required.isdisjoint(package_release.COMMON_FILES)
    assert required.isdisjoint(package_release.PLATFORM_FILES["windows"])


def test_canonical_registry_and_python_runtime_contract_are_packaged():
    assert "pyproject.toml" in package_release.COMMON_FILES
    assert "capability_ledger.json" in package_release.COMMON_FILES
    assert "anisguard_contract.py" in package_release.COMMON_FILES
    assert "workflow_contract.json" in package_release.COMMON_FILES
    assert "anisguard/core/workflow_profiles.py" in package_release.COMMON_FILES
    assert "anisguard/platform/client_context.py" in package_release.COMMON_FILES
    assert "agent_launch_contract.json" in package_release.COMMON_FILES
    assert "agent_launch.py" in package_release.COMMON_FILES
    assert "working_set_contract.json" in package_release.COMMON_FILES
    assert "working_set.py" in package_release.COMMON_FILES
    assert "conversation_insights.py" in package_release.COMMON_FILES
    assert "liaison.py" in package_release.COMMON_FILES
    assert "anisguard/liaison/liaison_adapter.py" in package_release.COMMON_FILES
    assert "scripts/liaison_adapter.py" in package_release.COMMON_FILES
    assert "anisguard/platform/scheduler_transaction.py" in package_release.COMMON_FILES
    assert (
        "scripts/scheduler_transaction.ps1" in package_release.PLATFORM_FILES["windows"]
    )
    assert "memory_lifecycle_contract.json" in package_release.COMMON_FILES
    assert "memory_lifecycle.py" in package_release.COMMON_FILES
    assert "anisguard/platform/relevance_gold.py" in package_release.COMMON_FILES
    assert "evaluation/relevance_gold_v1.json" in package_release.COMMON_FILES
    assert "evaluation/real_task_replays_v1.json" in package_release.COMMON_FILES
    assert "evaluation/real_task_replay_results_v1.json" in package_release.COMMON_FILES
    assert (
        "evaluation/conversation_continuity_gold_v1.json"
        in package_release.COMMON_FILES
    )
    assert "global_context_contract.json" in package_release.COMMON_FILES
    assert "anisguard/core/global_context.py" in package_release.COMMON_FILES
    assert "scripts/task_close_check.py" in package_release.COMMON_FILES
    assert "docs/ANISGUARD_CAPABILITIES.md" in package_release.COMMON_FILES
    assert "docs/ANISGUARD_DOCUMENT_REGISTER.md" in package_release.COMMON_FILES
    assert "docs/ANISGUARD_RELEVANCE_MODEL.md" in package_release.COMMON_FILES
    assert "scripts/evaluate_anisguard.py" in package_release.COMMON_FILES
    assert "scripts/evaluate_conversation_continuity.py" in package_release.COMMON_FILES
    assert "scripts/audit_codex_session_context.py" in package_release.COMMON_FILES
    assert "scripts/run_real_task_replays.py" in package_release.COMMON_FILES
    assert b"memory_lifecycle" in package_release.NATIVE_CURRENT_MARKERS
    assert b"conversation_context" in package_release.NATIVE_CURRENT_MARKERS
    assert b"current_request" in package_release.NATIVE_CURRENT_MARKERS
    assert b"query_decomposition" in package_release.NATIVE_CURRENT_MARKERS
    assert b"structural-v1" in package_release.NATIVE_CURRENT_MARKERS
    assert b"evidence_gap_plan" in package_release.NATIVE_CURRENT_MARKERS
    assert b"explicit-gap-v1" in package_release.NATIVE_CURRENT_MARKERS
    assert b"preliminary_query_id" in package_release.NATIVE_CURRENT_MARKERS
    assert b"real_task_replay" in package_release.NATIVE_CURRENT_MARKERS
    assert b"client_capability" in package_release.NATIVE_CURRENT_MARKERS
    assert (
        package_release.CURRENT_BUILD_PROVENANCE.encode("ascii")
        in package_release.NATIVE_CURRENT_MARKERS
    )


def test_antigravity_hook_manager_and_handlers_are_packaged_per_platform():
    assert "anisguard/platform/antigravity_hooks.py" in package_release.COMMON_FILES
    assert "scripts/antigravity_hook_guard.py" in package_release.COMMON_FILES
    assert "scripts/antigravity_workflow_guard_v2.py" in package_release.COMMON_FILES
    assert (
        "scripts/antigravity_hook_guard.ps1"
        in package_release.PLATFORM_FILES["windows"]
    )
    assert (
        "scripts/antigravity_workflow_guard_v2.ps1"
        in package_release.PLATFORM_FILES["windows"]
    )
    assert (
        "scripts/antigravity_hook_manager.ps1"
        in package_release.PLATFORM_FILES["windows"]
    )


def test_release_output_refuses_to_overwrite_existing_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    existing = tmp_path / "AnisGuard-Windows.zip"
    existing.write_bytes(b"prior release")

    with pytest.raises(SystemExit, match="Refusing to overwrite"):
        package_release.release_output_path("windows")


def test_release_output_accepts_a_new_repository_relative_path(tmp_path, monkeypatch):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)

    output = package_release.release_output_path(
        "linux", "release-bundle/AnisGuard-Linux-candidate.tar.gz"
    )

    assert output == tmp_path / "release-bundle" / "AnisGuard-Linux-candidate.tar.gz"


def test_public_artifact_check_accepts_exact_candidate_paths(tmp_path):
    zip_path = tmp_path / "candidate.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("AnisGuard-Release/server.py", "print('portable')\n")
    tar_source = tmp_path / "server.py"
    tar_source.write_text("print('portable')\n", encoding="utf-8")
    tar_path = tmp_path / "candidate.tar.gz"
    with tarfile.open(tar_path, "w:gz") as archive:
        archive.add(tar_source, arcname="AnisGuard-Release/server.py")

    assert check_public_artifacts.inspect_archives((zip_path, tar_path)) == []


def test_public_artifact_check_rejects_private_marker(tmp_path, monkeypatch):
    # Exercise overlapping policy markers with synthetic data, independent of
    # the source checkout's owner identity or export redactions.
    monkeypatch.setattr(
        check_public_artifacts,
        "FORBIDDEN_TEXT",
        ("example-private-user", "/home/example-private-user"),
    )
    zip_path = tmp_path / "candidate.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(
            "AnisGuard-Release/config.json",
            '{"repo": "/home/example-private-user/private"}',
        )

    problems = check_public_artifacts.inspect_archives((zip_path,))

    assert problems == [
        "AnisGuard-Release/config.json: contains private marker 'example-private-user'",
        "AnisGuard-Release/config.json: contains private marker "
        "'/home/example-private-user'",
    ]


def test_windows_build_packages_explicit_native_without_overwriting_legacy(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    monkeypatch.setattr(package_release, "COMMON_FILES", ())
    monkeypatch.setattr(
        package_release, "PLATFORM_FILES", {"windows": ("gem-core.exe",)}
    )
    monkeypatch.setattr(
        package_release,
        "copy_ui",
        lambda destination: (destination / "ui").mkdir(),
    )
    legacy = tmp_path / "gem-core.exe"
    legacy.write_bytes(b"legacy-1.7")
    candidate = tmp_path / "gem-core-1.11.0-candidate.exe"
    candidate_bytes = b"candidate-1.11\0" + b"\0".join(
        package_release.NATIVE_CURRENT_MARKERS
    )
    candidate.write_bytes(candidate_bytes)
    output = tmp_path / "candidate.zip"

    package_release.build("windows", output, candidate)

    assert legacy.read_bytes() == b"legacy-1.7"
    with zipfile.ZipFile(output) as archive:
        assert archive.read("AnisGuard-Release/gem-core.exe") == candidate_bytes


@pytest.mark.parametrize(
    ("platform", "native_name"),
    (("linux", "gem-core"), ("windows", "gem-core.exe")),
)
def test_default_build_refuses_stale_native_binary(
    platform, native_name, tmp_path, monkeypatch
):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    monkeypatch.setattr(package_release, "COMMON_FILES", ())
    monkeypatch.setattr(package_release, "PLATFORM_FILES", {platform: (native_name,)})
    monkeypatch.setattr(
        package_release,
        "copy_ui",
        lambda destination: (destination / "ui").mkdir(),
    )
    (tmp_path / native_name).write_bytes(b"stale native binary")

    with pytest.raises(SystemExit, match="missing current capability markers"):
        package_release.build(platform, tmp_path / "candidate.archive")


def test_public_agent_exception_matches_only_packaged_reviewed_files():
    packaged = {
        f"AnisGuard-Release/{name}"
        for name in package_release.COMMON_FILES
        if name.startswith(".agents/")
    }
    assert check_public_artifacts.PUBLIC_AGENT_FILES == packaged
    assert len(packaged) == 5


def test_windows_candidate_harness_uses_shared_public_artifact_policy():
    root = Path(__file__).resolve().parents[1]
    harness = (root / "tests/windows/Test-AnisGuardWindows.ps1").read_text(
        encoding="utf-8"
    )
    start = harness.index("function Expand-AnisGuardPackage")
    end = harness.index("\n$sourceRoot =", start)
    package_check = harness[start:end]

    assert (
        '$checkerPath = Join-Path $sourceRoot "scripts\\check_public_artifacts.py"'
        in package_check
    )
    assert "$pythonCommand = Get-Command python" in package_check
    assert "& $pythonExecutable $checkerPath $package 2>&1" in package_check
    forbidden = package_check.split("foreach ($forbidden in @(", 1)[1].split("))", 1)[0]
    assert '".agents"' not in forbidden
    assert all(f'"{path}"' in forbidden for path in (".codex", "tests", "node_modules"))

    workflow = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "-PackagePath" in workflow
    assert "AnisGuard-Windows-candidate.zip" in workflow


@pytest.mark.parametrize("name", sorted(check_public_artifacts.PUBLIC_AGENT_FILES))
def test_reviewed_public_skill_members_are_accepted(name):
    assert check_public_artifacts.check_member(name, b"public skill text\n") == []


@pytest.mark.parametrize(
    "name",
    [
        "AnisGuard-Release/.agents/episodic_memory.md",
        "AnisGuard-Release/.agents/mcp_config.json",
        "AnisGuard-Release/.agents/working/working-set-v1.json",
        "AnisGuard-Release/.agents/skills/clear-context/private.md",
        "AnisGuard-Release/.agents/skills/clear-context/SKILL.md.extra",
        "other-root/.agents/skills/clear-context/SKILL.md",
        "AnisGuard-Release/.agents/skills/clear-context/references/../SKILL.md",
        r"AnisGuard-Release\.agents\episodic_memory.md",
        r"C:\AnisGuard-Release\.agents\episodic_memory.md",
        r"\\server\share\AnisGuard-Release\.agents\episodic_memory.md",
        "AnisGuard-Release/.codex/.agents/skills/clear-context/SKILL.md",
        "AnisGuard-Release/.some-local-tool/memory/facts.json",
        r"AnisGuard-Release\.some-local-tool\memory\facts.json",
    ],
)
def test_public_agent_exception_does_not_allow_private_or_aliased_members(name):
    problems = check_public_artifacts.check_member(name, b"retained private state\n")
    assert any("forbidden path component(s)" in problem for problem in problems)


@pytest.mark.parametrize("name", sorted(check_public_artifacts.PUBLIC_AGENT_FILES))
def test_public_skill_exception_keeps_private_marker_checks(name):
    problems = check_public_artifacts.check_member(name, b"/home/developer/private")
    assert any("contains private marker" in problem for problem in problems)


@pytest.mark.parametrize("archive_type", ["zip", "tar"])
def test_public_skill_exception_applies_through_both_archive_readers(
    tmp_path, archive_type
):
    public_names = sorted(check_public_artifacts.PUBLIC_AGENT_FILES)
    private_names = [
        "AnisGuard-Release/.agents/episodic_memory.md",
        r"AnisGuard-Release\.agents\episodic_memory.md",
    ]
    if archive_type == "zip":
        path = tmp_path / "candidate.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name in public_names:
                archive.writestr(name, "public skill text\n")
            for name in private_names:
                archive.writestr(name, "retained state\n")
    else:
        path = tmp_path / "candidate.tar.gz"
        payload = tmp_path / "payload.txt"
        payload.write_text("public skill text\n")
        with tarfile.open(path, "w:gz") as archive:
            for name in public_names + private_names:
                archive.add(payload, arcname=name)
    problems = check_public_artifacts.inspect_archives((path,))
    assert problems == [
        f"{name}: forbidden path component(s): .agents" for name in private_names
    ]


def test_runtime_preference_transaction_helpers_and_readme_links_are_packaged():
    assert (
        "anisguard/platform/preference_transaction.py" in package_release.COMMON_FILES
    )
    assert {"docs/REPOSITORY_GUIDE.md", "docs/RELEASE_MODEL.md"} <= set(
        package_release.COMMON_FILES
    )


def test_exact_public_derivation_preserves_canonical_state(tmp_path, monkeypatch):
    source = tmp_path / "source"
    staging = tmp_path / "staging"
    source.mkdir()
    staging.mkdir()
    monkeypatch.setattr(package_release, "ROOT", source)
    canonical = {
        "registry": {"version": "current"},
        "path": "/home/developer/peer-workstation",
    }
    original = json.dumps(canonical)
    (source / "capability_ledger.json").write_text(original)
    (staging / "capability_ledger.json").write_text(original)
    (staging / "docs").mkdir()
    guide = staging / "docs/REPOSITORY_GUIDE.md"
    guide.write_text("private canonical guide")
    for name in (
        "LINUX_INSTALL_GUIDE.md",
        "ANISGUARD_CAPABILITIES.md",
        "RELEASE_MODEL.md",
        "ANISGUARD_MASTER_SOURCE_OF_TRUTH.md",
    ):
        (staging / "docs" / name).write_text("portable guide")

    package_release.derive_public_files(staging, "linux")
    package_release.require_public_staging(staging)

    exported = json.loads((staging / "capability_ledger.json").read_text())
    assert exported["registry"] == canonical["registry"]
    assert exported["path"] == "/exact/selected/integration-repository"
    assert (source / "capability_ledger.json").read_text() == original
    assert "LINUX_INSTALL_GUIDE.md" in guide.read_text()
    assert "private canonical guide" not in guide.read_text()


def test_unreviewed_private_marker_refuses_export_before_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    monkeypatch.setattr(package_release, "COMMON_FILES", ("server.py",))
    monkeypatch.setattr(package_release, "PLATFORM_FILES", {"linux": ("gem-core",)})
    monkeypatch.setattr(
        package_release, "copy_ui", lambda destination: (destination / "ui").mkdir()
    )
    (tmp_path / "server.py").write_text(
        "private = '/home/developer/new-private-path'\n"
    )
    (tmp_path / "gem-core").write_bytes(
        b"\0".join(package_release.NATIVE_CURRENT_MARKERS)
    )
    output = tmp_path / "candidate.tar.gz"

    with pytest.raises(SystemExit, match="Public export refused"):
        package_release.build("linux", output)

    assert not output.exists()
    assert "/home/developer/new-private-path" in (tmp_path / "server.py").read_text()


def test_personal_profile_retains_allowlisted_canonical_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    monkeypatch.setattr(package_release, "COMMON_FILES", ("capability_ledger.json",))
    monkeypatch.setattr(package_release, "PLATFORM_FILES", {"linux": ("gem-core",)})
    monkeypatch.setattr(
        package_release, "copy_ui", lambda destination: (destination / "ui").mkdir()
    )
    original = b'{"path":"/home/developer/peer-workstation"}'
    (tmp_path / "capability_ledger.json").write_bytes(original)
    (tmp_path / "gem-core").write_bytes(
        b"\0".join(package_release.NATIVE_CURRENT_MARKERS)
    )
    output = tmp_path / "personal-candidate.tar.gz"

    package_release.build("linux", output, profile="personal")

    with tarfile.open(output) as archive:
        member = archive.extractfile("AnisGuard-Release/capability_ledger.json")
        assert member is not None and member.read() == original
        manifest = archive.extractfile("AnisGuard-Release/RELEASE_MANIFEST.json")
        assert manifest is not None
        assert json.loads(manifest.read())["profile"] == "personal"
    assert check_public_artifacts.inspect_archives((output,))


@pytest.mark.parametrize(
    "example",
    [
        "`[label](/absolute/path)`",
        "``[label](/absolute/path) `literal` ``",
        "```markdown\n[label](/absolute/path)\n```",
    ],
)
def test_public_document_projection_preserves_literal_link_examples(
    example, tmp_path, monkeypatch
):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    projected = package_release.project_document_links(
        tmp_path, "docs/guide.md", example
    )
    assert projected == example
    with pytest.raises(SystemExit, match="Unresolved release document link"):
        package_release.project_document_links(
            tmp_path, "docs/guide.md", example + " [missing](missing.md)"
        )


def test_public_document_projection_keeps_runtime_links_and_labels_source_limits(
    tmp_path, monkeypatch
):
    source = tmp_path / "source"
    staging = tmp_path / "staging"
    for directory in (source / "docs", staging / "docs", source / ".codex/recovery"):
        directory.mkdir(parents=True)
    monkeypatch.setattr(package_release, "ROOT", source)
    (source / "docs/source.md").write_text("source")
    (source / ".codex/recovery/report.md").write_text("private evidence")
    (staging / "docs/runtime.md").write_text("runtime")
    text = (
        "[runtime](runtime.md#ready) [source](source.md) "
        "[report](../.codex/recovery/report.md)"
    )

    projected = package_release.project_document_links(staging, "docs/guide.md", text)

    assert "[runtime](runtime.md#ready)" in projected
    assert "source (source-only: `docs/source.md`)" in projected
    assert (
        "report (private evidence excluded: `.codex/recovery/report.md`)" in projected
    )
    with pytest.raises(SystemExit, match="Unresolved release document link"):
        package_release.project_document_links(
            staging, "docs/guide.md", "[missing](missing.md)"
        )


def test_export_manifest_hashes_selected_native_candidate_and_derived_text(
    tmp_path, monkeypatch
):
    source = tmp_path / "source"
    staging = tmp_path / "staging"
    source.mkdir()
    staging.mkdir()
    monkeypatch.setattr(package_release, "ROOT", source)
    (source / "gem-core").write_bytes(b"old canonical binary")
    native = tmp_path / "selected-native"
    native.write_bytes(b"selected current native")
    (staging / "gem-core").write_bytes(native.read_bytes())
    (source / "README.md").write_text("canonical")
    (staging / "README.md").write_text("public projection")

    package_release.write_release_manifest(staging, "linux", "public", native)

    manifest = json.loads((staging / "RELEASE_MANIFEST.json").read_text())
    entries = {entry["path"]: entry for entry in manifest["files"]}
    assert (
        entries["gem-core"]["source_sha256"]
        == hashlib.sha256(native.read_bytes()).hexdigest()
    )
    assert entries["gem-core"]["derived"] is False
    assert entries["README.md"]["derived"] is True
    assert "/home/" not in json.dumps(manifest)


def test_direct_build_refuses_existing_output_without_changing_it(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    output = tmp_path / "candidate.tar.gz"
    output.write_bytes(b"existing candidate")
    with pytest.raises(SystemExit, match="Refusing to overwrite"):
        package_release.build("linux", output)
    assert output.read_bytes() == b"existing candidate"


@pytest.mark.parametrize("ui_link", [False, True])
def test_release_copy_refuses_symlink_sources(tmp_path, monkeypatch, ui_link):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    (target / "asset.txt").write_text("private source")
    staging = tmp_path / "staging"
    staging.mkdir()
    if ui_link:
        (tmp_path / "ui").symlink_to(target, target_is_directory=True)
        with pytest.raises(SystemExit, match="Missing required release directory"):
            package_release.copy_ui(staging)
    else:
        (tmp_path / "server.py").symlink_to(target / "asset.txt")
        with pytest.raises(SystemExit, match="symlink requires review"):
            package_release.copy_file("server.py", staging)


@pytest.mark.parametrize("platform", ["linux", "windows"])
def test_archive_rebuild_ignores_source_and_staging_times_preserving_payload_modes(
    platform, tmp_path, monkeypatch
):
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    monkeypatch.setattr(package_release, "COMMON_FILES", ("server.py",))
    native_name = "gem-core.exe" if platform == "windows" else "gem-core"
    monkeypatch.setattr(package_release, "PLATFORM_FILES", {platform: (native_name,)})
    monkeypatch.setattr(
        package_release, "copy_ui", lambda destination: (destination / "ui").mkdir()
    )
    native = tmp_path / native_name
    native.write_bytes(b"\0".join(package_release.NATIVE_CURRENT_MARKERS))
    native.chmod(0o755)
    source = tmp_path / "server.py"
    source.write_text("print('portable')\n")
    original = source.read_bytes()
    extension = ".zip" if platform == "windows" else ".tar.gz"
    first = tmp_path / ("first" + extension)
    second = tmp_path / ("different-name" + extension)
    os.utime(source, (1_000_000_000, 1_000_000_000))
    os.utime(native, (1_000_000_000, 1_000_000_000))
    package_release.build(platform, first)
    os.utime(source, (1_700_000_000, 1_700_000_000))
    os.utime(native, (1_700_000_000, 1_700_000_000))
    package_release.build(platform, second)

    assert first.read_bytes() == second.read_bytes()
    assert source.read_bytes() == original
    if platform == "windows":
        with zipfile.ZipFile(first) as archive:
            assert archive.read("AnisGuard-Release/server.py") == original
            assert all(
                info.date_time == (1980, 1, 1, 0, 0, 0) for info in archive.infolist()
            )
            assert (
                archive.getinfo("AnisGuard-Release/" + native_name).external_attr >> 16
            ) & 0o777 == 0o755
    else:
        with tarfile.open(first) as archive:
            payload = archive.extractfile("AnisGuard-Release/server.py")
            assert payload is not None and payload.read() == original
            assert all(
                (info.uid, info.gid, info.uname, info.gname, info.mtime)
                == (0, 0, "", "", 0)
                for info in archive.getmembers()
            )
            assert archive.getmember("AnisGuard-Release/" + native_name).mode == 0o755


def test_controller_runtime_source_closure_is_packaged_without_private_state():
    import ast

    common = set(package_release.COMMON_FILES)
    expected = {p.name for p in package_release.ROOT.glob("context_controller*.py")}
    assert expected <= common
    assert "anisguard/controller/context_controller_library.py" in common
    assert b"source_scope_filter_v1" in package_release.NATIVE_CURRENT_MARKERS
    for name in expected:
        for node in ast.walk(ast.parse((package_release.ROOT / name).read_text())):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("context_controller")
            ):
                assert node.module.replace(".", "/") + ".py" in common
    assert not any(".agents/experimental-controller" in name for name in common)


def test_staged_profiled_ordinary_turn_and_focus_routes(
    tmp_path, experimental_core_binary
):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    for relative in package_release.COMMON_FILES:
        if Path(relative).suffix in {".py", ".json"}:
            package_release.copy_file(relative, runtime)
    shutil.copy2(experimental_core_binary, runtime / "gem-core")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "probe.py").write_text("def startup():\n    return True\n")
    (workspace / "capability_ledger.json").write_text(
        json.dumps(
            {
                "completion_programme": {"current_task": "T708"},
                "tasks": [
                    {
                        "id": "T708",
                        "title": "Staged runtime smoke",
                        "acceptance": "Profile and focus routes execute from staging",
                        "execution": {"next_action": "Inspect the staged startup"},
                    }
                ],
            }
        )
    )
    script = tmp_path / "staging_probe.py"
    script.write_text(
        r"""
import json
from pathlib import Path
import sys

runtime, workspace = map(Path, sys.argv[1:])
sys.path.insert(0, str(runtime))
from anisguard.controller import context_controller_engine
import context_controller_host
from anisguard.core import developer_profile
from anisguard.core import task_focus

for module in (
    context_controller_engine, context_controller_host, developer_profile, task_focus
):
    assert Path(module.__file__).resolve().is_relative_to(runtime)

with context_controller_engine.ControllerEngine(
    workspace, runtime / "gem-core", enable_learning=True
) as engine:
    def call(name, **arguments):
        response = context_controller_host.respond(
            engine,
            {"id": 1, "method": "tools/call", "params": {
                "name": name,
                "arguments": {"repo_scope": str(workspace), **arguments},
            }},
        )
        assert "error" not in response, response
        return json.loads(response["result"]["content"][0]["text"])

    created = call(
        "controller_developer_profile", action="create",
        profile_id="staged-person", display_name="Staged person",
    )
    assert created["success"] is True
    result = call(
        "controller_run_turn", developer_profile_id="staged-person",
        continuity={"mode": "off"},
        request={
            "text": "Inspect startup in probe.py", "project_purpose": "Staging smoke"
        },
    )
    handle = result["context_handle"]
    assert engine.scopes.freeze(handle, context_controller_host.HOST_CLIENT_ID)[
        "developer_profile_id"
    ] == "staged-person"
    focus = call(
        "controller_task_focus", action="request_interruption",
        context_handle=handle, parent_task_id="T708", child_focus="Check startup first",
    )
    assert focus["state"]["active_focus"]["profile_id"] == "staged-person"
    inspected = call("controller_task_focus", action="inspect", context_handle=handle)
    assert inspected["state"]["has_active_focus"] is True
    print(json.dumps({"loaded_from_staging": True, "profile": "staged-person"}))
"""
    )
    result = subprocess.run(
        [sys.executable, "-I", str(script), str(runtime), str(workspace)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == {
        "loaded_from_staging": True,
        "profile": "staged-person",
    }


@pytest.mark.parametrize("platform", ["linux", "windows"])
def test_sprint3_public_docs_are_packaged_cleanly_for_both_platforms(
    platform, tmp_path, monkeypatch
):
    required = {
        "ABOUT.md",
        "SECURITY.md",
        "CONTRIBUTING.md",
        "docs/LAN_TAILSCALE_GUIDE.md",
    }
    assert required <= set(package_release.COMMON_FILES)
    canonical_root = package_release.ROOT
    source = tmp_path / "source"
    source.mkdir()
    for relative in required:
        target = source / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        content = (canonical_root / relative).read_bytes()
        assert (
            check_public_artifacts.check_member(
                f"AnisGuard-Release/{relative}", content
            )
            == []
        )
        target.write_bytes(content)
    native_name = "gem-core.exe" if platform == "windows" else "gem-core"
    (source / native_name).write_bytes(
        b"\0".join(package_release.NATIVE_CURRENT_MARKERS)
    )
    monkeypatch.setattr(package_release, "ROOT", source)
    monkeypatch.setattr(package_release, "COMMON_FILES", tuple(sorted(required)))
    monkeypatch.setattr(package_release, "PLATFORM_FILES", {platform: (native_name,)})
    monkeypatch.setattr(
        package_release, "copy_ui", lambda destination: (destination / "ui").mkdir()
    )
    archive_name = "candidate.zip" if platform == "windows" else "candidate.tar.gz"
    output = source / archive_name

    package_release.build(platform, output, profile="public")

    assert check_public_artifacts.inspect_archives((output,)) == []
    if platform == "windows":
        with zipfile.ZipFile(output) as archive:
            names = set(archive.namelist())
    else:
        with tarfile.open(output) as archive:
            names = {member.name for member in archive.getmembers() if member.isfile()}
    for relative in required:
        assert f"AnisGuard-Release/{relative}" in names
