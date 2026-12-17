import json

import pytest

from anisguard.core import global_context


def _preference(mode="on_demand"):
    return {"schema_version": 1, "mode": mode}


def test_generated_contract_has_three_independent_modes_and_typed_limits():
    contract = global_context.load_global_context_contract()

    assert [item["id"] for item in contract["modes"]] == [
        "off",
        "on_demand",
        "session_bootstrap",
    ]
    assert contract["default_mode"] == "on_demand"
    assert contract["retrieval"]["typed_records_only"] is True
    assert contract["retrieval"]["repository_memory_queried"] is False
    assert contract["record_contract"]["untyped_legacy_policy"] == (
        "preserve_and_exclude"
    )
    assert contract["limits"]["maximum_bootstrap_bytes"] == 4096


def test_saved_preference_defaults_without_mutating_config():
    config = {"user-owned": "keep"}

    resolved, source = global_context.saved_preference(config)

    assert source == "default"
    assert resolved["mode"] == "on_demand"
    assert config == {"user-owned": "keep"}


@pytest.mark.parametrize("mode", ["off", "on_demand", "session_bootstrap"])
def test_normalize_and_storage_round_trip(mode):
    resolved = global_context.normalize_preference(_preference(mode))

    assert resolved["mode"] == mode
    assert global_context.storage_value(resolved) == _preference(mode)


def test_preference_rejects_unknown_field_and_mode():
    with pytest.raises(global_context.GlobalContextError, match="Unknown"):
        global_context.normalize_preference({"mode": "off", "magic": True})
    with pytest.raises(global_context.GlobalContextError, match="one of"):
        global_context.normalize_preference({"mode": "automatic_every_prompt"})


def test_managed_instruction_states_limits_and_host_boundary():
    block = global_context.managed_instruction_block(
        global_context.normalize_preference(_preference("session_bootstrap"))
    )

    assert "Active mode: Session bootstrap (`session_bootstrap`)" in block
    assert "8 records / 4096 bytes" in block
    assert "active typed `system_workflow` records" in block
    assert "cannot force Codex" in block
    assert "untyped legacy global material" in block


def test_repository_config_evidence_matches_and_detects_drift(tmp_path):
    agents = tmp_path / ".agents"
    agents.mkdir()
    target = agents / "shield_config.json"
    target.write_text(
        json.dumps({"global_context_mode": "on_demand", "user": "preserved"}),
        encoding="utf-8",
    )

    matching = global_context.repository_config_evidence(
        tmp_path, _preference("on_demand")
    )
    drifted = global_context.repository_config_evidence(tmp_path, _preference("off"))

    assert matching["state"] == "matches_saved_preference"
    assert matching["applied_mode"] == "on_demand"
    assert drifted["state"] == "differs_from_saved_preference"
    assert json.loads(target.read_text(encoding="utf-8"))["user"] == "preserved"


def test_repository_config_evidence_excludes_legacy_and_invalid(tmp_path):
    agents = tmp_path / ".agents"
    agents.mkdir()
    target = agents / "shield_config.json"
    target.write_text(json.dumps({"workflow_depth": 50}), encoding="utf-8")
    assert (
        global_context.repository_config_evidence(tmp_path, _preference())["state"]
        == "legacy_without_global_context_contract"
    )

    target.write_text(json.dumps({"global_context_mode": "always"}), encoding="utf-8")
    assert (
        global_context.repository_config_evidence(tmp_path, _preference())["state"]
        == "invalid_global_context_mode"
    )


