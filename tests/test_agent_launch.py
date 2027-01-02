"""Focused contract tests for per-agent launch previews."""

import base64
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import agent_launch


def _request(repo, **overrides):
    request = {
        "repo_scope": str(repo),
        "agent_id": "backend-audit",
        "task": "Trace the bounded backend contract and report evidence.",
    }
    request.update(overrides)
    return request


def test_default_is_explicit_none_and_frontier_is_temporary(tmp_path):
    preview = agent_launch.build_launch_preview(
        _request(tmp_path),
        workflow={"depth": 90, "profile": "research"},
        evidence_allowance={"percent": 10, "profile": "saver"},
    )
    manifest = preview["manifest"]

    assert preview["launch_ready"] is True
    assert manifest["fork_turns"] == "none"
    assert manifest["caller_arguments"]["fork_turns"] == "none"
    assert manifest["repo_scope"] == str(tmp_path.resolve())
    assert manifest["working_frontier"]["goal"] == manifest["task"]
    assert manifest["working_frontier"]["durable_memory_tier"] is False
    assert manifest["working_frontier"]["persistence"] == "not_written_by_preview"
    assert preview["repository_state_written"] is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("count", [1, 3, 8, "4"])
def test_recent_mode_is_not_launch_ready_or_callable_on_observed_host(tmp_path, count):
    preview = agent_launch.build_launch_preview(
        _request(tmp_path, fork_mode="recent", recent_turns=count)
    )

    assert preview["launch_ready"] is False
    assert preview["manifest"]["requested_fork_turns"] == str(count)
    assert preview["manifest"]["fork_turns"] is None
    assert preview["manifest"]["caller_arguments"] is None
    assert preview["manifest"]["host_capability"]["state"] == ("observed_unsupported")
    assert preview["manifest"]["enforcement"]["launch_block_reason"] == (
        "host_mode_unsupported"
    )
    fork_cost = preview["manifest"]["context_cost_preview"]["fork_context"]
    assert fork_cost["requested_turns"] == int(count)
    assert fork_cost["estimated_tokens"] is None
    assert fork_cost["measurement_state"] == (
        "host_transcript_unavailable_to_anisguard"
    )


@pytest.mark.parametrize("tool_value", [4, "4"])
def test_numeric_fork_turns_infers_recent_mode_without_omission(tmp_path, tool_value):
    manifest = agent_launch.build_launch_preview(
        _request(tmp_path, fork_turns=tool_value)
    )["manifest"]

    assert manifest["fork_mode"] == "recent"
    assert manifest["requested_fork_turns"] == "4"
    assert manifest["fork_turns"] is None
    assert manifest["caller_arguments"] is None
    assert manifest["host_capability"]["supported"] is False
    assert manifest["context_cost_preview"]["fork_context"]["requested_turns"] == 4


@pytest.mark.parametrize(
    ("mode", "tool_value"),
    [("none", "all"), ("all", "none"), ("none", 1), ("all", 1)],
)
def test_symbolic_fork_mode_rejects_mismatched_tool_value(tmp_path, mode, tool_value):
    with pytest.raises(
        agent_launch.AgentLaunchError,
        match=f"fork_mode {mode} requires fork_turns {mode}",
    ):
        agent_launch.build_launch_preview(
            _request(tmp_path, fork_mode=mode, fork_turns=tool_value)
        )


@pytest.mark.parametrize("count", [0, -1, 9, 1.5, True, "0", "all"])
def test_recent_turn_mode_rejects_invalid_or_unbounded_counts(tmp_path, count):
    with pytest.raises(agent_launch.AgentLaunchError, match="recent_turns"):
        agent_launch.build_launch_preview(
            _request(tmp_path, fork_mode="recent", recent_turns=count)
        )


def test_all_is_previewed_but_not_launch_ready_without_owner_approval(tmp_path):
    preview = agent_launch.build_launch_preview(_request(tmp_path, fork_mode="all"))
    manifest = preview["manifest"]

    assert preview["success"] is True
    assert preview["launch_ready"] is False
    assert manifest["fork_turns"] == "all"
    assert manifest["owner_approval"] == {
        "required": True,
        "requested": False,
        "preview_ack": None,
        "preview_ack_matches": False,
        "approved": False,
        "scope": "inherit_all_active_parent_turns",
    }
    assert manifest["context_cost_preview"]["present"] is True
    assert manifest["context_cost_preview"]["fork_context"]["cost_class"] == (
        "all_unknown"
    )


def test_all_becomes_launch_ready_only_with_explicit_owner_approval(tmp_path):
    first_preview = agent_launch.build_launch_preview(
        _request(tmp_path, fork_turns="all")
    )
    preview = agent_launch.build_launch_preview(
        _request(
            tmp_path,
            fork_turns="all",
            owner_approved_all_context=True,
            context_cost_preview_ack=first_preview["manifest"]["manifest_id"],
        )
    )

    assert preview["launch_ready"] is True
    assert preview["manifest"]["owner_approval"]["approved"] is True
    assert preview["manifest"]["owner_approval"]["preview_ack_matches"] is True
    assert preview["manifest"]["context_cost_preview"]["present"] is True


def test_all_rejects_approval_without_matching_preview_ack(tmp_path):
    preview = agent_launch.build_launch_preview(
        _request(
            tmp_path,
            fork_turns="all",
            owner_approved_all_context=True,
            context_cost_preview_ack="launch-wrong-preview",
        )
    )

    assert preview["launch_ready"] is False
    assert preview["manifest"]["owner_approval"]["requested"] is True
    assert preview["manifest"]["owner_approval"]["preview_ack_matches"] is False
    assert preview["manifest"]["owner_approval"]["approved"] is False


