"""Runtime review/apply/restore through both actual HTTP backends."""

import json
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import server as srv
from tests import test_deployment_http as http_fixtures

backend = http_fixtures.backend
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def runtime_backend(backend, monkeypatch):
    platform, _, _, runtime, _, _ = backend
    for name in (
        "scripts/deployment_transaction.ps1",
        "scripts/runtime_transaction.ps1",
    ):
        target = runtime / name
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(ROOT / name, target)
    binary = runtime / ("gem-core.exe" if platform == "powershell" else "gem-core")
    binary.write_text("inert native runtime")
    binary.chmod(0o755)
    monkeypatch.setattr(srv, "_exe_dir", lambda: str(runtime))
    return backend


def request(backend, operation, **values):
    _, url, token, _, project, _ = backend
    payload = {
        "dir": str(project.parent),
        "repos": [str(project)],
        "clients": ["antigravity", "codex"],
        **values,
    }
    req = urllib.request.Request(
        url + "/api/runtime/" + operation,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-AnisGuard-Token": token},
        method="POST",
    )
    try:
        response = urllib.request.urlopen(req, timeout=20)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.load(response)


def files(project):
    return {
        str(p.relative_to(project)): p.read_bytes()
        for p in project.rglob("*")
        if p.is_file()
    }


def test_review_apply_and_restore_exact_originals(runtime_backend):
    _, _, _, _, project, _ = runtime_backend
    codex = project / ".codex/config.toml"
    codex.parent.mkdir()
    codex.write_bytes(b'# user comment\r\n[profile]\r\nname="keep"\r\n')
    mcp = project / ".agents/mcp_config.json"
    deep = {"leaf": "keep"}
    for _ in range(25):
        deep = {"nested": deep}
    mcp.write_text(
        json.dumps(
            {
                "owner": deep,
                "mcpServers": {
                    "other": {"command": "keep"},
                    "anisguard-memory": {"command": "prior"},
                },
            }
        )
    )
    before = files(project)
    status, preview = request(runtime_backend, "preview")
    assert status == 200, preview
    assert len(preview["changes"]) == 2
    assert files(project) == before
    assert request(runtime_backend, "preview")[1]["preview_id"] == preview["preview_id"]
    assert request(runtime_backend, "apply", confirm="APPLY")[0] == 409
    assert request(runtime_backend, "reverse")[0] == 409
    status, applied = request(
        runtime_backend, "apply", confirm="APPLY", preview_id=preview["preview_id"]
    )
    assert status == 200, applied
    assert applied["files_applied"] and not applied["running_client_verified"]
    assert json.loads(mcp.read_text())["owner"] == deep
    assert json.loads(mcp.read_text())["mcpServers"]["other"] == {"command": "keep"}
    receipt = applied["receipt_dir"]
    status, undo = request(runtime_backend, "reverse-preview", receipt_dir=receipt)
    assert status == 200, undo
    status, result = request(
        runtime_backend, "reverse", receipt_dir=receipt, preview_id=undo["preview_id"]
    )
    assert status == 200, result
    assert result["reversed"]
    for name, content in before.items():
        assert (project / name).read_bytes() == content
    assert request(runtime_backend, "reverse-preview", receipt_dir=receipt)[0] == 409


def test_stale_preview_and_invalid_selected_file_refuse_all_writes(runtime_backend):
    _, _, _, _, project, _ = runtime_backend
    status, preview = request(runtime_backend, "preview")
    assert status == 200, preview
    shield = project / ".agents/shield_config.json"
    shield.write_text('{"hela_process_mode":"off"}')
    before = files(project)
    assert (
        request(
            runtime_backend, "apply", confirm="APPLY", preview_id=preview["preview_id"]
        )[0]
        == 409
    )
    assert files(project) == before
    mcp = project / ".agents/mcp_config.json"
    mcp.write_text('{"mcpServers":{},"mcpServers":{}}')
    before = files(project)
    status, result = request(runtime_backend, "preview")
    assert status == 409, result
    assert files(project) == before
    assert not (project / ".codex/config.toml").exists()


def test_receipt_drift_and_payload_corruption_preserve_current_files(runtime_backend):
    _, _, _, _, project, _ = runtime_backend
    _, preview = request(runtime_backend, "preview")
    status, applied = request(
        runtime_backend, "apply", confirm="APPLY", preview_id=preview["preview_id"]
    )
    assert status == 200, applied
    receipt = Path(applied["receipt_dir"])
    target = project / ".codex/config.toml"
    original = target.read_bytes()
    target.write_bytes(original + b"\n# later owner edit\n")
    assert (
        request(runtime_backend, "reverse-preview", receipt_dir=str(receipt))[0] == 409
    )
    assert target.read_bytes().endswith(b"# later owner edit\n")
    target.write_bytes(original)
    payload = next(receipt.glob("*.after"))
    payload.write_text("corrupt")
    assert (
        request(runtime_backend, "reverse-preview", receipt_dir=str(receipt))[0] == 409
    )
    assert target.read_bytes() == original


