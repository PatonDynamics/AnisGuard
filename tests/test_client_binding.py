import json
import os
from pathlib import Path

import tomllib

from anisguard.platform import client_binding


def _runtime(tmp_path: Path) -> Path:
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    native_name = "gem-core.exe" if os.name == "nt" else "gem-core"
    binary = runtime / native_name
    binary.write_bytes(b"native")
    if os.name != "nt":
        binary.chmod(0o755)
    return runtime


def _roots(tmp_path: Path):
    repo = tmp_path / "repo"
    global_memory = tmp_path / "global"
    home = tmp_path / "home"
    repo.mkdir()
    global_memory.mkdir()
    home.mkdir()
    return repo, global_memory, home


def test_antigravity_user_binding_preserves_unrelated_keys_and_reverses(tmp_path):
    repo, global_memory, home = _roots(tmp_path)
    runtime = _runtime(tmp_path)
    target = home / ".gemini" / "config" / "mcp_config.json"
    target.parent.mkdir(parents=True)
    original = {
        "mcpServers": {"other": {"command": "keep"}},
        "isolation_policies": {"context_bleeding": False},
    }
    target.write_text(json.dumps(original), encoding="utf-8")

    plan = client_binding.preview(
        repo, "antigravity", runtime, global_memory, home=home
    )
    assert plan["available"] and plan["scope"] == "user_host"
    assert target.read_text(encoding="utf-8") == json.dumps(original)
    result = client_binding.apply(
        repo,
        "antigravity",
        runtime,
        global_memory,
        home=home,
        expected_pre_hash=plan["pre_hash"],
        expected_post_hash=plan["post_hash"],
        receipt_dir=tmp_path / "receipt-antigravity",
    )
    assert result["applied"] is True
    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["mcpServers"]["other"] == {"command": "keep"}
    environment = document["mcpServers"]["anisguard-memory"]["env"]
    assert environment["ANISGUARD_GLOBAL_MEMORY_ROOT"] == str(global_memory)
    assert environment["ANISGUARD_HELA_RETENTION_PROFILE"] == "long_rotation"

    reversed_result = client_binding.reverse(tmp_path / "receipt-antigravity")
    assert reversed_result["reversed"] is True
    assert json.loads(target.read_text(encoding="utf-8")) == original


def test_codex_user_binding_is_managed_nonfatal_and_reversible(tmp_path):
    repo, global_memory, home = _roots(tmp_path)
    runtime = _runtime(tmp_path)
    target = home / ".codex" / "config.toml"
    target.parent.mkdir(parents=True)
    original = 'model = "gpt-test"\n\n[features]\nmemories = true\n'
    target.write_text(original, encoding="utf-8")

    plan = client_binding.preview(repo, "codex", runtime, global_memory, home=home)
    assert plan["available"] and "required = false" in plan["post_content"]
    result = client_binding.apply(
        repo,
        "codex",
        runtime,
        global_memory,
        home=home,
        expected_pre_hash=plan["pre_hash"],
        expected_post_hash=plan["post_hash"],
        receipt_dir=tmp_path / "receipt-codex",
    )
    assert result["applied"] is True
    parsed = tomllib.loads(target.read_text(encoding="utf-8"))
    entry = parsed["mcp_servers"]["anisguard"]
    assert entry["required"] is False
    assert entry["default_tools_approval_mode"] == "prompt"
    assert entry["env"]["ANISGUARD_REPO_ROOT"] == str(repo)
    assert entry["env"]["ANISGUARD_GLOBAL_MEMORY_ROOT"] == str(global_memory)
    assert entry["tools"]["begin_session"]["approval_mode"] == "approve"
    assert entry["tools"]["get_memory_status"]["approval_mode"] == "approve"
    assert "record_memory_checkpoint" not in entry["tools"]
    assert target.read_text(encoding="utf-8").count(client_binding.MANAGED_BEGIN) == 1

    reversed_result = client_binding.reverse(tmp_path / "receipt-codex")
    assert reversed_result["reversed"] is True
    assert target.read_text(encoding="utf-8") == original


