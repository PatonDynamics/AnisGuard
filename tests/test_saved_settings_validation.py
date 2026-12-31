"""Real saves must not turn a textual false into an enabled feature."""

import json
import urllib.error
import urllib.request

import pytest

import server
from anisguard.platform import settings_state
from tests import test_deployment_http

backend = test_deployment_http.backend


def post(backend, values):
    _, url, token, _, _, _ = backend
    request = urllib.request.Request(
        url + "/api/save-config",
        data=json.dumps(values).encode(),
        headers={"Content-Type": "application/json", "X-AnisGuard-Token": token},
    )
    try:
        response = urllib.request.urlopen(request, timeout=15)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.load(response)


@pytest.mark.parametrize("key", settings_state.SAVED_BOOLEAN_KEYS)
def test_known_booleans_reject_text_without_rewriting(key):
    with pytest.raises(ValueError, match="true or false"):
        settings_state.validate_saved_options({key: "false"})


@pytest.mark.parametrize("value", [True, 0, 101, 20.0, "many", None])
def test_episode_retention_refuses_ambiguous_or_out_of_range(value):
    with pytest.raises(ValueError, match="Episode retention"):
        settings_state.validate_saved_options({"slider-episodes": value})


@pytest.mark.parametrize("value", [1, "2", 9, 100])
def test_episode_retention_preserves_valid_saved_values(value):
    saved = {"slider-episodes": value}
    assert settings_state.validate_saved_options(saved) == saved


def test_real_save_refuses_invalid_controls_and_preserves_mixed_settings(backend):
    _, _, _, _, project, state = backend
    config = state / "config.json"
    initial = {
        "cb-autosweep": False,
        "cb-rotate": False,
        "future-feature": {"owner-text": "false", "level": 7},
    }
    config.write_text(json.dumps(initial))
    before = config.read_bytes()
    project_before = (project / ".agents/memory/episodic_memory.md").read_bytes()
    for params in (
        {"cb-autosweep": "false"},
        {"cb-globalprompt": 1},
        {"cb-migrate": "false"},
        {"slider-episodes": "0"},
        {"slider-episodes": "1\n"},
        {"workflow": None},
    ):
        status, result = post(backend, params)
        assert status == 400, result
        assert result["success"] is False and result["error"]
        assert config.read_bytes() == before
    status, result = post(backend, {"cb-autosweep": False, "slider-episodes": "2"})
    assert status == 200, result
    assert result["side_effects"] == "preference_store_only"
    assert not result["repository_applied"] and not result["client_profile_applied"]
    saved = json.loads(config.read_bytes())
    assert saved["future-feature"] == initial["future-feature"]
    assert saved["cb-autosweep"] is False and saved["slider-episodes"] == "2"
    # A second request uses a fresh read of the saved file and merges one key.
    assert post(backend, {"cb-watchers": True})[0] == 200
    reopened = json.loads(config.read_bytes())
    assert reopened["future-feature"] == initial["future-feature"]
    assert reopened["slider-episodes"] == "2" and reopened["cb-watchers"] is True
    assert (
        project / ".agents/memory/episodic_memory.md"
    ).read_bytes() == project_before
    assert not (project / ".agents/shield_config.json").exists()


def test_invalid_existing_template_is_not_silently_repaired(backend):
    _, _, _, _, _, state = backend
    config = state / "config.json"
    config.write_text('{"cb-autosweep":"false","owner-note":"preserve me"}')
    before = config.read_bytes()
    status, result = post(backend, {"cb-watchers": True})
    assert status == 400, result
    assert not result["success"]
    assert config.read_bytes() == before


def test_direct_consumer_refuses_invalid_saved_template(tmp_path, monkeypatch):
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(tmp_path))
    config = tmp_path / "config.json"
    config.write_text('{"cb-autosweep":"false"}')
    with pytest.raises(ValueError, match="cb-autosweep"):
        server.load_config()
    with pytest.raises(ValueError, match="cb-autosweep"):
        server.update_config(lambda current: {**current, "cb-watchers": True})
    with pytest.raises(ValueError, match="cb-autosweep"):
        server._strict_deployment_config_evidence()
    assert config.read_text() == '{"cb-autosweep":"false"}'
