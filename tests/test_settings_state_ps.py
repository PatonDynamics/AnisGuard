"""PowerShell settings-state readback through the real HTTP handler."""

import json
import shutil
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from tests import test_deployment_http as http_fixtures

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=("python", "powershell"))
def backend(request, tmp_path, monkeypatch):
    # Reuse the real isolated HTTP fixture while making it visible in this module.
    yield from http_fixtures.backend.__wrapped__(request, tmp_path, monkeypatch)


@pytest.fixture
def powershell_settings_backend(backend):
    if backend[0] != "powershell":
        pytest.skip("PowerShell settings-state route only")
    _, _, _, runtime, _, _ = backend
    for name in ("scripts/settings_state.ps1", "scripts/deployment_transaction.ps1"):
        target = runtime / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    for contract in ROOT.glob("*_contract.json"):
        shutil.copy2(contract, runtime / contract.name)
    return backend


def get_state(backend, project):
    _, url, _, _, _, _ = backend
    url += "/api/settings-state?dir=" + urllib.parse.quote(str(project))
    with urllib.request.urlopen(url, timeout=15) as response:
        return response.status, json.load(response)


def test_client_binding_requires_mcp_arguments_and_enabled_codex(
    powershell_settings_backend,
):
    _, _, _, runtime, project, _ = powershell_settings_backend
    (project / ".agents/shield_config.json").write_text(
        '{"hela_process_mode":"off"}', encoding="utf-8"
    )
    antigravity_path = project / ".agents/mcp_config.json"
    antigravity_path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "anisguard-memory": {
                        "command": str(runtime / "gem-core.exe"),
                        "args": ["mcp"],
                        "cwd": str(project),
                        "env": {
                            "ANISGUARD_REPO_ROOT": str(project),
                            "ANISGUARD_HELA_MODE": "off",
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    codex_path = project / ".codex/config.toml"
    codex_path.parent.mkdir()

    def codex(activation_line=""):
        return (
            "# BEGIN ANISGUARD MANAGED MCP\n"
            "[mcp_servers.anisguard]\n"
            f'command = "{runtime / "gem-core.exe"}"\n'
            'args = ["mcp"]\n'
            f"{activation_line}"
            f'cwd = "{project}"\n'
            f'env = {{ ANISGUARD_REPO_ROOT = "{project}", '
            'ANISGUARD_HELA_MODE = "off" }\n'
            "# END ANISGUARD MANAGED MCP\n"
        )

    codex_path.write_text(codex(), encoding="utf-8")
    status, result = get_state(powershell_settings_backend, project)
    assert status == 200, result
    for binding in result["bindings"]:
        assert binding["state"] == "scope_path_mode_match", binding
        assert binding["args_matches"] is True, binding
        assert binding["enabled_matches"] is True, binding

    data = json.loads(antigravity_path.read_text(encoding="utf-8"))
    data["mcpServers"]["anisguard-memory"]["args"] = ["index"]
    antigravity_path.write_text(json.dumps(data), encoding="utf-8")
    codex_path.write_text(codex("enabled = false\n"), encoding="utf-8")
    _, result = get_state(powershell_settings_backend, project)
    assert result["bindings"][0]["state"] == "differs_or_incomplete", result
    assert result["bindings"][0]["args_matches"] is False, result
    assert result["bindings"][1]["state"] == "differs_or_incomplete", result
    assert result["bindings"][1]["enabled_matches"] is False, result

    entry = data["mcpServers"]["anisguard-memory"]
    entry["args"] = ["mcp"]
    entry["env"]["ANISGUARD_REPO_ROOT"] = str(project).upper()
    entry["cwd"] = str(project).upper()
    entry["command"] = str(runtime / "gem-core.exe").upper()
    antigravity_path.write_text(json.dumps(data), encoding="utf-8")
    _, result = get_state(powershell_settings_backend, project)
    binding = result["bindings"][0]
    assert binding["state"] == "differs_or_incomplete", binding
    assert not binding["scope_matches"] and not binding["cwd_matches"]
    assert not binding["command_matches"]

    codex_path.write_text(codex("disabled = true\n"), encoding="utf-8")
    _, result = get_state(powershell_settings_backend, project)
    assert result["bindings"][1]["state"] == "differs_or_incomplete", result
    assert result["bindings"][1]["enabled_matches"] is False, result


@pytest.mark.parametrize("workflow", [None, "broken", []])
def test_present_non_object_saved_workflow_is_unreadable(
    powershell_settings_backend, workflow
):
    _, _, _, _, project, state = powershell_settings_backend
    (state / "config.json").write_text(
        json.dumps({"workflow": workflow}), encoding="utf-8"
    )
    status, result = get_state(powershell_settings_backend, project)
    assert status == 200, result
    assert result["saved"]["state"] == "unreadable", result
    assert all(row["comparison"] == "unknown" for row in result["rows"]), result


@pytest.mark.parametrize(
    "config",
    [
        {"cb-autosweep": "false"},
        {"cb-globalhook": 1},
        {"slider-episodes": 0},
        {"slider-episodes": "101"},
    ],
)
def test_invalid_saved_options_are_not_reported_as_readable(
    powershell_settings_backend, config
):
    _, _, _, _, project, state = powershell_settings_backend
    (state / "config.json").write_text(json.dumps(config), encoding="utf-8")
    status, result = get_state(powershell_settings_backend, project)
    assert status == 200, result
    assert result["saved"]["state"] == "unreadable", result
    assert all(row["comparison"] == "unknown" for row in result["rows"]), result


@pytest.mark.parametrize(
    "applied",
    [
        {"workflow_depth": True},
        {"query_branches": 1000},
        {"evidence_selection_mode": "magic"},
        {"global_context_mode": "all"},
        {"live_settings_revision": True},
        {"live_settings_revision": 2**31},
    ],
)
def test_invalid_applied_settings_are_unreadable(powershell_settings_backend, applied):
    _, _, _, _, project, _ = powershell_settings_backend
    target = project / ".agents/shield_config.json"
    target.write_text(json.dumps(applied), encoding="utf-8")
    status, result = get_state(powershell_settings_backend, project)
    assert status == 200, result
    assert result["applied"]["state"] == "unreadable", result
    assert all(row["comparison"] == "unknown" for row in result["rows"]), result


def test_applied_status_does_not_invent_missing_defaults(
    powershell_settings_backend,
):
    _, _, _, _, project, _ = powershell_settings_backend
    (project / ".agents/shield_config.json").write_text(
        '{"owner_setting":{"keep":true}}', encoding="utf-8"
    )
    status, result = get_state(powershell_settings_backend, project)
    assert status == 200, result
    assert result["applied"]["state"] == "read", result
    rows = {row["key"]: row for row in result["rows"]}
    # Evidence policy is intentionally derived from its contract, but applied
    # workflow/global/control values must remain absent unless declared.
    for key in ("workflow_depth", "context_limit_percent", "global_context_mode"):
        assert rows[key]["applied"] is None, rows[key]
        assert rows[key]["comparison"] == "not_written", rows[key]