@pytest.mark.parametrize(
    "problem", ["markers", "readonly", "symlink", "invalid-second-project"]
)
def test_unsafe_selected_set_is_preserved(runtime_backend, problem):
    _, _, _, _, project, _ = runtime_backend
    target = project / ".codex/config.toml"
    target.parent.mkdir()
    target.write_text("# owner\n")
    if problem == "markers":
        target.write_text(
            "# END ANISGUARD MANAGED MCP\n# BEGIN ANISGUARD MANAGED MCP\n"
        )
    elif problem == "readonly":
        target.chmod(0o444)
    elif problem == "symlink":
        target.unlink()
        target.symlink_to(project / "owner-outside.toml")
    elif problem == "invalid-second-project":
        other = project.parent / "second"
        (other / ".git").mkdir(parents=True)
        (other / ".agents").mkdir()
        (other / ".agents/mcp_config.json").write_text("[]")
    before = files(project)
    _, url, token, _, _, _ = runtime_backend
    payload = dict(
        dir=str(project.parent), repos=[str(project)], clients=["codex", "antigravity"]
    )
    if problem == "invalid-second-project":
        payload["repos"].append(str(other))

    def call(operation, values):
        req = urllib.request.Request(
            url + "/api/runtime/" + operation,
            data=json.dumps(values).encode(),
            headers={"Content-Type": "application/json", "X-AnisGuard-Token": token},
            method="POST",
        )
        try:
            response = urllib.request.urlopen(req, timeout=20)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            return response.status, json.load(response)

    status, preview = call("preview", payload)
    if problem == "readonly":
        assert status == 200, preview
        status, preview = call(
            "apply",
            {**payload, "confirm": "APPLY", "preview_id": preview["preview_id"]},
        )
    assert status == 409, preview
    assert files(project) == before


def test_stale_source_and_cross_operation_receipt_refused(runtime_backend):
    _, _, _, runtime, project, _ = runtime_backend
    status, preview = request(runtime_backend, "preview")
    assert status == 200, preview
    name = "gem-core.exe" if runtime_backend[0] == "powershell" else "gem-core"
    (runtime / name).write_text("changed native binary")
    before = files(project)
    assert (
        request(
            runtime_backend, "apply", confirm="APPLY", preview_id=preview["preview_id"]
        )[0]
        == 409
    )
    assert files(project) == before
    status, result = request(
        runtime_backend,
        "reverse-preview",
        receipt_dir=str(project.parent / ".anisguard-deployment-recovery/foreign"),
    )
    assert status == 409, result


def test_claude_code_connects_and_restores_through_both_servers(runtime_backend):
    _, _, _, runtime, project, _ = runtime_backend
    target = project / ".mcp.json"
    target.write_text('{"mcpServers":{"other":{"command":"keep"}}}')
    before = target.read_bytes()
    clients = ["claude"]
    status, preview = request(runtime_backend, "preview", clients=clients)
    assert status == 200, preview
    status, applied = request(
        runtime_backend,
        "apply",
        clients=clients,
        confirm="APPLY",
        preview_id=preview["preview_id"],
    )
    assert status == 200, applied
    servers = json.loads(target.read_text(encoding="utf-8-sig"))["mcpServers"]
    assert servers["other"] == {"command": "keep"}
    entry = servers["anisguard-memory"]
    assert (entry["type"], entry["args"]) == ("stdio", ["mcp"])
    assert Path(entry["command"]).parent == runtime
    assert entry["env"]["ANISGUARD_REPO_ROOT"] == str(project)
    assert entry["env"]["ANISGUARD_RUNTIME_ROOT"] == str(runtime)
    assert "claude" in entry["env"]["GEM_CORE_INDEX_PATH"]

    receipt = {"clients": clients, "receipt_dir": applied["receipt_dir"]}
    status, undo = request(runtime_backend, "reverse-preview", **receipt)
    assert status == 200, undo
    status, result = request(
        runtime_backend, "reverse", **receipt, preview_id=undo["preview_id"]
    )
    assert status == 200, result
    assert target.read_bytes() == before

    target.write_text('{"mcpServers":{"anisguard-memory":{"command":"mine"}}}')
    status, refused = request(runtime_backend, "preview", clients=clients)
    assert status == 409 and "manual review" in refused["error"]


def claude(backend, operation, **values):
    return request(backend, operation, clients=["claude"], **values)


def test_claude_connection_is_reported_and_keeps_owner_additions(runtime_backend):
    project = runtime_backend[4]
    target = project / ".mcp.json"
    status, preview = claude(runtime_backend, "preview")
    assert status == 200, preview
    # Neither backend's inert runtime can install hooks, and both must say so.
    assert preview["followups"]["claude_code_hooks"] == "memory_server_only"
    apply = {"confirm": "APPLY"}
    status, result = claude(
        runtime_backend, "apply", preview_id=preview["preview_id"], **apply
    )
    assert status == 200, result
    config = json.loads(target.read_text())
    entry = config["mcpServers"]["anisguard-memory"]
    entry["env"]["MY_SETTING"] = "keep"
    entry["timeout"] = 90000
    target.write_text(json.dumps(config))
    _, preview = claude(runtime_backend, "preview")
    status, result = claude(
        runtime_backend, "apply", preview_id=preview["preview_id"], **apply
    )
    assert status == 200, result
    entry = json.loads(target.read_text())["mcpServers"]["anisguard-memory"]
    assert entry["env"]["MY_SETTING"] == "keep" and entry["timeout"] == 90000
    assert entry["args"] == ["mcp"]


def test_a_hand_written_claude_server_is_left_for_review(runtime_backend):
    project = runtime_backend[4]
    target = project / ".mcp.json"
    env = {"ANISGUARD_REPO_ROOT": str(project), "MY_SETTING": "keep"}
    entry = {"command": "/x/gem-core", "args": ["mcp"], "env": env}
    target.write_text(json.dumps({"mcpServers": {"anisguard-memory": entry}}))
    before = target.read_bytes()
    status, result = claude(runtime_backend, "preview")
    assert status != 200 and "manual review" in result["error"]
    assert target.read_bytes() == before
