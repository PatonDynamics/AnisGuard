"""Explicit live editor review uses isolated profiles and the real controller."""

import json
import threading
import time
import urllib.error
import urllib.request

import pytest

import server


@pytest.fixture
def backend(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    profile = home / ".config/Code/User/settings.json"
    profile.parent.mkdir(parents=True)
    profile.write_text('{"owner": "preserve"}\n')
    state = home / ".anisguard"
    state.mkdir()
    config = state / "config.json"
    config.write_text(json.dumps({"cb-liveenforce": True, "cb-telemetry": True}))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    monkeypatch.setattr(server, "get_all_settings_paths", lambda: [str(profile)])
    httpd = server.ForkingHTTPServer(("127.0.0.1", 0), server.ShieldProHandler)
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        yield httpd, profile, config
    finally:
        httpd.shutdown()
        httpd.server_close()
        worker.join(5)


def post(backend, action, *, token=server.API_TOKEN, path="/api/editor-live", **fields):
    httpd, *_ = backend
    req = urllib.request.Request(
        f"http://127.0.0.1:{httpd.server_address[1]}{path}",
        json.dumps(
            fields if path == "/api/save-config" else {"action": action, **fields}
        ).encode(),
        {"X-AnisGuard-Token": token, "Content-Type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(req, timeout=10)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.load(response)


def apply(backend, plan):
    return post(
        backend,
        "apply",
        preview_id=plan["preview_id"],
        review_token=plan["review_token"],
    )


def test_review_start_save_stays_store_only_stop_and_shutdown(backend):
    httpd, profile, config = backend
    before = profile.read_bytes()
    status, plan = post(backend, "preview")
    assert status == 200, plan
    assert plan["profiles"][0]["path"] == str(profile)
    assert plan["enabled"] is True and plan["valid_for_seconds"] == 600
    assert httpd.editor_live_status()["state"] == "stopped"
    assert httpd.editor_live_status()["saved_enabled"] is True
    assert httpd.editor_live_status()["review_required_before_start"] is True
    assert profile.read_bytes() == before
    status, result = apply(backend, plan)
    assert status == 200 and result["state"] == "running", result
    assert result["editor_files_written"] is False
    assert profile.read_bytes() == before
    active_policy = result["applied_policy"]
    assert result["restart_policy"] == "fresh_review_after_backend_restart"
    assert result["review_required_before_start"] is False
    status, saved = post(
        backend,
        "",
        path="/api/save-config",
        **{
            "cb-liveenforce": False,
            "cb-telemetry": False,
        },
    )
    assert status == 200, saved
    assert json.loads(config.read_text())["cb-liveenforce"] is False
    assert httpd.editor_live_status()["applied_policy"] == active_policy
    assert httpd.editor_live_status()["state"] == "running"
    assert httpd.editor_live_status()["saved_enabled"] is False
    status, stopped = post(backend, "stop")
    assert status == 200 and stopped["state"] in ("stopping", "stopped")
    assert not stopped["editor_files_written"]
    httpd.editor_worker.join(3)
    assert httpd.editor_live_status()["state"] == "stopped"
    assert httpd.editor_live_status()["review_required_before_start"] is True
    assert profile.read_bytes() == before


def test_stop_and_backend_restart_require_new_review_of_current_policy(
    backend, monkeypatch
):
    old_httpd, profile, config = backend
    before = profile.read_bytes()
    _, old_plan = post(backend, "preview")
    assert apply(backend, old_plan)[0] == 200
    # Saving a changed ON choice does not replace the reviewed running policy.
    status, _ = post(
        backend,
        "",
        path="/api/save-config",
        **{"cb-liveenforce": True, "cb-watchers": False},
    )
    assert status == 200
    assert old_httpd.editor_live_status()["applied_policy"]["cb-watchers"] is True
    assert post(backend, "stop")[0] == 200
    old_httpd.editor_worker.join(3)
    saved_before = config.read_bytes()
    created = threading.Event()
    controllers = []
    server_type = server.ForkingHTTPServer

    def isolated_controller(_address, handler):
        httpd = server_type(("127.0.0.1", 0), handler)
        controllers.append(httpd)
        created.set()
        return httpd

    monkeypatch.setattr(server, "ForkingHTTPServer", isolated_controller)
    monkeypatch.setattr(server, "_run_update_check_in_background", lambda: None)
    process = threading.Thread(target=server.run_server, kwargs={"port": 12345})
    process.start()
    assert created.wait(3), "Disposable backend did not bind"
    httpd = controllers[0]
    restarted = httpd, profile, config
    try:
        status, observed = post(restarted, "inspect")
        assert status == 200
        assert observed["state"] == "stopped"
        assert httpd.editor_worker is None
        assert observed["saved_enabled"] is True
        assert observed["saved_policy_state"] == "valid"
        assert observed["review_required_before_start"] is True
        assert observed["startup_refusal"] == "fresh_review_required_after_restart"
        assert observed["applied_policy"] is None
        assert observed["last_attempt"] is None
        assert profile.read_bytes() == before
        assert config.read_bytes() == saved_before
        # Reviews belong to the old backend and cannot cross its process lifetime.
        assert apply(restarted, old_plan)[0] == 409
        assert httpd.editor_worker is None
        _, plan = post(restarted, "preview")
        status, started = apply(restarted, plan)
        assert status == 200 and started["state"] == "running", started
        assert started["applied_policy"]["cb-watchers"] is False
        assert started["startup_refusal"] is None
        assert started["review_required_before_start"] is False
        assert apply(restarted, plan)[0] == 409
        assert profile.read_bytes() == before
        assert config.read_bytes() == saved_before
        assert post(restarted, "stop")[0] == 200
    finally:
        httpd.shutdown()
        process.join(5)
        assert not process.is_alive()


@pytest.mark.parametrize(
    "drift", ["profile", "saved_policy", "expired", "missing_token", "worker"]
)
def test_changed_or_missing_review_refused_without_editor_write(backend, drift):
    httpd, profile, config = backend
    _, plan = post(backend, "preview")
    if drift == "profile":
        profile.write_text('{"owner":"new"}')
    elif drift == "saved_policy":
        config.write_text(json.dumps({"cb-liveenforce": True, "cb-telemetry": False}))
    elif drift == "expired":
        httpd.scheduler_reviews[plan["review_token"]]["expires"] = 0
    elif drift == "missing_token":
        plan["review_token"] = None
    else:
        httpd.start_editor_live_enforcement(plan["policy"], [str(profile)])
    before = profile.read_bytes()
    status, result = apply(backend, plan)
    assert status == 409, result
    assert not result["success"]
    assert profile.read_bytes() == before
    if drift != "worker":
        assert httpd.editor_live_status()["state"] == "stopped"


def test_endpoint_authenticated_unknown_actions_and_stop_with_broken_preferences(
    backend,
):
    _, profile, config = backend
    before = profile.read_bytes()
    assert post(backend, "stop", token="wrong")[0] == 403
    assert post(backend, "invented")[0] == 409
    config.write_text('{"cb-liveenforce": "broken"}')
    assert post(backend, "preview")[0] == 409
    status, stopped = post(backend, "stop")
    assert status == 200
    assert stopped["saved_enabled"] is None
    assert stopped["saved_policy_state"] == "invalid"
    assert profile.read_bytes() == before


@pytest.mark.parametrize("outcome", ["failed", "exception", "already_applied"])
def test_worker_last_attempt_is_observed_separately_from_running_state(
    backend, monkeypatch, outcome
):
    httpd, profile, _ = backend
    before = profile.read_bytes()

    def observed_apply(**_kwargs):
        if outcome == "exception":
            raise OSError("observed profile refusal")
        return {
            "success": outcome == "already_applied",
            "outcome": outcome,
            "optimized_paths": [],
            "unchanged_paths": [str(profile)] if outcome == "already_applied" else [],
            "failures": []
            if outcome == "already_applied"
            else [{"error": "observed profile refusal", "settings_path": str(profile)}],
            "recovery_receipt_ids": []
            if outcome == "already_applied"
            else ["pending-1"],
        }

    monkeypatch.setattr(server, "optimize_settings_headless", observed_apply)
    _, plan = post(backend, "preview")
    status, started = apply(backend, plan)
    assert status == 200 and started["last_attempt"] is None
    owner_edit = b'{"owner":"keep this later edit"}\n'
    profile.write_bytes(owner_edit)
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        status, observed = post(backend, "inspect")
        if observed["last_attempt"] is not None:
            break
        time.sleep(0.02)
    else:
        pytest.fail("Changed profile was not observed by the running keeper")
    assert status == 200 and observed["state"] == "running"
    attempt = observed["last_attempt"]
    assert attempt["success"] is (outcome == "already_applied")
    assert attempt["outcome"] == ("failed" if outcome == "exception" else outcome)
    assert attempt["observed_at"].endswith("Z")
    assert attempt["changed_count"] == 0
    assert attempt["unchanged_count"] == int(outcome == "already_applied")
    if outcome != "already_applied":
        assert attempt["error"] == "observed profile refusal"
    assert observed["client_acceptance"] == "unverified"
    assert profile.read_bytes() == owner_edit and owner_edit != before
    # A caller cannot corrupt the next observation or the retained receipt IDs.
    attempt["recovery_receipt_ids"].append("foreign")
    _, repeated = post(backend, "inspect")
    assert "foreign" not in repeated["last_attempt"]["recovery_receipt_ids"]
    _, stopped = post(backend, "stop")
    httpd.editor_worker.join(3)
    assert httpd.editor_live_status()["state"] == "stopped"
    assert httpd.editor_live_status()["last_attempt"] == stopped["last_attempt"]
