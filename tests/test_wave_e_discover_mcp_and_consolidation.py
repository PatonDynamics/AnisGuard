#!/usr/bin/env python3
"""Wave E tests: Progressive Discovery MCP Profile (C++ & Python) and Consolidation."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
GEM_CORE = Path(
    os.environ.get("ANISGUARD_EXPERIMENTAL_CORE", str(REPO_ROOT / "gem-core"))
)

PINNED_DISCOVER_NAMES = [
    "query_memory",
    "record_memory_checkpoint",
    "get_memory_status",
    "begin_session",
    "execute_context_flow",
    "discover_anisguard_tools",
    "invoke_anisguard_tool",
]


def _load_module(module_name: str, path: Path):
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    mod.__name__ = module_name
    spec.loader.exec_module(mod)
    return mod


def _run_native_mcp(
    repo: Path,
    requests: list[dict[str, Any]],
    extra_env: dict[str, str] | None = None,
    cli_args: list[str] | None = None,
) -> dict[int, dict[str, Any]]:
    assert GEM_CORE.exists(), f"Missing compiled native binary: {GEM_CORE}"
    env = {
        "HOME": str(Path.home()),
        "PATH": os.environ.get("PATH", os.defpath),
        "ANISGUARD_REPO_ROOT": str(repo),
        "ANISGUARD_HELA_MODE": "read_only",
    }
    if extra_env:
        env.update(extra_env)

    wire = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "wave-e-test", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        *requests,
    ]
    payload = "\n".join(json.dumps(msg) for msg in wire) + "\n"
    cmd = [str(GEM_CORE), "mcp", *(cli_args or [])]
    proc = subprocess.run(
        cmd,
        input=payload,
        text=True,
        capture_output=True,
        cwd=repo,
        env=env,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, (
        f"gem-core mcp failed ({proc.returncode}): {proc.stderr}"
    )
    responses: dict[int, dict[str, Any]] = {}
    for line in proc.stdout.splitlines():
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(msg, dict) and isinstance(msg.get("id"), int):
            responses[msg["id"]] = msg
    return responses


def _extract_tool_text(response: dict[str, Any]) -> tuple[bool, str]:
    result = response.get("result")
    assert isinstance(result, dict), f"Malformed JSON-RPC response: {response}"
    is_error = bool(result.get("isError", False))
    content = result.get("content")
    assert isinstance(content, list) and content, f"Missing content: {result}"
    text = str(content[0].get("text", ""))
    return is_error, text


@pytest.fixture
def isolated_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "wave_e_repo"
    repo.mkdir()
    (repo / "README.md").write_text("# Wave E Test Repo\n", encoding="utf-8")
    return repo.resolve()


class TestNativeDiscoverMcpProfile:
    def test_discover_profile_default_cuts_over_60pct_and_full_opt_in_serves_38_tools(
        self, isolated_repo: Path
    ) -> None:
        list_req = [{"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}]
        for full_label, full_env, full_cli in [
            ("env_full", {"ANISGUARD_MCP_PROFILE": "full"}, None),
            ("cli_full", None, ["--mcp-profile", "full"]),
            ("cli_full_eq", None, ["--mcp-profile=full"]),
        ]:
            full_resp = _run_native_mcp(
                isolated_repo, list_req, extra_env=full_env, cli_args=full_cli
            )[2]
            full_tools = full_resp["result"]["tools"]
            assert len(full_tools) == 38, f"{full_label}: {len(full_tools)}"
        full_bytes = len(json.dumps(full_tools, separators=(",", ":")))

        for label, env_extra, cli in [
            ("default_unset", None, None),
            ("env_discover", {"ANISGUARD_MCP_PROFILE": "discover"}, None),
            ("env_slim", {"ANISGUARD_MCP_PROFILE": "slim"}, None),
            ("cli_flag", None, ["--mcp-profile", "discover"]),
            ("cli_eq", None, ["--mcp-profile=discover"]),
        ]:
            disc_resp = _run_native_mcp(
                isolated_repo, list_req, extra_env=env_extra, cli_args=cli
            )[2]
            disc_tools = disc_resp["result"]["tools"]
            disc_names = [t["name"] for t in disc_tools]
            assert disc_names == PINNED_DISCOVER_NAMES, f"{label}: {disc_names}"
            disc_bytes = len(json.dumps(disc_tools, separators=(",", ":")))
            reduction = 1.0 - (disc_bytes / full_bytes)
            assert reduction >= 0.60, (
                f"{label} reduction too small: {disc_bytes} vs {full_bytes} ({reduction:.1%})"
            )

    def test_discover_search_by_query_category_and_schema_toggle(
        self, isolated_repo: Path
    ) -> None:
        reqs = [
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "discover_anisguard_tools",
                    "arguments": {
                        "query": "hela consolidation",
                        "limit": 5,
                        "include_schema": True,
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "discover_anisguard_tools",
                    "arguments": {
                        "category": "settings",
                        "limit": 10,
                        "include_schema": False,
                    },
                },
            },
        ]
        resps = _run_native_mcp(
            isolated_repo, reqs, extra_env={"ANISGUARD_MCP_PROFILE": "discover"}
        )

        is_err_q, text_q = _extract_tool_text(resps[2])
        assert not is_err_q
        data_q = json.loads(text_q)
        assert data_q["success"] is True
        assert data_q["total_catalog_tools"] == 38
        found_names = [entry["tool"]["name"] for entry in data_q["tools"]]
        assert "inspect_hela_consolidations" in found_names
        assert "propose_hela_consolidation" in found_names
        assert all(
            isinstance(entry["tool"].get("inputSchema"), dict)
            for entry in data_q["tools"]
        )

        is_err_c, text_c = _extract_tool_text(resps[3])
        assert not is_err_c
        data_c = json.loads(text_c)
        assert data_c["category"] == "settings"
        cat_names = sorted(entry["name"] for entry in data_c["tools"])
        assert cat_names == ["settings_apply", "settings_inspect", "settings_preview"]
        assert all("tool" not in entry for entry in data_c["tools"])

    def test_invoke_forwards_valid_calls_and_enforces_scope_and_anti_recursion(
        self, isolated_repo: Path
    ) -> None:
        wrong_scope = str((isolated_repo.parent / "other_repo").resolve())
        reqs = [
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "invoke_anisguard_tool",
                    "arguments": {
                        "tool_name": "get_workflow_profile",
                        "arguments": {"repo_scope": str(isolated_repo)},
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "invoke_anisguard_tool",
                    "arguments": {
                        "tool_name": "inspect_hela_consolidations",
                        "arguments": {"repo_scope": str(isolated_repo)},
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "invoke_anisguard_tool",
                    "arguments": {
                        "tool_name": "get_workflow_profile",
                        "arguments": {"repo_scope": wrong_scope},
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "invoke_anisguard_tool",
                    "arguments": {
                        "tool_name": "invoke_anisguard_tool",
                        "arguments": {
                            "tool_name": "get_workflow_profile",
                            "arguments": {},
                        },
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "invoke_anisguard_tool",
                    "arguments": {
                        "tool_name": "discover_anisguard_tools",
                        "arguments": {"query": "memory"},
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "invoke_anisguard_tool",
                    "arguments": {
                        "tool_name": "not_a_real_tool_name",
                        "arguments": {"repo_scope": str(isolated_repo)},
                    },
                },
            },
        ]
        resps = _run_native_mcp(
            isolated_repo, reqs, extra_env={"ANISGUARD_MCP_PROFILE": "discover"}
        )

        err2, text2 = _extract_tool_text(resps[2])
        assert not err2, f"get_workflow_profile via invoke failed: {text2}"
        assert "workflow" in text2.lower() or "profile" in text2.lower()

        err3, text3 = _extract_tool_text(resps[3])
        assert not err3, f"inspect_hela_consolidations via invoke failed: {text3}"
        assert "consolidation" in text3.lower() or "candidates" in text3.lower()

        err4, text4 = _extract_tool_text(resps[4])
        assert err4 is True, f"Mismatched repo_scope must be rejected: {text4}"

        for req_id in (5, 6, 7):
            err_i, text_i = _extract_tool_text(resps[req_id])
            assert err_i is True, f"Request {req_id} must be rejected: {text_i}"


class TestPythonDiscoverMcpParity:
    def test_python_discover_profile_and_dispatch(
        self, isolated_repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mcp_mod = _load_module("wave_e_mcp_server", REPO_ROOT / "mcp_server.py")
        monkeypatch.setenv(mcp_mod._REPO_ROOT_ENV, str(isolated_repo))

        full_tools = mcp_mod.get_registered_tools(profile="full")
        disc_tools = mcp_mod.get_registered_tools(profile="discover")
        assert len(full_tools) > len(disc_tools)
        disc_names = [t.name for t in disc_tools]
        assert "query_memory" in disc_names
        assert "execute_context_flow" in disc_names
        assert "discover_anisguard_tools" in disc_names
        assert "invoke_anisguard_tool" in disc_names

        monkeypatch.delenv("ANISGUARD_MCP_PROFILE", raising=False)
        default_tools = mcp_mod.get_registered_tools()
        assert [t.name for t in default_tools] == disc_names

        monkeypatch.setenv("ANISGUARD_MCP_PROFILE", "full")
        env_full_tools = mcp_mod.get_registered_tools()
        assert len(env_full_tools) == len(full_tools)

        monkeypatch.setenv("ANISGUARD_MCP_PROFILE", "discover")
        env_tools = mcp_mod.get_registered_tools()
        assert [t.name for t in env_tools] == disc_names

        disc_res = asyncio.run(
            mcp_mod.call_tool(
                "discover_anisguard_tools",
                {"query": "workflow profile", "limit": 5, "include_schema": True},
            )
        )
        assert not disc_res.isError
        disc_data = json.loads(disc_res.content[0].text)
        assert disc_data["success"] is True
        assert any(
            entry["tool"]["name"] == "get_workflow_profile"
            for entry in disc_data["tools"]
        )

        inv_res = asyncio.run(
            mcp_mod.call_tool(
                "invoke_anisguard_tool",
                {
                    "tool_name": "get_workflow_profile",
                    "arguments": {"repo_scope": str(isolated_repo)},
                },
            )
        )
        assert not getattr(inv_res, "isError", False)

        for bad_target in (
            "invoke_anisguard_tool",
            "discover_anisguard_tools",
            "unknown_tool_xyz",
        ):
            bad_res = asyncio.run(
                mcp_mod.call_tool(
                    "invoke_anisguard_tool",
                    {"tool_name": bad_target, "arguments": {}},
                )
            )
            assert bad_res.isError is True


class TestWaveEConsolidationGuards:
    def test_complexity_baseline_ratcheted_to_12_max_16(self) -> None:
        mod = _load_module(
            "wave_e_check_complexity", REPO_ROOT / "scripts" / "check_complexity.py"
        )
        assert len(mod.BASELINE) <= 12
        assert max(mod.BASELINE.values(), default=0) <= 16

    def test_mcp_schema_safety_validates_both_full_and_discover(self) -> None:
        mod = _load_module(
            "wave_e_schema_safety",
            REPO_ROOT / "scripts" / "check_mcp_schema_safety.py",
        )
        report = mod.verify_native_mcp_schemas(GEM_CORE, REPO_ROOT)
        assert report["passed"] is True, report
        assert report["tools_checked"] == 38
        assert report["discover_tools_checked"] == 7
        assert report["findings"] == []
