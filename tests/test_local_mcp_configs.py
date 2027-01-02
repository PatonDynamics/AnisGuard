"""Regression checks for repository-local Codex and editor MCP bindings."""

import json
import re
from hashlib import sha256
from pathlib import Path

import pytest
import tomllib

import context_controller_host
import mcp_server

ROOT = Path(__file__).resolve().parent.parent


def _verified_runtime_binary(command: str, runtime_root: str) -> None:
    binary = Path(command.replace("${workspaceFolder}", str(ROOT)))
    assert binary == binary.resolve() and binary.name == "gem-core"
    resolved_root = Path(
        runtime_root.replace("${workspaceFolder}", str(ROOT))
    ).resolve()
    assert resolved_root == binary.parent
    if binary.parent != ROOT:
        assert binary.is_relative_to(
            ROOT / "runtime/releases"
        ) or binary.is_relative_to(ROOT / ".codex/recovery")
        manifest = json.loads((binary.parent / "CONTEXT_RUNTIME.json").read_bytes())
        assert (
            manifest["files"]["gem-core"]["sha256"]
            == sha256(binary.read_bytes()).hexdigest()
        )


def _native_binding(server: dict, index_name: str) -> None:
    _verified_runtime_binary(server["command"], server["env"]["ANISGUARD_RUNTIME_ROOT"])
    assert server["args"] == ["mcp"]
    assert Path(server["cwd"]).resolve() == ROOT
    assert server["env"]["ANISGUARD_REPO_ROOT"] == str(ROOT)
    assert server["env"]["ANISGUARD_GLOBAL_MEMORY_ROOT"] == str(
        Path.home() / ".anisguard" / "memory" / "global"
    )
    assert (
        Path(server["env"]["GEM_CORE_INDEX_PATH"]).resolve()
        == ROOT / ".agents" / index_name
    )
    assert Path(server["env"]["ANISGUARD_HELA_STATE_PATH"]).resolve() == (
        ROOT / ".agents" / "anisguard-hela-state-v2.txt"
    )
    assert server["env"]["ANISGUARD_HELA_MODE"] == "learn"
    assert server["env"]["ANISGUARD_HELA_RETENTION_PROFILE"] == "long_rotation"
    assert server["timeoutSeconds"] == 30


def test_canonical_source_does_not_mask_the_absolute_user_host_binding():
    path = ROOT / ".codex" / "config.toml"
    if not path.is_file():
        pytest.skip(
            "local .codex/config.toml is absent in clean developer-source checkouts"
        )
    with path.open("rb") as handle:
        config = tomllib.load(handle)
    text = path.read_text(encoding="utf-8")
    routes = config.get("mcp_servers", {})
    assert "anisguard" not in routes
    if "anisguard-experimental-controller-host" in routes:
        controller = routes["anisguard-experimental-controller-host"]
        assert Path(controller["cwd"]).resolve() == ROOT
        args = controller["args"]
        assert args[args.index("--repo") + 1] == str(ROOT)
    assert "inherits the receipt-managed user-host" in text
    assert "relative project override" in text