def test_repository_config_evidence_refuses_symlink(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    (actual / "shield_config.json").write_text("{}", encoding="utf-8")
    (tmp_path / ".agents").symlink_to(actual, target_is_directory=True)

    evidence = global_context.repository_config_evidence(tmp_path, _preference())

    assert evidence["state"] == "symlink_requires_manual_review"
    assert evidence["matches_saved_preference"] is None


def test_managed_instruction_evidence_is_exact_and_read_only(tmp_path):
    resolved = global_context.normalize_preference(_preference("session_bootstrap"))
    target = tmp_path / "AGENTS.md"
    target.write_text(
        "# User content\n\n" + global_context.managed_instruction_block(resolved),
        encoding="utf-8",
    )
    before = target.read_bytes()

    evidence = global_context.managed_instruction_evidence(
        tmp_path, _preference("session_bootstrap")
    )

    assert evidence["state"] == "current_generated_block"
    assert evidence["matches_saved_preference"] is True
    assert target.read_bytes() == before


def test_managed_instruction_evidence_rejects_duplicate_markers(tmp_path):
    block = global_context.managed_instruction_block(
        global_context.normalize_preference(_preference())
    )
    (tmp_path / "AGENTS.md").write_text(block + block, encoding="utf-8")

    evidence = global_context.managed_instruction_evidence(tmp_path, _preference())

    assert evidence["state"] == "ambiguous_managed_markers"
    assert evidence["matches_saved_preference"] is None


def test_request_preview_off_refuses_without_writes(tmp_path):
    before = set(tmp_path.iterdir())

    preview = global_context.request_preview(tmp_path, _preference("off"))

    assert preview["request_ready"] is False
    assert preview["native_call"] == {"tool": None, "arguments": None}
    assert preview["reason"] == "mode_off_native_retrieval_refused"
    assert set(tmp_path.iterdir()) == before


def test_request_preview_on_demand_requires_explicit_query(tmp_path):
    waiting = global_context.request_preview(tmp_path, _preference("on_demand"))
    ready = global_context.request_preview(
        tmp_path,
        _preference("on_demand"),
        query="available Windows validation playbook",
        context_type="operating_playbook",
    )

    assert waiting["request_ready"] is False
    assert waiting["reason"] == "on_demand_requires_explicit_query"
    assert ready["request_ready"] is True
    assert ready["native_call"]["tool"] == "get_global_context"
    assert ready["native_call"]["arguments"]["context_type"] == ("operating_playbook")
    assert ready["boundaries"]["repository_memory_queried"] is False


def test_request_preview_normalizes_query_without_promoting_type_only_filter(tmp_path):
    ready = global_context.request_preview(
        tmp_path,
        _preference("on_demand"),
        query="  available machine capability  ",
        context_type="machine_capability",
    )
    waiting = global_context.request_preview(
        tmp_path,
        _preference("on_demand"),
        context_type="machine_capability",
    )

    assert ready["native_call"]["arguments"]["query"] == (
        "available machine capability"
    )
    assert ready["native_call"]["arguments"]["context_type"] == "machine_capability"
    assert waiting["request_ready"] is False
    assert waiting["context_type_filter"] == "machine_capability"
    assert "context_type" not in waiting["native_call"]["arguments"]


@pytest.mark.parametrize("invalid_query", ["", "   ", 1, True, []])
def test_request_preview_rejects_empty_or_non_text_query(tmp_path, invalid_query):
    with pytest.raises(global_context.GlobalContextError, match="non-empty string"):
        global_context.request_preview(
            tmp_path,
            _preference("on_demand"),
            query=invalid_query,
        )


def test_session_bootstrap_previews_caller_invoked_begin_session(tmp_path):
    preview = global_context.request_preview(tmp_path, _preference("session_bootstrap"))

    assert preview["request_ready"] is True
    assert preview["reason"] == "caller_invoked_session_orientation"
    assert preview["native_call"] == {
        "tool": "begin_session",
        "arguments": {"repo_scope": str(tmp_path.resolve())},
    }
    assert preview["boundaries"]["host_invocation"] == "instruction_guided"
    assert preview["boundaries"]["native_filtering"] == "backend_enforced"


def test_request_preview_rejects_unknown_type_and_oversized_query(tmp_path):
    with pytest.raises(global_context.GlobalContextError, match="Unsupported"):
        global_context.request_preview(
            tmp_path,
            _preference(),
            query="context",
            context_type="repository_fact",
        )
    with pytest.raises(global_context.GlobalContextError, match="character cap"):
        global_context.request_preview(
            tmp_path,
            _preference(),
            query="x" * 501,
        )


def test_cli_resolve_and_instruction(tmp_path, capsys):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"global_context": _preference("session_bootstrap")}),
        encoding="utf-8",
    )

    assert global_context.main(["resolve", "--config", str(config)]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "session_bootstrap"
    assert global_context.main(["managed-instructions", "--config", str(config)]) == 0
    assert "ANISGUARD:GLOBAL-CONTEXT:BEGIN" in capsys.readouterr().out