def test_workflow_and_evidence_allowance_do_not_change_fork_context(tmp_path):
    low = agent_launch.build_launch_preview(
        _request(tmp_path),
        workflow={"depth": 10, "profile": "minimal"},
        evidence_allowance={"percent": 100, "profile": "forensic"},
    )["manifest"]
    high = agent_launch.build_launch_preview(
        _request(tmp_path),
        workflow={"depth": 90, "profile": "research"},
        evidence_allowance={"percent": 0, "profile": "saver"},
    )["manifest"]

    assert low["fork_turns"] == high["fork_turns"] == "none"
    assert low["workflow"]["independent_from_fork_context"] is True
    assert high["evidence_allowance"]["independent_from_fork_context"] is True


def test_memory_boundary_stays_three_plus_three_and_global_is_typed(tmp_path):
    memory = agent_launch.build_launch_preview(_request(tmp_path))["manifest"][
        "memory_boundaries"
    ]

    assert memory["repository_tiers"] == [
        "core_memory.md",
        "episodic_memory.md",
        "archival_memory.md",
    ]
    assert memory["global_tiers"] == [
        "global_core.md",
        "global_episodic.md",
        "global_archival.md",
    ]
    assert memory["global_allowed_context"] == [
        "system_context",
        "workflow_context",
    ]
    assert memory["frontier_is_memory_tier"] is False
    assert memory["automatic_promotion"] is False


def test_status_separates_validation_from_unavailable_spawn_interception(tmp_path):
    enforcement = agent_launch.build_launch_preview(_request(tmp_path))["manifest"][
        "enforcement"
    ]

    assert enforcement["manifest_validation"] == "backend_enforced"
    assert enforcement["caller_launch_behavior"] == "instruction_guided"
    assert enforcement["host_spawn_interception"] == "unavailable"
    assert enforcement["host_spawn_call_performed"] is False
    assert enforcement["host_mode_supported"] is True
    assert enforcement["caller_arguments_available"] is True
    assert "cannot intercept" in enforcement["codex_limitation"]


def test_frontier_lists_are_bounded_and_unknown_fields_fail_closed(tmp_path):
    with pytest.raises(agent_launch.AgentLaunchError, match="at most 16"):
        agent_launch.build_launch_preview(
            _request(
                tmp_path,
                working_frontier={"questions": [f"question {i}" for i in range(17)]},
            )
        )
    with pytest.raises(agent_launch.AgentLaunchError, match="Unknown"):
        agent_launch.build_launch_preview(
            _request(tmp_path, working_frontier={"secret_state": ["no"]})
        )


def test_managed_instructions_name_codex_limitation_and_explicit_default():
    block = agent_launch.managed_instruction_block()

    assert "default to none, never omission" in block
    assert "between 1 and 8" in block
    assert "host_supported" in block
    assert "Never emit caller arguments for an unsupported fork mode" in block
    assert "explicit owner approval" in block
    assert "cannot intercept or rewrite Codex spawn_agent calls" in block


@pytest.mark.parametrize("recent_bounds", [None, (2, 6)])
def test_powershell_managed_instructions_match_python_renderer(tmp_path, recent_bounds):
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if powershell is None:
        pytest.skip("PowerShell is unavailable; renderer parity was not exercised")

    root = Path(__file__).resolve().parents[1]
    contract = json.loads(
        (root / "agent_launch_contract.json").read_text(encoding="utf-8")
    )
    if recent_bounds is not None:
        contract["recent_turns"]["minimum"], contract["recent_turns"]["maximum"] = (
            recent_bounds
        )
    (tmp_path / "agent_launch_contract.json").write_text(
        json.dumps(contract), encoding="utf-8"
    )

    driver = tmp_path / "invoke_renderer.ps1"
    driver.write_text(
        r"""param(
    [Parameter(Mandatory = $true)][string]$DeployScript,
    [Parameter(Mandatory = $true)][string]$ScratchPath
)
$tokens = $null
$parseErrors = $null
$deployAst = [System.Management.Automation.Language.Parser]::ParseFile(
    $DeployScript, [ref]$tokens, [ref]$parseErrors
)
if ($parseErrors.Count -gt 0) { throw "Deploy script parse failed: $parseErrors" }
$rendererAst = $deployAst.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -eq "Get-AgentLaunchInstructionBlock"
}, $true)
if ($null -eq $rendererAst) { throw "Renderer function was not found" }
$renderScript = Join-Path $ScratchPath "render_launch.ps1"
$renderBody = $rendererAst.Extent.Text + "`n" +
    '[Console]::Out.Write([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes((Get-AgentLaunchInstructionBlock))))'
[IO.File]::WriteAllText($renderScript, $renderBody, [Text.UTF8Encoding]::new($false))
& $renderScript
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(driver),
            str(root / "scripts" / "windows" / "Deploy-Shield.ps1"),
            str(tmp_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    actual = base64.b64decode(result.stdout).decode("utf-8")
    expected = agent_launch.managed_instruction_block(contract=contract)
    actual = actual.replace("\r\n", "\n").removesuffix("\n")
    expected = expected.replace("\r\n", "\n").removesuffix("\n")
    assert actual == expected
