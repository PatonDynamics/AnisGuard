"""Unsupported library actions must not change the meaning of Off."""

import json

from anisguard.controller.context_controller_library import prepare_source_scope
from anisguard.core import repository_library_controls as controls


def test_off_and_manual_need_only_readable_settings(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / ".agents").mkdir(parents=True)
    state = tmp_path / "app"
    state.mkdir()
    (state / "config.json").write_text(json.dumps({"repository-library-mode": "auto"}))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))

    def unsupported():
        raise controls.LibraryControlsError("Unsupported library platform", 501)

    monkeypatch.setattr(controls, "_require_supported_platform", unsupported)
    request = {
        "text": "Read active.py",
        "host_context": {
            "current_request": "Read active.py",
            "active_path": "active.py",
        },
    }
    for mode in ("off", "manual"):
        (root / ".agents/shield_config.json").write_text(
            json.dumps({"repository_library_mode": mode})
        )
        result = prepare_source_scope(str(root), request)
        assert result["status"] == mode
        assert result["allowed_paths"] == (None if mode == "off" else {})

    (root / "active.py").write_text("value = 1\n")
    (root / ".agents/shield_config.json").write_text(
        json.dumps({"repository_library_mode": "auto"})
    )
    result = prepare_source_scope(str(root), request)
    assert result["status"] == "unavailable"
    assert result["mode"] == "auto"
    assert result["allowed_paths"] == {}
    assert "Unsupported library platform" in result["reason"]
