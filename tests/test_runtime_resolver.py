"""Exact runtime-file transactions; no real editor or home changes."""

import json
from pathlib import Path

import pytest

from anisguard.platform import deployment_transaction as transaction
from anisguard.platform import runtime_resolver as resolver


def runtime(tmp_path):
    binary = tmp_path / ("gem-core.exe" if resolver.os.name == "nt" else "gem-core")
    binary.write_text("native")
    binary.chmod(0o755)
    return resolver.resolve_runtime(tmp_path)


def test_runtime_refuses_non_executable_linux_binary(tmp_path):
    resolved = runtime(tmp_path)
    Path(resolved["command"]).chmod(0o644)
    assert resolver.resolve_runtime(tmp_path)["available"] == (resolver.os.name == "nt")


@pytest.mark.parametrize("client", ["codex", "antigravity"])
def test_exact_restore_preserves_original_bytes_and_mode(tmp_path, client):
    repo = tmp_path / "repo"
    target = repo / resolver.TARGETS[client]
    target.parent.mkdir(parents=True)
    before = (
        b'# user\r\n[profile]\r\nname="keep"\r\n'
        if client == "codex"
        else (
            b'\xef\xbb\xbf{"mcpServers":{"other":{"command":"keep"},'
            b'"anisguard-memory":{"command":"old"}}}'
        )
    )
    target.write_bytes(before)
    target.chmod(0o640)
    resolved = runtime(tmp_path)
    preview = resolver.preview(repo, client, resolved)
    assert preview["available"], preview
    assert target.read_bytes() == before
    with pytest.raises(ValueError, match="Preview"):
        resolver.apply(repo, client, resolved)
    applied = resolver.apply(repo, client, resolved, preview_id=preview["preview_id"])
    undo = resolver.reverse(repo, client, receipt_dir=applied["receipt_dir"])
    assert not undo["reversed"]
    resolver.reverse(
        repo, client, receipt_dir=applied["receipt_dir"], preview_id=undo["preview_id"]
    )
    assert target.read_bytes() == before
    assert target.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize(
    "content",
    [
        "# BEGIN ANISGUARD MANAGED MCP\n",
        "# END ANISGUARD MANAGED MCP\n# BEGIN ANISGUARD MANAGED MCP\n",
        '[mcp_servers.anisguard]\ncommand="manual"\n',
        '[mcp_servers."anisguard"]\ncommand="manual"\n',
        "invalid toml",
    ],
)
def test_ambiguous_codex_refused(tmp_path, content):
    target = tmp_path / ".codex/config.toml"
    target.parent.mkdir()
    target.write_text(content)
    assert not resolver.preview(tmp_path, "codex", runtime(tmp_path))["available"]
    assert target.read_text() == content


@pytest.mark.parametrize(
    "content", ["[]", '{"mcpServers":[]}', '{"a":1,"a":2}', '{"mcpServers":null}']
)
def test_invalid_mcp_refused(tmp_path, content):
    target = tmp_path / ".agents/mcp_config.json"
    target.parent.mkdir()
    target.write_text(content)
    assert not resolver.preview(tmp_path, "antigravity", runtime(tmp_path))["available"]
    assert target.read_text() == content


def test_scope_global_opt_in_and_workflow_dependencies(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    shield = repo / ".agents/shield_config.json"
    shield.write_text('{"workflow_depth":30}')
    resolved = runtime(tmp_path)
    plan = resolver.prepare(
        tmp_path, [repo], ["codex", "antigravity"], resolved, str(tmp_path / "global")
    )
    assert not (repo / ".codex").exists()
    shield.write_text('{"workflow_depth":70}')
    with pytest.raises(ValueError, match="Changed"):
        resolver.apply_plan(plan, plan["preview_id"])
    assert not (repo / ".codex").exists()
    plan = resolver.prepare(
        tmp_path, [repo], ["codex", "antigravity"], resolved, str(tmp_path / "global")
    )
    applied = resolver.apply_plan(plan, plan["preview_id"])
    env = json.loads((repo / ".agents/mcp_config.json").read_text())["mcpServers"][
        "anisguard-memory"
    ]["env"]
    assert env["ANISGUARD_GLOBAL_MEMORY_ROOT"] == str(tmp_path / "global")
    assert env["ANISGUARD_HELA_MODE"] == "learn"
    assert not (tmp_path / "global").exists()
    assert applied["running_client_verified"] is False


def test_interrupted_apply_restores_already_written_files(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    resolved = runtime(tmp_path)
    plan = resolver.prepare(tmp_path, [repo], ["antigravity", "codex"], resolved)
    real = transaction.atomic

    def fail(path, *args, **kwargs):
        if Path(path) == repo / ".codex/config.toml":
            raise OSError("injected failure")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(transaction, "atomic", fail)
    with pytest.raises(ValueError, match="recovery receipt"):
        resolver.apply_plan(plan, plan["preview_id"])
    monkeypatch.setattr(transaction, "atomic", real)
    receipt = next((tmp_path / resolver.RECOVERY).iterdir())
    preview = resolver.reverse_plan(tmp_path, receipt)
    resolver.reverse_plan(tmp_path, receipt, preview["preview_id"])
    assert not (repo / ".agents/mcp_config.json").exists()
    assert not (repo / ".codex/config.toml").exists()


def test_symlink_readonly_and_runtime_drift(tmp_path):
    resolved = runtime(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".codex").symlink_to(tmp_path, target_is_directory=True)
    assert not resolver.preview(repo, "codex", resolved)["available"]
    (repo / ".codex").unlink()
    (repo / ".codex").mkdir()
    target = repo / ".codex/config.toml"
    target.write_text("# owner\n")
    target.chmod(0o444)
    plan = resolver.prepare(tmp_path, [repo], ["codex"], resolved)
    with pytest.raises(ValueError, match="Read-only"):
        resolver.apply_plan(plan, plan["preview_id"])
    target.chmod(0o644)
    plan = resolver.prepare(tmp_path, [repo], ["codex"], resolved)
    Path(resolved["command"]).write_text("new runtime")
    with pytest.raises(ValueError, match="source changed"):
        resolver.apply_plan(plan, plan["preview_id"])


def test_antigravity_workspace_plugin_payload_mounts_both_servers(tmp_path):
    resolved = runtime(tmp_path)
    (tmp_path / "context_controller_host.py").write_text("# stub host\n")
    repo = tmp_path / "demo-repo"
    repo.mkdir()
    files = resolver.antigravity_workspace_plugin_payload(repo, resolved)
    manifest = files[resolver.ANTIGRAVITY_PLUGIN_MANIFEST]
    mcp = files[resolver.ANTIGRAVITY_PLUGIN_MCP]

    assert manifest["name"] == "anisguard"
    servers = mcp["mcpServers"]
    assert set(servers) == {"memory", "controller"}
    memory_entry = servers["memory"]
    assert memory_entry["command"] == resolved["command"]
    assert memory_entry["args"] == ["mcp"]
    assert memory_entry["env"]["ANISGUARD_REPO_ROOT"] == str(repo.resolve())

    controller_entry = servers["controller"]
    args = controller_entry["args"]
    assert args[args.index("--repo") + 1] == str(repo.resolve())
    assert args[args.index("--native") + 1] == resolved["command"]
    assert args[args.index("--client-id") + 1] == "antigravity:demo-repo"
