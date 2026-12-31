"""Actual authenticated Python routes, independent of frontend preference saves."""

import json
import shutil
import urllib.error
import urllib.parse
import urllib.request

from tests import test_deployment_http as fixtures

backend = fixtures.backend


def request(backend, path, payload=None, token=True):
    _platform, url, auth, _runtime, _project, _state = backend
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-AnisGuard-Token"] = auth
    req = urllib.request.Request(url + path, data=data, headers=headers)
    try:
        response = urllib.request.urlopen(req, timeout=15)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.loads(response.read())


def refused_status(backend):
    # The fallback's existing helper transport reports refused requests as
    # conflicts; the Python handler reports validation failures as bad requests.
    return 409 if backend[0] == "powershell" else 400


def supported_backend(backend):
    if backend[0] == "powershell":
        runtime = backend[3]
        for name in (
            "anisguard/__init__.py",
            "anisguard/paths.py",
            "anisguard/core/__init__.py",
            "anisguard/platform/__init__.py",
            "anisguard/core/live_settings.py",
            "anisguard/platform/deployment_transaction.py",
            "anisguard/platform/preference_transaction.py",
            "anisguard/platform/settings_state.py",
            "anisguard/core/workflow_profiles.py",
            "anisguard/core/global_context.py",
            "anisguard/core/storage_layout.py",
            "scripts/live_settings.py",
        ):
            target = runtime / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fixtures.ROOT / name, target)
    return backend


def test_save_only_then_exact_live_apply_and_later_same_http_client(backend):
    backend = supported_backend(backend)
    _, _, _, _, project, state = backend
    shield = project / ".agents/shield_config.json"
    shield.write_text('{"workflow_depth":70,"owner_setting":17}')
    status, saved = request(
        backend, "/api/save-workflow-preference", {"workflow": {"depth": 30}}
    )
    assert status == 200 and saved["repository_applied"] is False
    assert json.loads(shield.read_text())["workflow_depth"] == 70
    status, preview = request(
        backend, "/api/live-settings/preview", {"dir": str(project), "use_saved": True}
    )
    assert status == 200 and preview["effective_after"]["workflow_depth"] == 30
    status, applied = request(
        backend,
        "/api/live-settings/apply",
        {"dir": str(project), "preview": preview, "preview_id": preview["preview_id"]},
    )
    assert status == 200 and applied["success"]
    status, current = request(
        backend, "/api/live-settings?dir=" + urllib.parse.quote(str(project))
    )
    assert status == 200
    assert current["effective"]["values"]["workflow_depth"] == 30
    assert not current["clients"] and not current["client_accepted"]
    assert json.loads(shield.read_text())["owner_setting"] == 17
    assert json.loads((state / "config.json").read_text())["workflow"]["depth"] == 30


def test_live_route_token_preview_scope_and_invalid_control_refusal(backend):
    backend = supported_backend(backend)
    _, _, _, _, project, _ = backend
    status, _ = request(
        backend,
        "/api/live-settings/preview",
        {"dir": str(project), "patch": {"workflow_depth": 30}},
        token=False,
    )
    assert status == 403
    status, failure = request(
        backend,
        "/api/live-settings/preview",
        {"dir": str(project), "patch": {"provider_reasoning_effort": 90}},
    )
    assert status == refused_status(backend) and not failure["success"]
    assert "Not a live workspace setting: provider_reasoning_effort" in failure["error"]
    status, preview = request(
        backend,
        "/api/live-settings/preview",
        {"dir": str(project), "patch": {"workflow_depth": 30}},
    )
    assert status == 200
    other = project.parent / "foreign-project"
    other.mkdir()
    status, _ = request(
        backend,
        "/api/live-settings/apply",
        {"dir": str(other), "preview": preview, "preview_id": preview["preview_id"]},
    )
    assert status == refused_status(backend) and not (other / ".agents").exists()


def test_stale_preview_is_refused_and_ack_not_fabricated(backend):
    backend = supported_backend(backend)
    _, _, _, _, project, _ = backend
    status, preview = request(
        backend,
        "/api/live-settings/preview",
        {"dir": str(project), "patch": {"workflow_depth": 30}},
    )
    assert status == 200
    path = project / ".agents/shield_config.json"
    path.write_text('{"workflow_depth":50,"external":true}')
    changed = path.read_bytes()
    status, failure = request(
        backend,
        "/api/live-settings/apply",
        {"dir": str(project), "preview": preview, "preview_id": preview["preview_id"]},
    )
    assert status == refused_status(backend) and not failure["success"]
    assert "changed since preview" in failure["error"]
    assert path.read_bytes() == changed


def test_exact_receipt_reverse_routes_restore_one_workspace_and_refuse_drift(
    backend,
):
    backend = supported_backend(backend)
    _, _, _, _, project, _ = backend
    other = project.parent / "other-project"
    (other / ".agents").mkdir(parents=True)
    (other / ".agents/shield_config.json").write_text(
        '{"other_project":true,"workflow_depth":90}\n'
    )
    path = project / ".agents/shield_config.json"
    path.write_text('{"owner_setting":{"preserve":true},"workflow_depth":70}\n')
    before = path.read_bytes()
    other_path = other / ".agents/shield_config.json"
    other_before = other_path.read_bytes()

    status, applied_preview = request(
        backend,
        "/api/live-settings/preview",
        {"dir": str(project), "patch": {"workflow_depth": 30}},
    )
    assert status == 200
    status, applied = request(
        backend,
        "/api/live-settings/apply",
        {
            "dir": str(project),
            "preview": applied_preview,
            "preview_id": applied_preview["preview_id"],
        },
    )
    assert status == 200 and applied["receipt_id"]
    status, report = request(
        backend, "/api/live-settings?dir=" + urllib.parse.quote(str(project))
    )
    assert status == 200
    assert applied["receipt_id"] in report["recovery_receipts"]["receipt_ids"]

    status, reverse_preview = request(
        backend,
        "/api/live-settings/reverse-preview",
        {"dir": str(project), "receipt_id": applied["receipt_id"]},
    )
    assert status == 200 and reverse_preview["paths"] == [str(path)]
    status, reversed_result = request(
        backend,
        "/api/live-settings/reverse",
        {
            "dir": str(project),
            "preview": reverse_preview,
            "preview_id": reverse_preview["preview_id"],
        },
    )
    assert status == 200 and reversed_result["reversed"] is True
    assert path.read_bytes() == before
    assert other_path.read_bytes() == other_before

    status, again = request(
        backend,
        "/api/live-settings/preview",
        {"dir": str(project), "patch": {"workflow_depth": 50}},
    )
    assert status == 200
    status, second = request(
        backend,
        "/api/live-settings/apply",
        {"dir": str(project), "preview": again, "preview_id": again["preview_id"]},
    )
    assert status == 200
    status, second_reverse = request(
        backend,
        "/api/live-settings/reverse-preview",
        {"dir": str(project), "receipt_id": second["receipt_id"]},
    )
    assert status == 200
    path.write_text('{"workflow_depth":50,"external_change":true}')
    drifted = path.read_bytes()
    status, failure = request(
        backend,
        "/api/live-settings/reverse",
        {
            "dir": str(project),
            "preview": second_reverse,
            "preview_id": second_reverse["preview_id"],
        },
    )
    assert status == refused_status(backend) and failure["success"] is False
    assert "Changed after apply" in failure["error"]
    assert path.read_bytes() == drifted
