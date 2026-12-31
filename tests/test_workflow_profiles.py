import json
import subprocess
import sys
from pathlib import Path

import pytest

from anisguard.core import workflow_profiles as workflow


def test_real_generated_contract_resolves_all_profile_presets():
    contract = workflow.load_workflow_contract()

    assert contract["depth"]["default_value"] == 50
    for expected in contract["profiles"]:
        resolved = workflow.normalize_workflow_preference(
            {"depth": expected["preset_value"]}, contract=contract
        )
        assert resolved["profile"] == expected["id"]
        assert resolved["effective_settings"] == expected["settings"]

    assert [
        profile["settings"]["hela_process_mode"] for profile in contract["profiles"]
    ] == ["off", "read_only", "learn", "learn", "learn"]


def test_legacy_deep_reasoning_is_a_one_way_profile_migration():
    contract = workflow.load_workflow_contract()

    focused, focused_source = workflow.resolve_config({"cb-reasoning": False}, contract)
    exploratory, exploratory_source = workflow.resolve_config(
        {"cb-reasoning": True}, contract
    )

    assert (focused["depth"], focused["profile"]) == (30, "focused")
    assert (exploratory["depth"], exploratory["profile"]) == (
        70,
        "exploratory",
    )
    assert focused_source == exploratory_source == "migrated_legacy_cb_reasoning"


@pytest.mark.parametrize("bad_depth", [True, 50.5, "50.5", None])
def test_fractional_and_non_integer_depth_is_rejected(bad_depth):
    with pytest.raises(workflow.WorkflowConfigError, match="must be an integer"):
        workflow.normalize_workflow_preference({"depth": bad_depth})


def test_unknown_and_planned_overrides_are_rejected():
    with pytest.raises(workflow.WorkflowConfigError, match="Unknown workflow"):
        workflow.normalize_workflow_preference(
            {"depth": 50, "overrides": {"working_set_capacity_ttl": 12}}
        )
    with pytest.raises(workflow.WorkflowConfigError, match="Unknown workflow"):
        workflow.normalize_workflow_preference(
            {"depth": 50, "overrides": {"invented_control": "on"}}
        )


def test_managed_instructions_make_soft_and_permission_boundaries_explicit():
    resolved = workflow.normalize_workflow_preference({"depth": 90})

    block = workflow.managed_instruction_block(resolved)

    assert workflow.MANAGED_INSTRUCTIONS_BEGIN in block
    assert "Antigravity PostInvocation events" in block
    assert "not a tool-call or model-call count" in block
    assert "never broadens filesystem" in block
    assert "Read-only depth and strict mutation approval coexist" in block
    assert "Do not claim hidden chain-of-thought access" in block
    assert "HeLa process preference: learn" in block
    assert "requires a fresh client process" in block


def test_repository_process_mode_uses_profile_and_explicit_override(tmp_path):
    repo = tmp_path / "repo"
    agents = repo / ".agents"
    agents.mkdir(parents=True)
    config = agents / "shield_config.json"
    config.write_text(
        json.dumps({"workflow_depth": 30, "workflow_profile": "focused"}),
        encoding="utf-8",
    )

    resolved, source = workflow.repository_workflow_preference(str(repo))
    assert source == "repository_shield_config"
    assert resolved["effective_settings"]["retrieval_mode"] == "adaptive"
    assert workflow.repository_hela_process_mode(str(repo)) == "read_only"

    config.write_text(
        json.dumps(
            {
                "workflow_depth": 30,
                "workflow_profile": "focused",
                "hela_process_mode": "off",
            }
        ),
        encoding="utf-8",
    )
    assert workflow.repository_hela_process_mode(str(repo)) == "off"


