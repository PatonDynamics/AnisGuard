from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

import server
from anisguard.controller.context_controller_config import ConfigurationScopes
from anisguard.core import task_guidance


@pytest.fixture
def task_guidance_http(tmp_path, monkeypatch):
    repo = tmp_path / "workspace"
    repo.mkdir()
    monkeypatch.setattr(server, "BASE_DIR", str(repo))
    httpd = server.ForkingHTTPServer(("127.0.0.1", 0), server.ShieldProHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}", repo
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)


def request(base, path="/api/task-guidance", *, body=None, method=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {}
    if data is not None:
        headers["Content-Type"] = "application/json"
        headers["X-AnisGuard-Token"] = server.API_TOKEN
    req = urllib.request.Request(
        base + path,
        data=data,
        headers=headers,
        method=method or ("POST" if data is not None else "GET"),
    )
    try:
        with urllib.request.urlopen(req, timeout=3) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def post(base, repo, **fields):
    return request(
        base,
        body={"repo_scope": str(repo), **fields},
    )


def test_get_is_bound_and_apply_rollback_preserve_other_profile_values(
    task_guidance_http,
):
    base, repo = task_guidance_http
    initial_status, initial_report = request(base)
    assert initial_status == 200
    assert initial_report["mode_origin"] == "built_in_default"
    seed = ConfigurationScopes(repo)
    preview = seed.preview_repository({"max_candidates": 7})
    seed.apply_repository(preview, preview["preview_id"])

    status, report = request(base)
    assert status == 200
    assert report["supported"] is True
    assert report["repo_scope"] == str(repo)
    assert report["scope"] == "repository_default"
    assert report["mode"] == "linear"
    assert report["mode_origin"] == "saved"
    assert report["active_client_loaded"] == "unverified"
    assert {item["id"] for item in report["modes"]} == {
        "off",
        "context",
        "linear",
    }

    status, preview = post(base, repo, op="preview", mode="context")
    assert status == 200
    assert preview["preview_id"] == preview["acknowledgement"]
    assert preview["changes"] == [
        {"key": "task_guidance", "before": "linear", "after": "context"}
    ]
    status, applied = post(
        base,
        repo,
        op="apply",
        mode="context",
        preview_id=preview["preview_id"],
        acknowledgement=preview["acknowledgement"],
    )
    assert status == 200
    assert applied["mode"] == "context"
    assert applied["receipt"]["receipt_id"] == applied["receipt_id"]
    assert ConfigurationScopes(repo).repository["max_candidates"] == 7

    status, rolled_back = post(base, repo, op="rollback", receipt=applied["receipt"])
    assert status == 200
    assert rolled_back["mode"] == "linear"
    assert ConfigurationScopes(repo).repository["max_candidates"] == 7


def test_rejects_foreign_or_symlink_scope_without_writing(task_guidance_http, tmp_path):
    base, repo = task_guidance_http
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    link = tmp_path / "workspace-link"
    link.symlink_to(repo, target_is_directory=True)

    for scope in (str(foreign), str(link)):
        status, response = request(
            base,
            body={"repo_scope": scope, "op": "preview", "mode": "off"},
        )
        assert status == 400
        assert "application repository" in response["error"]
    status, missing = request(
        base,
        body={"op": "preview", "mode": "off"},
    )
    assert status == 400
    assert "scope" in missing["error"].lower()
    assert "required" in missing["error"].lower()
    assert not (repo / ".agents").exists()


def test_stale_preview_and_drifted_rollback_are_refused(task_guidance_http):
    base, repo = task_guidance_http
    _, first = post(base, repo, op="preview", mode="context")
    _, second = post(base, repo, op="preview", mode="off")
    status, applied_second = post(
        base,
        repo,
        op="apply",
        mode="off",
        preview_id=second["preview_id"],
        acknowledgement=second["acknowledgement"],
    )
    assert status == 200
    status, stale = post(
        base,
        repo,
        op="apply",
        mode="context",
        preview_id=first["preview_id"],
        acknowledgement=first["acknowledgement"],
    )
    assert status == 409
    assert "changed" in stale["error"].lower()

    _, next_preview = post(base, repo, op="preview", mode="linear")
    _, applied_first = post(
        base,
        repo,
        op="apply",
        mode="linear",
        preview_id=next_preview["preview_id"],
        acknowledgement=next_preview["acknowledgement"],
    )
    status, drifted = post(
        base,
        repo,
        op="rollback",
        receipt=applied_second["receipt"],
    )
    assert status == 409
    assert "drift" in drifted["error"].lower()
    assert ConfigurationScopes(repo).repository["task_guidance"] == "linear"
    assert applied_first["mode"] == "linear"


def test_preview_apply_survives_server_restart(tmp_path, monkeypatch):
    repo = tmp_path / "workspace"
    repo.mkdir()
    monkeypatch.setattr(server, "BASE_DIR", str(repo))

    first_server = server.ForkingHTTPServer(("127.0.0.1", 0), server.ShieldProHandler)
    first_thread = threading.Thread(target=first_server.serve_forever, daemon=True)
    first_thread.start()
    first_base = f"http://127.0.0.1:{first_server.server_port}"
    status, preview = post(first_base, repo, op="preview", mode="context")
    assert status == 200
    first_server.shutdown()
    first_server.server_close()
    first_thread.join(timeout=2)

    second_server = server.ForkingHTTPServer(("127.0.0.1", 0), server.ShieldProHandler)
    second_thread = threading.Thread(target=second_server.serve_forever, daemon=True)
    second_thread.start()
    try:
        second_base = f"http://127.0.0.1:{second_server.server_port}"
        status, applied = post(
            second_base,
            repo,
            op="apply",
            mode="context",
            preview_id=preview["preview_id"],
            acknowledgement=preview["acknowledgement"],
        )
        assert status == 200
        assert applied["mode"] == "context"
    finally:
        second_server.shutdown()
        second_server.server_close()
        second_thread.join(timeout=2)


def test_bad_mode_acknowledgement_and_missing_module_are_explicit(
    task_guidance_http, monkeypatch
):
    base, repo = task_guidance_http
    status, invalid = post(base, repo, op="preview", mode="freeform")
    assert status == 400
    assert "off, context, or linear" in invalid["error"]

    status, missing_ack = post(
        base,
        repo,
        op="apply",
        mode="off",
        preview_id="0" * 64,
        acknowledgement="wrong",
    )
    assert status == 400
    assert "acknowledgement" in missing_ack["error"]

    def unavailable():
        raise RuntimeError("configuration module is not included")

    monkeypatch.setattr(task_guidance, "_load_scopes", unavailable)
    status, response = request(base)
    assert status == 501
    assert response["supported"] is False
    assert "not included" in response["reason"]
