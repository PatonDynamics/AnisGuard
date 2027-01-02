"""Both live HTTP backends, real staged renderers and isolated user roots."""

import json
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import server as srv
from tests import test_deployment_http as http_fixtures
from tests.test_scheduler_transaction import FakeTransport

backend = http_fixtures.backend

ROOT = Path(__file__).resolve().parents[1]
COMMAND_BUILDER = srv._deployment_command


@pytest.fixture
def transaction_backend(backend, monkeypatch):
    platform, _, _, runtime, _, _ = backend
    from anisguard.paths import resolve_runtime_script

    for name in (
        "anisguard/__init__.py",
        "anisguard/paths.py",
        "anisguard/core/__init__.py",
        "anisguard/platform/__init__.py",
        "Deploy-Shield.sh",
        "Deploy-Shield.ps1",
        "anisguard/platform/deployment_transaction.py",
        "anisguard/core/workflow_profiles.py",
        "agent_launch.py",
        "anisguard/core/global_context.py",
        "scripts/deployment_transaction.ps1",
        "scripts/compress_memory.py",
        "anisguard/platform/scheduler_transaction.py",
        "working_set.py",
        "anisguard/core/storage_layout.py",
        "scripts/scheduler_transaction.ps1",
        "scripts/librarian.py",
    ):
        dest = runtime / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(resolve_runtime_script(ROOT, name), dest)
    for path in ROOT.glob("*_contract.json"):
        shutil.copy2(path, runtime / path.name)
    binary = runtime / ("gem-core.exe" if platform == "powershell" else "gem-core")
    binary.write_text("#!/bin/sh\necho Complete\n")
    binary.chmod(0o755)
    if platform == "python":
        monkeypatch.setattr(srv, "_deployment_command", COMMAND_BUILDER)
        monkeypatch.setattr(srv, "_base_dir", lambda: str(runtime))
        transport = FakeTransport(Path(srv.user_home()))
        monkeypatch.setattr(
            srv.ShieldProHandler, "_scheduler_transport", lambda self: transport
        )
    return backend


def request(backend, action, **values):
    _, url, token, _, project, _ = backend
    payload = {
        "dir": str(project.parent),
        "repos": [str(project)],
        "action": action,
        **values,
    }
    req = urllib.request.Request(
        url + "/api/deployment-plan",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-AnisGuard-Token": token},
        method="POST",
    )
    try:
        response = urllib.request.urlopen(req, timeout=90)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        text = response.read().decode()
        result = json.loads(text.rsplit("[DEPLOYMENT_RESULT] ", 1)[-1])
        return response.status, result


def snapshot(project):
    return {
        str(p.relative_to(project)): p.read_bytes()
        for p in project.rglob("*")
        if p.is_file()
    }


def test_real_http_preview_apply_and_reverse(transaction_backend):
    _, _, _, runtime, project, _ = transaction_backend
    before = snapshot(project)
    status, preview = request(transaction_backend, "preview")
    assert status == 200, preview
    assert preview["success"]
    assert snapshot(project) == before
    assert not (runtime / "scheduler-calls").exists()
    status, applied = request(
        transaction_backend,
        "apply",
        preview_id=preview["preview_id"],
        scheduler_review_token=preview.get("scheduler_review_token"),
    )
    assert status == 200, applied
    assert applied["success"], applied
    assert applied["files_applied"]
    assert applied["running_client_verified"] is False
    assert not applied.get("scheduler_applied")
    assert not (runtime / "scheduler-calls").exists()
    status, reverse = request(
        transaction_backend, "reverse-preview", receipt_dir=applied["receipt_dir"]
    )
    assert status == 200, reverse
    status, restored = request(
        transaction_backend,
        "reverse",
        receipt_dir=applied["receipt_dir"],
        preview_id=reverse["preview_id"],
    )
    assert status == 200 and restored["reversed"], restored
    assert snapshot(project) == before


def test_http_stale_preview_is_refused_before_scheduler_or_project_write(
    transaction_backend,
):
    _, _, _, runtime, project, state = transaction_backend
    status, preview = request(transaction_backend, "preview")
    assert status == 200, preview
    before = snapshot(project)
    config = json.loads((state / "config.json").read_text())
    config["slider-context"] = 35
    (state / "config.json").write_text(json.dumps(config))
    status, result = request(
        transaction_backend,
        "apply",
        preview_id=preview["preview_id"],
        scheduler_review_token=preview.get("scheduler_review_token"),
    )
    assert status == 409, result
    assert not result["success"]
    assert snapshot(project) == before
    assert not (runtime / "scheduler-calls").exists()


@pytest.mark.parametrize("invalid", ("duplicate_json", "markers", "symlink"))
def test_http_ambiguous_or_linked_input_is_preserved(transaction_backend, invalid):
    _, _, _, runtime, project, _ = transaction_backend
    if invalid == "duplicate_json":
        (project / ".agents/mcp_config.json").write_text(
            '{"mcpServers":{},"mcpServers":{"owner":{}}}'
        )
    elif invalid == "markers":
        (project / "AGENTS.md").write_text("Owner content\n<!-- ANISGUARD:BEGIN -->\n")
    else:
        (project / "owner.md").write_text("Owner content")
        (project / "AGENTS.md").symlink_to(project / "owner.md")
    before = snapshot(project)
    status, result = request(transaction_backend, "preview")
    assert status == 409, result
    assert not result["success"]
    assert snapshot(project) == before
    assert not (runtime / "scheduler-calls").exists()