def test_repository_process_mode_rejects_invalid_or_symlinked_config(tmp_path):
    repo = tmp_path / "repo"
    agents = repo / ".agents"
    agents.mkdir(parents=True)
    config = agents / "shield_config.json"
    config.write_text('{"hela_process_mode":"magic"}', encoding="utf-8")
    with pytest.raises(workflow.WorkflowConfigError, match="must be one of"):
        workflow.repository_hela_process_mode(str(repo))

    config.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    config.symlink_to(outside)
    with pytest.raises(workflow.WorkflowConfigError, match="symlink"):
        workflow.repository_hela_process_mode(str(repo))


def test_cli_resolve_and_managed_instructions(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"workflow": {"depth": 10, "overrides": {}}}),
        encoding="utf-8",
    )
    script = (
        Path(__file__).resolve().parents[1]
        / "anisguard"
        / "core"
        / "workflow_profiles.py"
    )

    resolved = subprocess.run(
        [sys.executable, str(script), "resolve", "--config", str(config)],
        capture_output=True,
        text=True,
        check=False,
    )
    instructions = subprocess.run(
        [
            sys.executable,
            str(script),
            "managed-instructions",
            "--config",
            str(config),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert resolved.returncode == 0, resolved.stderr
    assert json.loads(resolved.stdout)["profile"] == "minimal"
    assert instructions.returncode == 0, instructions.stderr
    assert "Active profile: Minimal" in instructions.stdout


def test_evidence_legacy_pinned_zero_and_independent_continuity_cap():
    legacy = workflow.saved_evidence_preference({"slider-context": "0"})
    assert legacy["mode"] == "pinned"
    assert legacy["mode_source"] == "legacy_pinned"
    assert legacy["profile"] == "saver"
    assert legacy["continuity_packet_max_bytes"] == 4096
    explicit = workflow.saved_evidence_preference(
        {
            "slider-context": "0",
            "evidence-selection-mode": "auto",
            "continuity-packet-bytes": "8192",
            "workflow": {"depth": 90},
        }
    )
    assert explicit["mode"] == "auto"
    assert explicit["profile"] == "saver"
    assert explicit["continuity_packet_max_bytes"] == 8192
    assert explicit["continuity_source"] == "explicit"
    assert workflow.evidence_storage_value({"slider-context": "100"}) == {
        "slider-context": "100"
    }
    assert (
        workflow.saved_evidence_preference({"slider-context": "100"})[
            "continuity_packet_max_bytes"
        ]
        == 65536
    )


@pytest.mark.parametrize(
    "config",
    [
        {"evidence-selection-mode": "automatic"},
        {"evidence-selection-mode": None},
        {"evidence-selection-mode": True},
        {"continuity-packet-bytes": None},
        {"continuity-packet-bytes": True},
        {"continuity-packet-bytes": 1024.0},
        {"continuity-packet-bytes": 1023},
        {"continuity-packet-bytes": 65537},
        {"continuity-packet-bytes": "1024; unexpected"},
    ],
)
def test_invalid_evidence_policy_refuses_normalization_and_deployment(config):
    with pytest.raises(workflow.WorkflowConfigError):
        workflow.saved_evidence_preference(config)
    with pytest.raises(workflow.WorkflowConfigError):
        workflow.resolve_config(config)


@pytest.mark.parametrize("value", ["8192", 8192.0, True, None])
def test_applied_continuity_requires_native_integer_type(value):
    with pytest.raises(workflow.WorkflowConfigError, match="must be an integer"):
        workflow.applied_evidence_preference({"continuity_packet_max_bytes": value})


@pytest.mark.parametrize("cap", [32768, 65536])
def test_saved_and_applied_large_continuity_are_independent_of_source_band(cap):
    saved = workflow.saved_evidence_preference(
        {"slider-context": 0, "continuity-packet-bytes": cap}
    )
    applied = workflow.applied_evidence_preference(
        {"context_limit_percent": 0, "continuity_packet_max_bytes": cap}
    )
    assert saved["max_bytes"] == applied["max_bytes"] == 4096
    assert (
        saved["continuity_packet_max_bytes"]
        == applied["continuity_packet_max_bytes"]
        == cap
    )
    assert saved["continuity_explicit"] and applied["continuity_explicit"]
