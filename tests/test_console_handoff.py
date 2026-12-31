"""Exact-project settings and read-only protection checks through real HTTP."""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

# Keep the repository root ahead of scripts/ so scripts/liaison_station.py
# never shadows the root liaison_station module during full-suite collection.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) in sys.path:
    sys.path.remove(str(ROOT))
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from anisguard.controller.context_controller_config import (  # noqa: E402
    ConfigurationScopes,
)
from anisguard.liaison import liaison_station  # noqa: E402
from tests.test_server import live_server  # noqa: F401,E402


@pytest.fixture
def console_request(live_server):  # noqa: F811
    def request(path, query=None, body=None, *, token=True, host=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-AnisGuard-Token"] = server.API_TOKEN
        if host:
            headers["Host"] = host
        request = urllib.request.Request(
            live_server + path + ("?" + urllib.parse.urlencode(query) if query else ""),
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
        )
        try:
            response = urllib.request.urlopen(request, timeout=6)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    return request


def test_packet_format_uses_exact_review_and_repeat_receipt(console_request, tmp_path):
    route = "/api/controller-packet-profile"
    project = tmp_path / "project"
    project.mkdir()
    query = {"dir": str(project), "profile": "token_saver"}
    assert console_request(route, query, token=False)[0] == 403
    assert console_request(route, query, host="foreign.example")[0] == 403
    code, result = console_request(route, query)
    assert code == 200 and result["profile"] == "standard"
    assert list(project.iterdir()) == []
    reviewed = {
        "repo_scope": str(project),
        "profile": "token_saver",
        "preview_id": result["preview_id"],
    }
    assert console_request(route, body={**reviewed, "preview_id": "0" * 64})[0] == 409
    status, recorded = console_request(route, body=reviewed)
    assert status == 200
    assert console_request(route, body=reviewed) == (200, recorded)
    scopes = ConfigurationScopes(project)
    assert (
        scopes.open("fixture")["effective_configuration"]["packet_profile"]
        == "token_saver"
    )

    _, latest = console_request(route, {**query, "profile": "standard"})
    newer = scopes.preview_repository({"task_guidance": "context"})
    scopes.apply_repository(newer, newer["preview_id"])
    stale = {**reviewed, "profile": "standard", "preview_id": latest["preview_id"]}
    assert console_request(route, body=stale)[0] == 409
    assert (
        scopes.open("fixture")["effective_configuration"]["task_guidance"] == "context"
    )


def test_packet_format_reports_malformed_owned_state(console_request, tmp_path):
    project = tmp_path / "project"
    controls = project / ".agents/experimental-controller/controls"
    controls.mkdir(parents=True)
    for text in ("null", "[]", "{}"):
        target = controls / "current.json"
        target.write_text(text)
        status, result = console_request(
            "/api/controller-packet-profile", {"dir": str(project)}
        )
        assert status == 400 and result["success"] is False
        assert target.read_text() == text


@pytest.mark.parametrize("route", ["/api/shield-check", "/api/protection-shields"])
def test_shield_report_is_exact_read_only_and_token_guarded(
    console_request, tmp_path, route
):
    project = tmp_path / "project"
    project.mkdir()
    (project / "server.py").write_text("import json\n")
    alias = tmp_path / "alias"
    alias.symlink_to(project, target_is_directory=True)
    assert console_request(route, {"dir": str(alias)})[0] == 400
    assert console_request(route, {"dir": str(project)}, token=False)[0] == 403
    assert (
        console_request(route, {"dir": str(project)}, host="foreign.example")[0] == 403
    )
    assert console_request(route, body={})[0] == 405
    code, feed = console_request(route, {"dir": str(project)})
    assert code == 200 and feed["repo_scope"] == str(project)
    assert feed["read_only"] and len(feed["shields"]) == 6
    assert set(feed["source_sha256"]) == {"server.py"}
    assert sorted(p.name for p in project.iterdir()) == ["server.py"]


def test_companion_reports_only_scoped_working_station_rows(
    console_request, tmp_path, monkeypatch
):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("DISPLAY", ":fixture")
    monkeypatch.setattr(
        liaison_station,
        "inspect",
        lambda root: {
            "repo_scope": str(root),
            "worker_active": True,
            "events": [],
            "objectives": [
                {
                    "objective_id": "ongoing",
                    "state": "working",
                    "workers": [
                        {
                            "execution_provider": "codex",
                            "state": "running",
                            "model": "fixture",
                            "task_id": "task",
                            "request_id": "request",
                        }
                    ],
                },
                {"objective_id": "closed", "state": "completed", "workers": []},
            ],
        },
    )
    status, body = console_request("/api/mini-companion", {"dir": str(project)})
    assert status == 200 and body["repo_scope"] == str(project)
    assert body["liaison"]["working_objective_count"] == 1
    assert body["liaison"]["workers"] == [
        {
            "objective": "ongoing",
            "provider": "codex",
            "state": "running",
            "circuit_audit_ready": False,
        }
    ]
    assert body["liaison"]["native_view_available"] is True


def test_companion_prioritizes_actionable_rows_before_the_display_limit(
    console_request, tmp_path, monkeypatch
):
    project = tmp_path / "project"
    project.mkdir()

    def worker(provider, state, **flags):
        return {"execution_provider": provider, "state": state, **flags}

    monkeypatch.setattr(
        liaison_station,
        "inspect",
        lambda root: {
            "repo_scope": str(root),
            "worker_active": True,
            "events": [],
            "objectives": [
                {
                    "objective_id": "ongoing",
                    "state": "working",
                    "workers": [
                        worker("codex", "running"),
                        worker("antigravity", "pending"),
                        worker("peerworkstation", "pending"),
                    ],
                },
                {
                    "objective_id": "interrupted",
                    "state": "needs-reconciliation",
                    "workers": [worker("peerworkstation", "pending")],
                },
                {
                    "objective_id": "approval",
                    "state": "awaiting-approval",
                    "workers": [worker("codex", "pending", approval_pending=True)],
                },
                {
                    "objective_id": "review",
                    "state": "awaiting-review",
                    "workers": [
                        worker("antigravity", "completed", review_pending=True)
                    ],
                },
            ],
        },
    )
    status, body = console_request("/api/mini-companion", {"dir": str(project)})
    assert status == 200 and body["repo_scope"] == str(project)
    assert body["liaison"]["working_objective_count"] == 1
    workers = body["liaison"]["workers"]
    assert len(workers) == 3
    assert {row["objective"]: row for row in workers} == {
        "interrupted": {
            "objective": "interrupted",
            "provider": "peerworkstation",
            "state": "pending",
            "circuit_audit_ready": False,
            "recovery_required": True,
        },
        "approval": {
            "objective": "approval",
            "provider": "codex",
            "state": "pending",
            "circuit_audit_ready": False,
            "approval_pending": True,
        },
        "review": {
            "objective": "review",
            "provider": "antigravity",
            "state": "completed",
            "circuit_audit_ready": False,
            "review_pending": True,
        },
    }


def test_companion_keeps_interrupted_worker_after_full_station_snapshot(
    console_request, tmp_path, monkeypatch
):
    routine = [
        {
            "objective_id": f"routine-{index}",
            "state": "working",
            "workers": [{"execution_provider": "codex", "state": "pending"}],
        }
        for index in range(24)
    ]
    interrupted = {
        "objective_id": "interrupted",
        "state": "needs-reconciliation",
        "workers": [{"execution_provider": "peerworkstation", "state": "pending"}],
    }
    monkeypatch.setattr(
        liaison_station,
        "inspect",
        lambda root: {
            "repo_scope": str(root),
            "worker_active": True,
            "events": [],
            "objectives": [*routine, interrupted],
        },
    )

    status, body = console_request("/api/mini-companion", {"dir": str(tmp_path)})
    assert status == 200 and body["repo_scope"] == str(tmp_path)
    assert body["liaison"]["working_objective_count"] == 24
    assert body["liaison"]["workers"] == [
        {
            "objective": "interrupted",
            "provider": "peerworkstation",
            "state": "pending",
            "circuit_audit_ready": False,
            "recovery_required": True,
        },
        {
            "objective": "routine-0",
            "provider": "codex",
            "state": "pending",
            "circuit_audit_ready": False,
        },
        {
            "objective": "routine-1",
            "provider": "codex",
            "state": "pending",
            "circuit_audit_ready": False,
        },
    ]


def test_controller_receipt_retry_cannot_reapply_after_a_change(tmp_path, monkeypatch):
    settings = ConfigurationScopes(tmp_path)
    standard = settings.preview_repository({"packet_profile": "standard"})
    settings.apply_repository(standard, standard["preview_id"])
    saver = settings.preview_repository({"packet_profile": "token_saver"})
    settings.apply_repository(saver, saver["preview_id"])
    other = ConfigurationScopes(tmp_path)
    original = settings.apply_repository

    def change_before_receipt_check(preview, acknowledgement, **kwargs):
        alternative = other.preview_repository({"packet_profile": "standard"})
        other.apply_repository(alternative, alternative["preview_id"])
        return original(preview, acknowledgement, **kwargs)

    monkeypatch.setattr(settings, "apply_repository", change_before_receipt_check)
    with pytest.raises(ValueError, match="drift"):
        settings.resume_repository(
            saver["preview_id"], {"packet_profile": "token_saver"}
        )
    assert (
        other.open("fixture")["effective_configuration"]["packet_profile"] == "standard"
    )