def test_antigravity_single_entry_switch_refuses_to_displace_dual_binding(tmp_path):
    repo, global_memory, home = _roots(tmp_path)
    other_repo = tmp_path / "other-repo"
    other_repo.mkdir()
    runtime = _runtime(tmp_path)
    target = home / ".gemini" / "config" / "mcp_config.json"
    target.parent.mkdir(parents=True)

    first = client_binding.preview(
        repo, "antigravity", runtime, global_memory, home=home
    )
    document = json.loads(first["post_content"])
    document["mcpServers"]["anisguard-other"] = client_binding._antigravity_entry(
        other_repo, client_binding._runtime_binary(runtime), global_memory, "learn"
    )
    original = json.dumps(document, indent=2) + "\n"
    target.write_text(original, encoding="utf-8")

    current = client_binding.preview(
        repo, "antigravity", runtime, global_memory, home=home
    )
    assert current["available"] is True
    assert (
        json.loads(current["post_content"])["mcpServers"]["anisguard-other"]
        == (document["mcpServers"]["anisguard-other"])
    )
    displaced = client_binding.preview(
        other_repo, "antigravity", runtime, global_memory, home=home
    )
    assert displaced["available"] is False
    assert "multiple named AnisGuard entries" in displaced["reason"]
    assert target.read_text(encoding="utf-8") == original


def test_user_binding_uses_repository_profile_process_mode(tmp_path):
    repo, global_memory, home = _roots(tmp_path)
    runtime = _runtime(tmp_path)
    agents = repo / ".agents"
    agents.mkdir()
    (agents / "shield_config.json").write_text(
        json.dumps({"workflow_depth": 30, "workflow_profile": "focused"}),
        encoding="utf-8",
    )

    codex = client_binding.preview(repo, "codex", runtime, global_memory, home=home)
    antigravity = client_binding.preview(
        repo, "antigravity", runtime, global_memory, home=home
    )
    assert codex["hela_process_mode"] == "read_only"
    assert 'ANISGUARD_HELA_MODE = "read_only"' in codex["post_content"]
    assert antigravity["hela_process_mode"] == "read_only"
    assert (
        json.loads(antigravity["post_content"])["mcpServers"]["anisguard-memory"][
            "env"
        ]["ANISGUARD_HELA_MODE"]
        == "read_only"
    )


def test_preview_refuses_collisions_symlinks_and_stale_apply(tmp_path):
    repo, global_memory, home = _roots(tmp_path)
    runtime = _runtime(tmp_path)
    antigravity = home / ".gemini" / "config" / "mcp_config.json"
    antigravity.parent.mkdir(parents=True)
    antigravity.write_text(
        json.dumps({"mcpServers": {"anisguard-memory": {"command": "manual"}}}),
        encoding="utf-8",
    )
    collision = client_binding.preview(
        repo, "antigravity", runtime, global_memory, home=home
    )
    assert collision["available"] is False and "unmanaged" in collision["reason"]

    antigravity.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    antigravity.symlink_to(outside)
    symlink = client_binding.preview(
        repo, "antigravity", runtime, global_memory, home=home
    )
    assert symlink["available"] is False and "symlink" in symlink["reason"]

    codex = home / ".codex" / "config.toml"
    codex.parent.mkdir(parents=True)
    codex.write_text('model = "before"\n', encoding="utf-8")
    plan = client_binding.preview(repo, "codex", runtime, global_memory, home=home)
    codex.write_text('model = "after"\n', encoding="utf-8")
    stale = client_binding.apply(
        repo,
        "codex",
        runtime,
        global_memory,
        home=home,
        expected_pre_hash=plan["pre_hash"],
        expected_post_hash=plan["post_hash"],
        receipt_dir=tmp_path / "stale-receipt",
    )
    assert stale["available"] is False and "drifted" in stale["reason"]
