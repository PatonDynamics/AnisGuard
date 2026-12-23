"""Frozen sidecars remain independent of mutable candidate source and data."""

import json
import os
import subprocess
import sys

import pytest

from scripts.prepare_context_runtime import (
    ENTRIES,
    HOOK_ADAPTER,
    HOOK_LAUNCHER,
    HOOK_VERIFIER,
    hook_argv,
    prepare,
    verify,
)


def source_tree(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    for name in ENTRIES:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("import helper\n")
    (repo / "conversation_insights.py").write_text(
        "import helper\nprint(helper.VALUE)\n"
    )
    (repo / "helper.py").write_text(
        "if False:\n    import optional_helper\nVALUE = 'preserved'\n"
    )
    (repo / "optional_helper.py").write_text("VALUE = 'optional'\n")
    (repo / "working_set_contract.json").write_text('{"schema": 1}\n')
    (repo / "context_controller_presets.json").write_text("{}\n")
    native = tmp_path / "native"
    native.write_text("#!/bin/sh\nexit 0\n")
    native.chmod(0o755)
    return repo, native, repo / ".codex/recovery/frozen"


def unseal(root):
    # Only fixture-created runtime files are made writable for pytest cleanup.
    for path in root.rglob("*"):
        if path.is_dir():
            path.chmod(0o755)
    root.chmod(0o755)


def test_frozen_sidecar_uses_frozen_import_after_candidate_edit(tmp_path):
    repo, native, target = source_tree(tmp_path)
    result = prepare(repo, native, target)
    try:
        (repo / "helper.py").write_text("VALUE = 'candidate changed'\n")
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        frozen = subprocess.check_output(
            [sys.executable, str(target / "conversation_insights.py")],
            env=env,
            text=True,
        )
        candidate = subprocess.check_output(
            [sys.executable, str(repo / "conversation_insights.py")], env=env, text=True
        )
        assert frozen.strip() == "preserved"
        assert candidate.strip() == "candidate changed"
        assert verify(target)["runtime_id"] == result["runtime_id"]
        manifest = json.loads((target / "CONTEXT_RUNTIME.json").read_text())
        assert "optional_helper.py" in manifest["files"]
        assert not any(name.startswith(".agents/") for name in manifest["files"])
    finally:
        unseal(target)


def test_manifest_detects_tampered_helper(tmp_path):
    repo, native, target = source_tree(tmp_path)
    prepare(repo, native, target)
    try:
        helper = target / "helper.py"
        helper.chmod(0o644)
        helper.write_text("VALUE = 'tampered'\n")
        with pytest.raises(ValueError, match="identity mismatch"):
            verify(target)
    finally:
        unseal(target)


@pytest.mark.skipif(os.name != "posix", reason="POSIX command hook launcher")
@pytest.mark.parametrize("relative_path", [HOOK_ADAPTER, HOOK_VERIFIER])
def test_trusted_hook_refuses_modified_code_before_execution(tmp_path, relative_path):
    repo, native, target = source_tree(tmp_path)
    prepare(repo, native, target)
    try:
        command = hook_argv(target, repo, "codex")
        marker = tmp_path / "executed"
        tampered = target / relative_path
        tampered.chmod(0o644)
        tampered.write_text(f"open({str(marker)!r}, 'w').close()\n")
        result = subprocess.run(
            command, cwd=repo, check=True, capture_output=True, text=True, timeout=5
        )
        assert json.loads(result.stdout)["systemMessage"].endswith(
            "The trusted hook files changed."
        )
        assert not marker.exists()
    finally:
        unseal(target)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux hook launcher")
def test_trusted_hook_supports_claude_code_without_changing_other_launchers(tmp_path):
    repo, native, target = source_tree(tmp_path)
    (repo / HOOK_ADAPTER).write_text('import helper\nHOSTS = ("claude_code",)\n')
    prepare(repo, native, target)
    try:
        command = hook_argv(target, repo, "claude_code")
        assert command[command.index("-c") + 1] != HOOK_LAUNCHER
        for host in ("codex", "antigravity"):
            assert HOOK_LAUNCHER in hook_argv(target, repo, host)
        adapter = target / HOOK_ADAPTER
        adapter.chmod(0o644)
        adapter.write_text("raise SystemExit('tampered')\n")
        result = subprocess.run(
            command, cwd=repo, check=True, capture_output=True, text=True, timeout=5
        )
        assert json.loads(result.stdout) == {
            "systemMessage": (
                "AnisGuard startup context unavailable. The trusted hook files changed."
            )
        }
        with pytest.raises(ValueError, match="requires the Antigravity host"):
            hook_argv(target, repo, "claude_code", allow_pre_invocation=True)
    finally:
        unseal(target)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux hook launcher")
def test_trusted_hook_forwards_exact_antigravity_profile_options(tmp_path):
    repo, native, target = source_tree(tmp_path)
    (repo / HOOK_ADAPTER).write_text(
        "import json, sys\nprint(json.dumps(sys.argv[1:]))\n"
    )
    (repo / HOOK_VERIFIER).write_text(
        "def verify(runtime, *, expected_runtime_id):\n    return None\n"
    )
    runtime_id = prepare(repo, native, target)["runtime_id"]
    try:
        cli, desktop = tmp_path / "CLI profile", tmp_path / "Desktop profile"
        options = {
            "antigravity_cli_data_root": cli,
            "antigravity_desktop_data_root": desktop,
        }
        command = hook_argv(target, repo, "antigravity", **options)
        result = subprocess.run(
            command, cwd=repo, check=True, capture_output=True, text=True, timeout=5
        )
        assert json.loads(result.stdout) == [
            "antigravity",
            "--repo",
            str(repo),
            "--runtime",
            str(target),
            "--runtime-id",
            runtime_id,
            "--antigravity-cli-data-root",
            str(cli),
            "--antigravity-desktop-data-root",
            str(desktop),
        ]
        with pytest.raises(ValueError, match="require the Antigravity host"):
            hook_argv(target, repo, "codex", **options)
        with pytest.raises(ValueError, match="must be distinct"):
            hook_argv(
                target,
                repo,
                "antigravity",
                **{**options, "antigravity_cli_data_root": desktop},
            )
        with pytest.raises(ValueError, match="absolute Antigravity profile path"):
            hook_argv(
                target, repo, "antigravity", antigravity_desktop_data_root="relative"
            )
    finally:
        unseal(target)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux hook launch")
def test_sealed_runtime_policy_selects_same_compact_hook_for_build_and_connect(
    tmp_path,
):
    repo, native, target = source_tree(tmp_path)
    prepare(repo, native, target, compact_source_snapshot=True)
    try:
        canonical = hook_argv(target, repo, "codex")
        legacy = hook_argv(target, repo, "codex", compact_source_snapshot=False)
        assert canonical == legacy + ["--compact-source-snapshot"]
        assert canonical == hook_argv(
            target, repo, "codex", compact_source_snapshot=True
        )
    finally:
        unseal(target)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux hook launch")
def test_sealed_runtime_adaptive_lod_policy_selects_same_hook_for_build_and_connect(
    tmp_path,
):
    repo, native, target = source_tree(tmp_path)
    prepare(repo, native, target, compact_source_snapshot=True, adaptive_lod=True)
    try:
        canonical = hook_argv(target, repo, "codex")
        without_lod = hook_argv(target, repo, "codex", adaptive_lod=False)
        assert canonical == without_lod + ["--adaptive-lod"]
        assert canonical == hook_argv(
            target, repo, "codex", compact_source_snapshot=True, adaptive_lod=True
        )
    finally:
        unseal(target)


def test_destination_must_be_new_repository_recovery_path(tmp_path):
    repo, native, target = source_tree(tmp_path)
    with pytest.raises(ValueError, match="recovery"):
        prepare(repo, native, tmp_path / "external")
    target.mkdir(parents=True)
    with pytest.raises(ValueError, match="new absolute"):
        prepare(repo, native, target)


def test_symlinked_local_helper_is_refused(tmp_path):
    repo, native, target = source_tree(tmp_path)
    helper = repo / "optional_helper.py"
    helper.unlink()
    helper.symlink_to(repo / "helper.py")
    with pytest.raises(ValueError, match="[Ss]ymlinked"):
        prepare(repo, native, target)


def test_symlinked_source_parent_is_refused(tmp_path):
    repo, native, target = source_tree(tmp_path)
    outside = tmp_path / "outside"
    (repo / "scripts").rename(outside)
    (repo / "scripts").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="Symlinked"):
        prepare(repo, native, target)


