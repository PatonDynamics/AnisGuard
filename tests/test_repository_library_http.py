"""Real HTTP tests for repository-library routing, mode gates and receipts."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

import server as srv
from anisguard.core import source_graph
from tests.http_test_support import wait_for_console_marker, wait_for_http


@pytest.fixture
def library_server(monkeypatch, tmp_path):
    user_home = tmp_path / "user-home"
    user_home.mkdir()
    monkeypatch.setenv("HOME", str(user_home))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(user_home))
    monkeypatch.delenv("ANISGUARD_STATE_DIR", raising=False)
    httpd = srv.ForkingHTTPServer(("localhost", 0), srv.ShieldProHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://localhost:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)


def _get(base, path, query=None, *, token=None):
    suffix = "?" + urllib.parse.urlencode(query) if query else ""
    headers = {} if token is None else {"X-AnisGuard-Token": token}
    request = urllib.request.Request(base + path + suffix, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, json.load(exc)


def _post(base, path, payload):
    request = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "X-AnisGuard-Token": srv.API_TOKEN,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, json.load(exc)


def _repo(tmp_path, *, repo_mode="off"):
    repo = tmp_path / "repo with spaces #1"
    (repo / ".git").mkdir(parents=True)
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents/shield_config.json").write_text(
        json.dumps(
            {"owner_value": {"keep": True}, "repository_library_mode": repo_mode}
        ),
        encoding="utf-8",
    )
    return repo


def test_library_status_and_mode_receipts_are_real_http_and_preserve_unknown_keys(
    library_server, tmp_path
):
    repo = _repo(tmp_path)
    config_path = Path(srv.user_home()) / ".anisguard/config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(json.dumps({"owner_setting": "preserve"}), encoding="utf-8")

    status_code, status = _get(
        library_server,
        "/api/repository-library",
        {"dir": str(repo)},
    )
    assert status_code == 200
    assert status["repo_scope"] == str(repo)
    assert status["effective_mode"] == "off"
    assert status["actions"]["can_configure"] is True
    assert status["actions"]["can_query"] is False

    preview_status, preview_payload = _post(
        library_server,
        "/api/repository-library/config/preview",
        {"dir": str(repo), "mode": "manual", "expected_mode": "off"},
    )
    assert preview_status == 200
    preview = preview_payload["preview"]
    assert preview["before_mode"] == "off"
    assert preview["after_mode"] == "manual"
    apply_status, applied_payload = _post(
        library_server,
        "/api/repository-library/config/apply",
        {"dir": str(repo), "preview": preview, "preview_ack": preview["preview_id"]},
    )
    assert apply_status == 200
    applied = applied_payload["result"]
    assert Path(applied["receipt_path"]).is_file()
    repo_config_path = repo / ".agents/shield_config.json"
    repo_config = json.loads(repo_config_path.read_text(encoding="utf-8"))
    assert repo_config["owner_value"] == {"keep": True}
    assert repo_config["repository_library_mode"] == "manual"

    # Repository permission cannot override an app-wide off setting.
    status_code, status = _get(
        library_server, "/api/repository-library", {"dir": str(repo)}
    )
    assert status_code == 200
    assert status["global_mode"] == "off"
    assert status["repo_mode"] == "manual"
    assert status["effective_mode"] == "off"

    # App-wide mode uses the same preview/apply/receipt contract and merges
    # unknown preferences rather than replacing the settings file.
    global_preview_status, global_preview_payload = _post(
        library_server,
        "/api/repository-library/global/preview",
        {"mode": "manual", "expected_mode": "off"},
    )
    assert global_preview_status == 200
    global_preview = global_preview_payload["preview"]
    global_apply_status, global_apply_payload = _post(
        library_server,
        "/api/repository-library/global/apply",
        {"preview": global_preview, "preview_ack": global_preview["preview_id"]},
    )
    assert global_apply_status == 200
    assert Path(global_apply_payload["result"]["receipt_path"]).is_file()
    saved_global = json.loads(config_path.read_text(encoding="utf-8"))
    assert saved_global["owner_setting"] == "preserve"
    assert saved_global["repository-library-mode"] == "manual"

    status_code, status = _get(
        library_server, "/api/repository-library", {"dir": str(repo)}
    )
    assert status_code == 200
    assert status["effective_mode"] == "manual"

    reverse_status, reverse_payload = _post(
        library_server,
        "/api/repository-library/global/reverse-preview",
        {"receipt_id": global_apply_payload["result"]["receipt_id"]},
    )
    assert reverse_status == 200
    reverse_preview = reverse_payload["preview"]
    reverse_apply_status, reverse_apply_payload = _post(
        library_server,
        "/api/repository-library/global/reverse",
        {"preview": reverse_preview, "preview_ack": reverse_preview["preview_id"]},
    )
    assert reverse_apply_status == 200
    assert reverse_apply_payload["result"]["success"] is True
    assert json.loads(config_path.read_text(encoding="utf-8")) == {
        "owner_setting": "preserve"
    }

    repo_reverse_status, repo_reverse_payload = _post(
        library_server,
        "/api/repository-library/config/reverse-preview",
        {"dir": str(repo), "receipt_id": applied["receipt_id"]},
    )
    assert repo_reverse_status == 200
    repo_reverse = repo_reverse_payload["preview"]
    repo_reverse_apply_status, _repo_reverse_result = _post(
        library_server,
        "/api/repository-library/config/reverse",
        {
            "dir": str(repo),
            "preview": repo_reverse,
            "preview_ack": repo_reverse["preview_id"],
        },
    )
    assert repo_reverse_apply_status == 200
    restored_repo = json.loads(repo_config_path.read_text(encoding="utf-8"))
    assert restored_repo["repository_library_mode"] == "off"
    assert restored_repo["owner_value"] == {"keep": True}


def test_off_mode_rejects_actual_query_route_before_library_access(
    library_server, tmp_path
):
    repo = _repo(tmp_path, repo_mode="manual")
    status, payload = _post(
        library_server,
        "/api/repository-library/query",
        {"dir": str(repo), "query": "where is the entry point?"},
    )
    assert status == 403
    assert "effective mode 'off'" in payload["error"]


def test_manual_build_query_dossier_and_usage_are_reachable_over_http(
    library_server, tmp_path
):
    repo = _repo(tmp_path, repo_mode="manual")
    (repo / "src").mkdir()
    (repo / "README.md").write_text(
        "Repository library entry point. This project starts in src/main.py and "
        "routes an explicit request through the local retrieval workflow.\n",
        encoding="utf-8",
    )
    (repo / "src/main.py").write_text(
        "def main():\n    return 'repository library request entry point'\n",
        encoding="utf-8",
    )
    state_dir = Path(srv.user_home()) / ".anisguard"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "config.json").write_text(
        json.dumps({"repository-library-mode": "manual"}), encoding="utf-8"
    )
    source_graph.analyze(str(repo), ".")

    status, preview_payload = _post(
        library_server,
        "/api/repository-library/preview",
        {"dir": str(repo)},
    )
    assert status == 200, preview_payload
    preview = preview_payload["preview"]
    status, build_payload = _post(
        library_server,
        "/api/repository-library/build",
        {"dir": str(repo), "preview": preview, "preview_ack": preview["preview_id"]},
    )
    assert status == 200, build_payload
    assert build_payload["result"]["status"] in {"applied", "no_change"}
    assert (repo / build_payload["result"]["receipt_path"]).is_file()

    status, query = _post(
        library_server,
        "/api/repository-library/query",
        {
            "dir": str(repo),
            "query": "repository library entry point request",
            "limit": 5,
        },
    )
    assert status == 200, query
    assert query["packet_id"]
    assert query["items"]
    selected = query["items"][0]["path"]

    status, dossier = _get(
        library_server,
        "/api/repository-library/dossier",
        {"dir": str(repo), "path": selected},
    )
    assert status == 200, dossier
    assert dossier["path"] == selected
    assert "sha256" in dossier

    status, usage = _post(
        library_server,
        "/api/repository-library/usage",
        {
            "dir": str(repo),
            "packet_id": query["packet_id"],
            "used_paths": [selected],
            "evidence": {
                "class": "user_reported",
                "note": "This dossier identified the request entry point.",
            },
        },
    )
    assert status == 200, usage
    assert usage["packet_id"] == query["packet_id"]
    assert usage["used_paths"][0]["path"] == selected


def test_auto_mode_builds_on_the_real_query_call_only(library_server, tmp_path):
    repo = _repo(tmp_path, repo_mode="auto")
    (repo / "README.md").write_text(
        "Automatic repository library builds happen only when this query is made.\n",
        encoding="utf-8",
    )
    state_dir = Path(srv.user_home()) / ".anisguard"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "config.json").write_text(
        json.dumps({"repository-library-mode": "auto"}), encoding="utf-8"
    )
    source_graph.analyze(str(repo), ".")
    database = repo / ".agents/library/repository.sqlite3"
    assert not database.exists()

    status, query = _post(
        library_server,
        "/api/repository-library/query",
        {"dir": str(repo), "query": "automatic repository library query"},
    )
    assert status == 200, query
    assert query["auto_build"]["status"] == "applied"
    assert database.is_file()
    assert query["packet_id"]


def test_database_restore_http_reviews_scope_and_preserves_reversal_through_auto_query(
    library_server, tmp_path
):
    from anisguard.core import repository_library as library

    repo = _repo(tmp_path, repo_mode="auto")
    (repo / "README.md").write_text(
        "Retained library recovery marker.\n", encoding="utf-8"
    )
    state_dir = Path(srv.user_home()) / ".anisguard"
    state_dir.mkdir(parents=True, exist_ok=True)
    global_config = state_dir / "config.json"
    global_config.write_text(
        json.dumps({"repository-library-mode": "auto"}), encoding="utf-8"
    )
    paths = "/api/repository-library"
    scope = {"dir": str(repo)}
    database = repo / ".agents/library/repository.sqlite3"

    def build():
        preview = library.preview_build(str(repo))
        return library.apply_build(str(repo), preview, preview["preview_id"])

    def live_hash():
        return hashlib.sha256(database.read_bytes()).hexdigest()

    first = build()
    (repo / "next.md").write_text(
        "A document added after the first build.\n", encoding="utf-8"
    )
    second = build()
    receipt_path = repo / second["receipt_path"]
    before = live_hash()

    pending_path = receipt_path.with_suffix(receipt_path.suffix + ".pending")
    pending = {**json.loads(receipt_path.read_text()), "status": "ready_to_publish"}
    pending_path.write_text(json.dumps(pending), encoding="utf-8")
    pending_path.chmod(0o600)
    receipt_path.unlink()

    status, _ = _get(library_server, paths + "/database-backups", scope)
    assert status == 403
    status, listed = _get(
        library_server, paths + "/database-backups", scope, token=srv.API_TOKEN
    )
    assert status == 200, listed
    assert listed["backups"] == []
    assert [item["receipt_id"] for item in listed["pending"]] == [second["receipt_id"]]
    status, pending_preview = _post(
        library_server,
        paths + "/database-restore/preview",
        {**scope, "receipt_id": second["receipt_id"]},
    )
    assert status == 409, pending_preview
    assert live_hash() == before

    pending_path.write_text(
        json.dumps({**pending, "status": "applied"}), encoding="utf-8"
    )
    pending_path.replace(receipt_path)
    global_config.write_text(
        json.dumps({"repository-library-mode": "off"}), encoding="utf-8"
    )
    status, off = _get(library_server, paths, scope)
    assert status == 200 and off["actions"]["can_list_database_backups"]
    assert not off["actions"]["can_restore_database"]
    status, listed = _get(
        library_server, paths + "/database-backups", scope, token=srv.API_TOKEN
    )
    assert status == 200 and listed["repo_scope"] == str(repo)
    assert [item["receipt_id"] for item in listed["backups"]] == [second["receipt_id"]]
    status, _ = _post(
        library_server,
        paths + "/database-restore/preview",
        {**scope, "receipt_id": second["receipt_id"]},
    )
    assert status == 403
    global_config.write_text(
        json.dumps({"repository-library-mode": "auto"}), encoding="utf-8"
    )

    status, reviewed = _post(
        library_server,
        paths + "/database-restore/preview",
        {**scope, "receipt_id": second["receipt_id"]},
    )
    assert status == 200, reviewed
    preview = reviewed["preview"]
    assert preview["repo_scope"] == str(repo)
    assert preview["live_sha256"] == before
    assert preview["preimage_sha256"] == first["database_sha256"]
    assert live_hash() == before
    apply_path = paths + "/database-restore/apply"
    status, bad_ack = _post(library_server, apply_path, {**scope, "preview": preview})
    assert status == 403, bad_ack
    status, mismatched_dir = _post(
        library_server,
        apply_path + "?dir=/elsewhere",
        {**scope, "preview": preview, "preview_ack": preview["preview_id"]},
    )
    assert status == 400, mismatched_dir
    foreign = tmp_path / "another repo"
    (foreign / ".agents").mkdir(parents=True)
    (foreign / ".git").mkdir()
    (foreign / ".agents/shield_config.json").write_text(
        '{"repository_library_mode":"auto"}'
    )
    status, wrong_scope = _post(
        library_server,
        apply_path,
        {"dir": str(foreign), "preview": preview, "preview_ack": preview["preview_id"]},
    )
    assert status == 403, wrong_scope
    assert "does not match this repository scope" in wrong_scope["error"]
    assert not (foreign / ".agents/library").exists()
    assert live_hash() == before

    status, applied = _post(
        library_server,
        apply_path,
        {**scope, "preview": preview, "preview_ack": preview["preview_id"]},
    )
    assert status == 200, applied
    restore = applied["result"]
    assert (repo / restore["receipt_path"]).is_file()
    assert live_hash() == first["database_sha256"]
    status, query = _post(
        library_server, paths + "/query", {**scope, "query": "recovery marker"}
    )
    assert status == 200, query
    assert query["auto_build"]["status"] == "deferred"
    assert query["auto_build"]["reason"] == "database_restore_cooldown"
    assert not query["side_effects"]["packet_lineage_persisted"]
    assert any(item["path"] == "README.md" for item in query["items"])
    assert live_hash() == first["database_sha256"]

    status, reverse = _post(
        library_server,
        paths + "/database-restore/preview",
        {**scope, "receipt_id": restore["receipt_id"]},
    )
    assert status == 200, reverse
    preview = reverse["preview"]
    assert preview["source_kind"] == "restore"
    status, reversed_result = _post(
        library_server,
        apply_path,
        {**scope, "preview": preview, "preview_ack": preview["preview_id"]},
    )
    assert status == 200, reversed_result
    assert live_hash() == before


def test_mode_apply_refuses_changed_settings_after_preview(library_server, tmp_path):
    repo = _repo(tmp_path)
    config_path = repo / ".agents/shield_config.json"
    status, payload = _post(
        library_server,
        "/api/repository-library/config/preview",
        {"dir": str(repo), "mode": "manual", "expected_mode": "off"},
    )
    assert status == 200
    preview = payload["preview"]
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["owner_value"]["keep"] = False
    config_path.write_text(json.dumps(config), encoding="utf-8")

    status, result = _post(
        library_server,
        "/api/repository-library/config/apply",
        {"dir": str(repo), "preview": preview, "preview_ack": preview["preview_id"]},
    )
    assert status == 409
    assert "changed since preview" in result["error"]
    latest = json.loads(config_path.read_text(encoding="utf-8"))
    assert latest["repository_library_mode"] == "off"
    assert latest["owner_value"]["keep"] is False


def test_default_off_noop_does_not_create_repository_settings(library_server, tmp_path):
    repo = tmp_path / "unconfigured-repo"
    repo.mkdir()
    status, preview_payload = _post(
        library_server,
        "/api/repository-library/config/preview",
        {"dir": str(repo), "mode": "off", "expected_mode": "off"},
    )
    assert status == 200
    preview = preview_payload["preview"]
    assert preview["action"] == "no_change"
    status, apply_payload = _post(
        library_server,
        "/api/repository-library/config/apply",
        {"dir": str(repo), "preview": preview, "preview_ack": preview["preview_id"]},
    )
    assert status == 200
    assert apply_payload["result"]["state"] == "no_change"
    assert not (repo / ".agents").exists()


def test_repository_library_setting_validator_rejects_unknown_mode():
    from anisguard.platform import preference_transaction, settings_state

    settings_state.validate_saved_options({"repository-library-mode": "auto"})
    with pytest.raises(
        preference_transaction.PreferenceError, match="repository-library-mode"
    ):
        settings_state.validate_saved_options({"repository-library-mode": "unattended"})


def test_non_posix_library_status_and_actions_stop_before_core_or_filesystem(
    library_server, monkeypatch, tmp_path
):
    from anisguard.core import repository_library_controls as controls

    repo = tmp_path / "repo"
    repo.mkdir()
    before = sorted(path.name for path in tmp_path.iterdir())

    def unexpected(*_args, **_kwargs):
        pytest.fail(
            "unsupported-platform handling reached POSIX library or settings code"
        )

    monkeypatch.setattr(controls, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(controls, "_core", unexpected)
    monkeypatch.setattr(controls, "_canonical_repo", unexpected)
    monkeypatch.setattr(controls, "_mode_state", unexpected)
    monkeypatch.setattr(controls, "app_config_path", unexpected)

    status = controls.inspect(str(repo))
    assert status["supported"] is False
    assert status["status"] == "unavailable"
    assert status["actions"] == {
        "can_query": False,
        "can_dossier": False,
        "can_preview_build": False,
        "can_apply_build": False,
        "can_list_database_backups": False,
        "can_restore_database": False,
        "can_configure": False,
    }
    status_code, response = _get(
        library_server,
        "/api/repository-library",
        {"dir": str(repo)},
    )
    assert status_code == 200
    assert response["supported"] is False
    assert response["status"] == "unavailable"
    assert response["actions"]["can_configure"] is False

    for action in (
        "query",
        "dossier",
        "preview_build",
        "build",
        "usage",
        "database_backups",
        "database_restore_preview",
        "database_restore_apply",
    ):
        with pytest.raises(controls.LibraryControlsError) as error:
            controls.dispatch(str(repo), action, {})
        assert error.value.http_status == 501

    mode_calls = (
        lambda: controls.mode_preview("global", "auto", "off"),
        lambda: controls.mode_apply("global", {}, ""),
        lambda: controls.mode_reverse_preview("global", "receipt"),
        lambda: controls.mode_reverse("global", {}, ""),
    )
    for call in mode_calls:
        with pytest.raises(controls.LibraryControlsError) as error:
            call()
        assert error.value.http_status == 501

    assert sorted(path.name for path in tmp_path.iterdir()) == before
    assert not (repo / ".agents").exists()


@pytest.mark.skipif(
    shutil.which("pwsh") is None,
    reason="PowerShell backend runtime is unavailable",
)
def test_powershell_backend_reports_library_unavailable_over_http(tmp_path):
    user_home = tmp_path / "user-home"
    user_home.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(
        os.environ,
        HOME=str(user_home),
        USERPROFILE=str(user_home),
        ANISGUARD_USER_HOME=str(user_home),
        ANISGUARD_STATE_DIR=str(user_home / ".anisguard"),
        ANISGUARD_PORT=str(port),
        ANISGUARD_NO_BROWSER="1",
    )
    log_path = tmp_path / "powershell-server.log"
    log = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [
            "pwsh",
            "-NoLogo",
            "-NoProfile",
            "-File",
            str(Path(__file__).resolve().parents[1] / "server.ps1"),
        ],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 120
        wait_for_console_marker(
            process,
            log_path,
            "AnisGuard Pro GUI Server started.",
            deadline=deadline,
            message="PowerShell repository-library startup marker missing",
            interval=0.2,
        )
        wait_for_http(
            process,
            f"http://localhost:{port}/",
            log_path,
            deadline=deadline,
            message="PowerShell repository-library listener did not start",
            interval=0.2,
        )
        url = f"http://localhost:{port}/api/repository-library?dir={urllib.parse.quote(str(tmp_path))}"
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                status = response.status
                payload = json.load(response)
        except urllib.error.HTTPError as exc:
            status = exc.code
            payload = json.load(exc)
        assert status == 501, payload
        assert payload["supported"] is False
        assert payload["status"] == "unavailable"
        assert payload["actions"]["can_query"] is False
        assert payload["actions"]["can_list_database_backups"] is False
        assert payload["actions"]["can_restore_database"] is False
        assert payload["actions"]["can_configure"] is False
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()