def test_antigravity_and_vscode_bindings_use_native_repo_local_indexes():
    ag_cfg = ROOT / ".agents" / "mcp_config.json"
    vs_cfg = ROOT / ".vscode" / "mcp.json"
    if not ag_cfg.is_file() or not vs_cfg.is_file():
        pytest.skip(
            "local client MCP configs are absent in clean developer-source checkouts"
        )
    with ag_cfg.open(encoding="utf-8") as handle:
        antigravity = json.load(handle)["mcpServers"]["anisguard-memory"]
    with vs_cfg.open(encoding="utf-8") as handle:
        vscode = json.load(handle)["servers"]["anisguard-memory"]
    _native_binding(antigravity, "anisguard-antigravity-index.bin")
    _verified_runtime_binary(vscode["command"], vscode["env"]["ANISGUARD_RUNTIME_ROOT"])
    assert {k: v for k, v in vscode.items() if k != "command"} == {
        "type": "stdio",
        "args": ["mcp"],
        "cwd": "${workspaceFolder}",
        "env": {
            "ANISGUARD_REPO_ROOT": "${workspaceFolder}",
            "ANISGUARD_GLOBAL_MEMORY_ROOT": ("${userHome}/.anisguard/memory/global"),
            "GEM_CORE_INDEX_PATH": (
                "${workspaceFolder}/.agents/anisguard-antigravity-index.bin"
            ),
            "ANISGUARD_HELA_STATE_PATH": (
                "${workspaceFolder}/.agents/anisguard-hela-state-v2.txt"
            ),
            "ANISGUARD_HELA_MODE": "learn",
            "ANISGUARD_HELA_RETENTION_PROFILE": "long_rotation",
            "ANISGUARD_RUNTIME_ROOT": vscode["env"]["ANISGUARD_RUNTIME_ROOT"],
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    }


def test_runtime_entrypoints_keep_native_indexes_inside_each_repository():
    for script in (
        ROOT / "scripts" / "linux" / "Deploy-Shield.sh",
        ROOT / "scripts" / "windows" / "Deploy-Shield.ps1",
        ROOT / "mcp_server.py",
    ):
        content = script.read_text(encoding="utf-8")
        assert "gem_indexes" not in content
        assert "anisguard-index.bin" in content
    for script in (
        ROOT / "scripts" / "linux" / "Deploy-Shield.sh",
        ROOT / "scripts" / "windows" / "Deploy-Shield.ps1",
    ):
        content = script.read_text(encoding="utf-8")
        assert "anisguard-hela-state-v2.txt" in content
        assert "ANISGUARD_HELA_MODE" in content
        assert "ANISGUARD_HELA_RETENTION_PROFILE" in content


def test_antigravity_workspace_plugin_and_tool_names_fit_64_char_limit():
    name_re = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
    memory_tools = [
        tool.name for tool in mcp_server.get_registered_tools(profile="full")
    ]
    controller_tools = [tool["name"] for tool in context_controller_host.TOOLS]
    assert memory_tools
    assert controller_tools

    plugin_dir = ROOT / ".agents" / "plugins" / "anisguard-workspace"
    if not (plugin_dir / "plugin.json").is_file():
        for tool_name in memory_tools:
            assert name_re.fullmatch(f"mcp_anisguard_memory_{tool_name}")
        for tool_name in controller_tools:
            assert name_re.fullmatch(f"mcp_anisguard_controller_{tool_name}")
        return
    manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    mcp_cfg = json.loads((plugin_dir / "mcp_config.json").read_text(encoding="utf-8"))

    assert manifest["name"] == "anisguard"
    servers = mcp_cfg.get("mcpServers", {})
    assert set(servers) == {"memory", "controller"}

    memory_server = servers["memory"]
    _verified_runtime_binary(
        memory_server["command"],
        str(Path(memory_server["command"]).resolve().parent),
    )
    assert memory_server["args"] == ["mcp"]
    assert Path(memory_server["cwd"]).resolve() == ROOT
    assert (
        Path(memory_server["env"]["GEM_CORE_INDEX_PATH"]).resolve()
        == ROOT / ".agents" / "anisguard-antigravity-index.bin"
    )
    assert (
        Path(memory_server["env"]["ANISGUARD_HELA_STATE_PATH"]).resolve()
        == ROOT / ".agents" / "anisguard-hela-state-v2.txt"
    )
    assert memory_server["env"]["ANISGUARD_HELA_MODE"] == "learn"
    assert memory_server["env"]["ANISGUARD_HELA_RETENTION_PROFILE"] == "long_rotation"

    controller_server = servers["controller"]
    ctrl_args = controller_server["args"]
    runtime_root = controller_server["env"]["ANISGUARD_RUNTIME_ROOT"]
    expected_host = Path(runtime_root).resolve() / "context_controller_host.py"
    assert Path(ctrl_args[0]).resolve() == expected_host
    assert ctrl_args[ctrl_args.index("--repo") + 1] == str(ROOT)
    expected_client_id = "antigravity:workspace-shield"
    assert ctrl_args[ctrl_args.index("--client-id") + 1] == expected_client_id
    _verified_runtime_binary(ctrl_args[ctrl_args.index("--native") + 1], runtime_root)
    assert Path(controller_server["cwd"]).resolve() == ROOT

    for tool_name in memory_tools:
        prefixed = f"mcp_{manifest['name']}_memory_{tool_name}"
        assert name_re.fullmatch(prefixed), (
            f"Invalid Antigravity tool name: {prefixed} ({len(prefixed)})"
        )
        top_level_prefixed = f"mcp_anisguard-memory_{tool_name}"
        assert name_re.fullmatch(top_level_prefixed), (
            f"Invalid top-level tool name: {top_level_prefixed} "
            f"({len(top_level_prefixed)})"
        )

    for tool_name in controller_tools:
        prefixed = f"mcp_{manifest['name']}_controller_{tool_name}"
        assert name_re.fullmatch(prefixed), (
            f"Invalid controller tool name: {prefixed} ({len(prefixed)})"
        )