@pytest.mark.parametrize("link_kind", ["manifest", "directory"])
def test_verify_refuses_symlinked_manifest_or_unmanifested_import_directory(
    tmp_path, link_kind
):
    repo, native, target = source_tree(tmp_path)
    prepare(repo, native, target)
    unseal(target)
    if link_kind == "manifest":
        manifest = target / "CONTEXT_RUNTIME.json"
        outside = tmp_path / "manifest.json"
        outside.write_bytes(manifest.read_bytes())
        manifest.unlink()
        manifest.symlink_to(outside)
    else:
        (target / "urllib").symlink_to(repo, target_is_directory=True)
    with pytest.raises(ValueError, match="Symlinked"):
        verify(target)


def test_frozen_lab_pins_its_native_and_refuses_mutable_override(tmp_path, monkeypatch):
    import context_controller_lab as lab

    repo, native, target = source_tree(tmp_path)
    prepare(repo, native, target)
    try:
        monkeypatch.setattr(lab, "ROOT", target)
        controller = lab.LearningLab(repo)
        assert controller.binary == target / "gem-core"
        assert controller.runtime_identity["verified"] is True
        with pytest.raises(ValueError, match="bundled native"):
            lab.LearningLab(repo, native)
    finally:
        unseal(target)


@pytest.mark.skipif(os.name != "posix", reason="POSIX graph cache")
def test_frozen_graph_reader_uses_desktop_cache_and_live_engine_identity(tmp_path):
    from pathlib import Path

    repo, native, target = source_tree(tmp_path)
    (repo / ".git").mkdir()
    (repo / "context_controller_host.py").write_text(
        "from anisguard.core import source_graph\n"
    )
    src_root = Path(__file__).resolve().parents[1]
    graph_code = src_root / "anisguard/core/source_graph.py"
    for rel in (
        "anisguard/__init__.py",
        "anisguard/paths.py",
        "anisguard/core/__init__.py",
        "anisguard/core/source_graph.py",
    ):
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes((src_root / rel).read_bytes())
    cli = repo / "tools/source-lens/dist/graph-cli.js"
    cli.parent.mkdir(parents=True)
    cli.write_text("// Graph producer identity fixture\n")
    producer = """
from anisguard.core import source_graph as graph
root = graph.APP_ROOT
graph._save(root, ".", {
    "version": 1, "repo_scope": str(root), "selection": ".",
    "engine_id": graph._engine_identity(), "source_stats": {}, "directory_stats": {},
    "graph": {
        "schema_version": 1, "repo_scope": str(root), "selection": ".",
        "status": "ready", "graph_id": "d" * 64, "generated_at": "test",
        "analysis": {"engine": "Source Lens", "runtime_verified": False,
                     "coverage": {}, "limits": {}, "limitations": []},
        "nodes": [], "edges": [], "unresolved": [], "http_clients": [],
        "source_manifest": [],
    },
})
"""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run([sys.executable, "-c", producer], cwd=repo, env=env, check=True)
    prepare(repo, native, target)
    probe = """
import json, sys
sys.path.insert(0, sys.argv[1])
from anisguard.core import source_graph as graph
print(json.dumps(graph.inspect_identity(sys.argv[2])))
"""
    args = [sys.executable, "-I", "-B", "-c", probe, str(target), str(repo)]

    def freshness():
        result = subprocess.check_output(args, cwd=repo, env=env, timeout=5)
        return json.loads(result)["freshness"]

    try:
        assert freshness() == "current"
        cli.write_text("// A different graph producer identity\n")
        assert freshness() == "engine_changed"
        cli.write_text("// Graph producer identity fixture\n")
        (repo / "anisguard/core/source_graph.py").write_bytes(
            graph_code.read_bytes() + b"\n"
        )
        assert freshness() == "engine_unavailable"
        (repo / "anisguard/core/source_graph.py").rename(
            repo / "source_graph.before.py"
        )
        os.mkfifo(repo / "anisguard/core/source_graph.py")
        assert freshness() == "engine_unavailable"
        (repo / "anisguard/core/source_graph.py").rename(repo / "producer.fifo")
        (repo / "anisguard/core/source_graph.py").write_bytes(graph_code.read_bytes())
        cli.rename(cli.with_suffix(".before"))
        os.mkfifo(cli)
        assert freshness() == "engine_unavailable"
        assert not (target / ".codex").exists()
        assert verify(target)["verified"] is True
    finally:
        unseal(target)
