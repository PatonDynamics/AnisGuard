"""Task guidance choices are real scoped controls, never source mutations."""

from __future__ import annotations

import copy
import json
import time

import pytest

from anisguard.controller.context_controller_config import (
    ConfigurationScopes,
    validate_profile,
)
from context_controller_contract import ControllerError, validate_config


@pytest.mark.parametrize("mode", ["off", "context", "linear"])
def test_modes_are_accepted_by_both_execution_contracts(mode):
    assert validate_profile({"task_guidance": mode})["task_guidance"] == mode
    assert validate_config({"task_guidance": mode})["task_guidance"] == mode


@pytest.mark.parametrize("mode", [None, True, 0, [], {}, "inherit", "reference", "OFF"])
def test_non_modes_are_refused_before_execution(mode):
    for validator in (validate_profile, validate_config):
        with pytest.raises(ControllerError, match="task guidance"):
            validator({"task_guidance": mode})


def test_conversation_override_turn_override_and_inherit_have_distinct_lifetimes(
    tmp_path,
):
    scopes = ConfigurationScopes(tmp_path)
    first = scopes.open("editor-a")["context_handle"]
    other = scopes.open("editor-a")["context_handle"]
    pinned = scopes.open("editor-a", profile="baseline")["context_handle"]
    scopes.configure(first, "editor-a", {"task_guidance": "off", "max_bytes": 4096})
    frozen = scopes.freeze(first, "editor-a", {"task_guidance": "context"})
    assert frozen["effective_configuration"]["task_guidance"] == "context"
    assert frozen["turn_override_expires_after_request"] is True
    assert (
        scopes.freeze(first, "editor-a")["effective_configuration"]["task_guidance"]
        == "off"
    )
    assert (
        scopes.freeze(other, "editor-a")["effective_configuration"]["task_guidance"]
        == "linear"
    )
    preview = scopes.preview_repository({"task_guidance": "context"})
    scopes.apply_repository(preview, preview["preview_id"])
    assert (
        scopes.freeze(first, "editor-a")["effective_configuration"]["task_guidance"]
        == "off"
    )
    assert (
        scopes.freeze(other, "editor-a")["effective_configuration"]["task_guidance"]
        == "context"
    )
    # Pinning a research method must not secretly bypass the task preference.
    assert (
        scopes.freeze(pinned, "editor-a")["effective_configuration"]["task_guidance"]
        == "context"
    )
    inherited = scopes.configure(first, "editor-a", {"task_guidance": "inherit"})
    assert inherited["effective_configuration"]["task_guidance"] == "context"
    assert inherited["effective_configuration"]["max_bytes"] == 4096
    scopes.close(first, "editor-a")
    fresh = ConfigurationScopes(tmp_path).open("editor-a")
    assert fresh["effective_configuration"]["task_guidance"] == "context"


def test_invalid_foreign_and_expired_change_preserve_other_controls(tmp_path):
    scopes = ConfigurationScopes(tmp_path)
    handle = scopes.open("editor-a")["context_handle"]
    before = copy.deepcopy(scopes.handles[handle])
    for patch in (
        [],
        {"task_guidance": "reference"},
        {"task_guidance": "inherit", "unknown": 4},
    ):
        with pytest.raises(ControllerError):
            scopes.configure(handle, "editor-a", patch)
        assert scopes.handles[handle] == before
    with pytest.raises(ControllerError, match="another client"):
        scopes.configure(handle, "editor-b", {"task_guidance": "off"})
    assert scopes.handles[handle] == before
    scopes.handles[handle]["expires"] = time.monotonic() - 1
    with pytest.raises(ControllerError, match="expired"):
        scopes.configure(handle, "editor-a", {"task_guidance": "off"})
    assert scopes.handles[handle]["patch"] == before["patch"]


def test_saved_record_remains_readable_by_legacy_profile_schema(tmp_path):
    scopes = ConfigurationScopes(tmp_path)
    preview = scopes.preview_repository({"task_guidance": "off", "max_bytes": 4096})
    record = json.loads(preview["postimage"])
    assert record["task_guidance"] == "off"
    # Previous running hosts accept this envelope but strictly reject new keys
    # in configuration. New controls must not break their basic connection.
    legacy_keys = {
        "schema_version",
        "order",
        "max_bytes",
        "max_candidates",
        "max_revisions",
        "deadline_ms",
        "modules",
    }
    assert set(record["configuration"]) == legacy_keys
    assert record["configuration"]["max_bytes"] == 4096
    scopes.apply_repository(preview, preview["preview_id"])
    loaded = ConfigurationScopes(tmp_path)
    assert loaded.repository["task_guidance"] == "off"
    assert loaded.repository["max_bytes"] == 4096
