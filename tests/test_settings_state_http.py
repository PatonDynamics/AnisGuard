"""The same readback contract over Python and PowerShell HTTP."""

import json
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

import server as srv
from anisguard.core import workflow_profiles
from anisguard.platform import settings_state
from tests import test_deployment_http as http_fixtures

backend = http_fixtures.backend
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings_backend(backend, monkeypatch):
    _, _, _, runtime, _, _ = backend
    for name in ("scripts/settings_state.ps1", "scripts/deployment_transaction.ps1"):
        path = runtime / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, path)
    for path in ROOT.glob("*_contract.json"):
        shutil.copy2(path, runtime / path.name)
    monkeypatch.setattr(srv, "_exe_dir", lambda: str(runtime))
    return backend


def request(backend, project):
    _, url, _, _, _, _ = backend
    url += "/api/settings-state?dir=" + urllib.parse.quote(str(project))
    try:
        response = urllib.request.urlopen(url, timeout=15)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.load(response)


def test_two_workspace_readback_and_save_reopen(settings_backend):
    _, _, _, _, project, state = settings_backend
    config = state / "config.json"
    config.write_text('{"workflow":{"depth":70},"slider-context":"50"}')
    values = settings_state.saved_values(
        json.loads(config.read_text()),
        str(ROOT),
        workflow_profiles.load_workflow_contract(),
    )
    shield = project / ".agents/shield_config.json"
    shield.write_text(json.dumps(values))
    before = {config: config.read_bytes(), shield: shield.read_bytes()}
    status, result = request(settings_backend, project)
    assert status == 200, result
    assert all(r["comparison"] == "matches" for r in result["rows"]), result
    assert result["read_only"] and not result["client_loaded"]
    assert result["restart_required"] is None
    second = project.parent / "other"
    (second / ".agents").mkdir(parents=True)
    (second / ".agents/shield_config.json").write_text('{"workflow_depth":30}')
    other = request(settings_backend, second)[1]
    assert other["repo_scope"] == str(second)
    assert other["rows"][0]["comparison"] == "differs"
    assert request(settings_backend, project)[1]["rows"] == result["rows"]
    assert {p: p.read_bytes() for p in before} == before
    config.write_text('{"workflow":{"depth":30},"slider-context":"20"}')
    changed = request(settings_backend, project)[1]
    assert changed["rows"][0]["saved"] == 30 and changed["rows"][0]["applied"] == 70
    assert changed["rows"][0]["comparison"] == "differs"


def test_invalid_config_is_explicit_not_defaulted(settings_backend):
    _, _, _, _, project, state = settings_backend
    (state / "config.json").write_text('{"a":1,"a":2}')
    status, result = request(settings_backend, project)
    assert status == 200, result
    assert result["saved"]["state"] == "unreadable"
    assert all(r["comparison"] == "unknown" for r in result["rows"])
    assert not result["running"]["workers"]


def test_mcp_disk_binding_is_separate_from_client_proof(settings_backend):
    platform, _, _, runtime, project, _ = settings_backend
    (project / ".agents/shield_config.json").write_text('{"hela_process_mode":"off"}')
    path = project / ".agents/mcp_config.json"
    path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "anisguard-memory": {
                        "args": ["mcp"],
                        "command": str(
                            runtime
                            / (
                                "gem-core.exe"
                                if platform == "powershell"
                                else "gem-core"
                            )
                        ),
                        "cwd": str(project),
                        "env": {
                            "ANISGUARD_REPO_ROOT": str(project),
                            "ANISGUARD_HELA_MODE": "off",
                        },
                    }
                }
            }
        )
    )
    result = request(settings_backend, project)[1]
    assert result["bindings"][0]["state"] == "scope_path_mode_match", result
    assert not result["client_loaded"] and not result["protocol_verified"]
    data = json.loads(path.read_text())
    data["mcpServers"]["anisguard-memory"]["env"]["ANISGUARD_REPO_ROOT"] = str(
        project.parent / "foreign"
    )
    path.write_text(json.dumps(data))
    result = request(settings_backend, project)[1]
    assert result["bindings"][0]["state"] == "differs_or_incomplete"


def test_generated_codex_startup_readback(settings_backend):
    platform, _, _, runtime, project, _ = settings_backend
    (project / ".agents/shield_config.json").write_text(
        '{"hela_process_mode":"read_only"}'
    )
    from anisguard.platform import runtime_resolver

    target = project / ".codex/config.toml"
    target.parent.mkdir()
    target.write_text(
        runtime_resolver._codex_block(
            project,
            str(runtime / ("gem-core.exe" if platform == "powershell" else "gem-core")),
            None,
            "read_only",
        )
    )
    status, result = request(settings_backend, project)
    assert status == 200, result
    binding = result["bindings"][1]
    assert binding["state"] == "scope_path_mode_match", binding
    assert binding["hela_mode"] == "read_only"
    assert not result["client_loaded"]
