"""Focused contract tests for the machine-local acceptance reporter."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
REPORTER = REPO_ROOT / "scripts" / "local_acceptance.py"
_SPEC = importlib.util.spec_from_file_location("local_acceptance_under_test", REPORTER)
assert _SPEC and _SPEC.loader
local_acceptance = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(local_acceptance)


def _configured_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "release"
    (repo / ".codex").mkdir(parents=True)
    native = repo / ("gem-core.exe" if local_acceptance.os.name == "nt" else "gem-core")
    (repo / ".codex" / "config.toml").write_text(
        "[mcp_servers.anisguard]\n"
        f'command = "{native}"\n'
        'args = ["mcp"]\n'
        f'cwd = "{repo}"\n'
        "required = false\n",
        encoding="utf-8",
    )
    return repo


def test_local_acceptance_reports_exact_project_config_without_native_probe(tmp_path):
    repo = _configured_repo(tmp_path)

    completed = subprocess.run(
        [sys.executable, str(REPORTER), "--repo-root", str(repo)],
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(completed.stdout)

    assert report["read_only"] is True
    assert report["schema"] == 2
    assert report["evidence"]["configured"]["state"] == "verified"
    assert report["evidence"]["configured"]["scope"] == "project"
    assert report["evidence"]["configured"]["command"] == str(
        repo / ("gem-core.exe" if local_acceptance.os.name == "nt" else "gem-core")
    )
    assert report["evidence"]["configured"]["cwd"] == str(repo)
    assert report["evidence"]["configured"]["required"] is False
    assert report["evidence"]["process"]["state"] == "not_tested_run_with_native_probe"
    assert report["evidence"]["client_loaded"]["state"] == "not_tested"
    assert report["evidence"]["behavior_accepted"]["state"] == "not_tested"


def test_local_acceptance_strict_mode_refuses_to_treat_config_as_native_acceptance(
    tmp_path,
):
    repo = _configured_repo(tmp_path)

    completed = subprocess.run(
        [sys.executable, str(REPORTER), "--repo-root", str(repo), "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 1
    assert "native probe was not requested" in completed.stderr


def test_local_acceptance_rejects_wrong_command_or_cwd(tmp_path):
    repo = _configured_repo(tmp_path)
    (repo / ".codex" / "config.toml").write_text(
        '[mcp_servers.anisguard]\ncommand = "./gem-core"\nargs = ["mcp"]\ncwd = "."\n',
        encoding="utf-8",
    )

    completed = subprocess.run(
        [sys.executable, str(REPORTER), "--repo-root", str(repo)],
        capture_output=True,
        text=True,
        check=True,
    )

    assert (
        json.loads(completed.stdout)["evidence"]["configured"]["state"]
        == "not_verified"
    )


def test_local_acceptance_uses_nonfatal_absolute_user_host_fallback(tmp_path):
    repo = tmp_path / "release"
    (repo / ".codex").mkdir(parents=True)
    (repo / ".codex" / "config.toml").write_text(
        "# no project override; inherit the user-host binding\n", encoding="utf-8"
    )
    home = tmp_path / "home"
    user_config = home / ".codex" / "config.toml"
    user_config.parent.mkdir(parents=True)
    native = repo / ("gem-core.exe" if local_acceptance.os.name == "nt" else "gem-core")
    user_config.write_text(
        "[mcp_servers.anisguard]\n"
        f'command = "{native}"\n'
        'args = ["mcp"]\n'
        f'cwd = "{repo}"\n'
        "required = false\n",
        encoding="utf-8",
    )
    environment = dict(os.environ)
    environment["HOME"] = str(home)

    completed = subprocess.run(
        [sys.executable, str(REPORTER), "--repo-root", str(repo)],
        capture_output=True,
        text=True,
        check=True,
        env=environment,
    )
    configured = json.loads(completed.stdout)["evidence"]["configured"]
    assert configured["state"] == "verified"
    assert configured["scope"] == "user_host"
    assert configured["desktop_safe_absolute_paths"] is True
    assert configured["required"] is False


def test_native_probe_keeps_process_observation_separate_from_protocol_failure(
    tmp_path,
):
    if os.name == "nt":
        return
    repo = tmp_path / "release"
    repo.mkdir()
    native = repo / "gem-core"
    native.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "sys.stdin.readline()\n"
        "print('not-json', flush=True)\n",
        encoding="utf-8",
    )
    native.chmod(0o755)

    observed = local_acceptance._native_probe(repo)

    assert observed["state"] == "not_verified"
    assert observed["process"] == "observed_transient_local_native_process"
    assert observed["protocol"] == "not_verified"


def _native_contract_arguments():
    tools = [
        {
            "name": "query_memory",
            "inputSchema": {
                "properties": {
                    "tier": {"enum": list(local_acceptance.EXPECTED_REPOSITORY_TIERS)},
                    "retrieval_mode": {
                        "enum": list(local_acceptance.EXPECTED_RETRIEVAL_MODES)
                    },
                }
            },
        },
        {
            "name": "query_global_memory",
            "inputSchema": {
                "properties": {
                    "tier": {"enum": list(local_acceptance.EXPECTED_GLOBAL_TIERS)}
                }
            },
        },
        {"name": "get_workflow_profile", "inputSchema": {"properties": {}}},
        {"name": "get_global_context", "inputSchema": {"properties": {}}},
        {
            "name": "begin_session",
            "inputSchema": {
                "properties": {
                    "repo_scope": {"type": "string"},
                    "current_request": {
                        "type": "string",
                        "maxLength": local_acceptance.EXPECTED_CURRENT_REQUEST_MAXIMUM,
                    },
                }
            },
        },
        {"name": "inspect_hela_lifecycle", "inputSchema": {"properties": {}}},
        {
            "name": "review_hela_lifecycle",
            "inputSchema": {
                "properties": {"decision": {"enum": ["retire", "reactivate"]}}
            },
        },
        {"name": "reverse_hela_lifecycle", "inputSchema": {"properties": {}}},
        {"name": "inspect_hela_consolidations", "inputSchema": {"properties": {}}},
        {
            "name": "propose_hela_consolidation",
            "inputSchema": {
                "properties": {"target": {"enum": ["core", "project_pattern"]}}
            },
        },
        {
            "name": "review_hela_consolidation",
            "inputSchema": {
                "properties": {"decision": {"enum": ["approve", "reject"]}}
            },
        },
        {"name": "reverse_hela_consolidation", "inputSchema": {"properties": {}}},
    ]
    status = {
        "health_schema": 2,
        "tier_model": "3_repository_plus_3_global",
        "repository_tiers": {"core": {}, "episodic": {}, "archival": {}},
        "global_tiers": {
            "global_core": {},
            "global_episodic": {},
            "global_archival": {},
        },
        "auxiliary_surfaces": {
            "work_journal": {"tier": False},
            "project_patterns": {"tier": False},
            "pattern_archive": {"tier": False},
        },
        "association_memory": {
            "tier": False,
            "mode": "learn",
            "association_retrieval_enabled": True,
            "learning_enabled": True,
            "learning_reason": "enabled_process_mode_learn",
            "state": "empty",
            "retention_profile": "long_rotation",
            "records_query_text": False,
            "retirement_policy": "reviewed_reversible_generated_state",
        },
        "hela_consolidation": {"promotion_automatic": False},
    }

    return {
        "server": {
            "name": "anisguard-memory",
            "version": local_acceptance.EXPECTED_NATIVE_MCP_VERSION,
        },
        "tools": tools,
        "session": {
            "session_storage": "none",
            "global_context": {
                "mode": "session_bootstrap",
                "retrieval_performed": True,
                "repository_memory_queried": False,
                "records": [{"summary": "typed test"}],
                "policy": {"enforcement": {"spawn_interception": False}},
            },
        },
        "status": status,
    }


def test_native_contract_validation_requires_current_typed_global_contract():
    observed = local_acceptance._validate_native_contract(
        **_native_contract_arguments()
    )

    assert observed["health_schema"] == 2
    assert observed["repository_tier_filters"][-1] == "source"
    assert observed["retrieval_modes"] == ["adaptive", "lexical", "associative"]
    assert observed["association_state"] == "empty"
    assert observed["retention_profile"] == "long_rotation"


def test_native_contract_validation_rejects_stale_windows_1_7():
    try:
        local_acceptance._validate_native_contract(
            {"name": "anisguard-memory", "version": "1.7.0"}, [], {}, {}
        )
    except RuntimeError as exc:
        assert "version mismatch" in str(exc)
    else:
        raise AssertionError("stale native MCP 1.7 was accepted")


@pytest.fixture
def scoped_native_contract(tmp_path):
    arguments = _native_contract_arguments()
    repository = tmp_path / "probe-repository"
    registry = local_acceptance.REGISTRY
    identity = {
        "name": registry["mcp"]["server_name"],
        "implementation": registry["mcp"]["native"]["implementation"],
        "version": registry["mcp"]["native"]["version"],
        "product_version": registry["product"]["version"],
        "mcp_protocol": registry["mcp"]["protocol"],
        "schemas": deepcopy(registry["schemas"]),
        "build_provenance": registry["build_provenance"],
        "bound_repository": str(repository),
    }
    workflow = {
        "schema": local_acceptance.WORKFLOW_CONTRACT["schema_version"],
        "depth": local_acceptance.EXPECTED_RESEARCH_PROFILE["preset_value"],
        "profile": {"id": "research"},
        "effective": deepcopy(local_acceptance.EXPECTED_RESEARCH_PROFILE["settings"]),
        "source": "repository_shield_config",
        "mutation_permission": "independent_owner_control",
        "process_retrieval": {
            "configured_mode": "learn",
            "observed_mode": "learn",
            "matches_config": True,
            "restart_required": False,
            "association_retrieval_enabled": True,
            "learning_enabled": True,
            "learning_reason": "enabled_process_mode_learn",
        },
    }
    evidence_packet = {
        "percent": 100,
        "profile": {"id": "forensic"},
        "max_bytes": local_acceptance.EXPECTED_FORENSIC_PROFILE["max_bytes"],
        "max_response_bytes": local_acceptance.EXPECTED_FORENSIC_PROFILE["max_bytes"]
        + local_acceptance.WORKFLOW_CONTRACT["evidence_packet"][
            "outer_envelope_allowance_bytes"
        ],
    }
    arguments.update(
        expected_repository=repository,
        initialize_identity=deepcopy(identity),
        workflow_report={
            "workflow": workflow,
            "evidence_packet": evidence_packet,
            "separation": {
                "evidence_depth_independent": True,
                "mutation_permission_independent": True,
            },
        },
    )
    for surface in (arguments["session"], arguments["status"]):
        surface.update(
            server=deepcopy(identity),
            workflow=deepcopy(workflow),
            evidence_packet=deepcopy(evidence_packet),
        )
    arguments["session"].update(
        conversation_context={
            "status": "available",
            "retrieval_performed": True,
            "query_source": "caller_current_request",
            "query_text_stored": False,
            "native_composition": "python_sidecar_exact_scope",
            "packet": {
                "repo_scope": str(repository),
                "source_count": 4,
                "selected_section_count": 2,
                "memory_boundary": {
                    "durable_memory_written": False,
                    "original_sources_mutated": False,
                    "output_persisted": False,
                },
            },
        },
        evidence_packet_max_bytes=evidence_packet["max_bytes"],
    )
    arguments["session"]["global_context"]["delivery"] = "bounded_typed_records"
    return arguments


def _set_native_field(arguments, path, value):
    parts = path.split(".")
    target = arguments
    for part in parts[:-1]:
        if isinstance(target, list):
            target = next(tool for tool in target if tool["name"] == part)
        else:
            target = target[part]
    target[parts[-1]] = value


def _rejection_cases(message, fields):
    return [pytest.param(path, value, message, id=path) for path, value in fields]


def test_native_contract_scoped_success_preserves_all_evidence(scoped_native_contract):
    observed = local_acceptance._validate_native_contract(**scoped_native_contract)

    assert observed == {
        "server_version": local_acceptance.EXPECTED_NATIVE_MCP_VERSION,
        "health_schema": local_acceptance.EXPECTED_HEALTH_SCHEMA,
        "tier_model": "3_repository_plus_3_global",
        "repository_tier_filters": ["all", "core", "episodic", "archival", "source"],
        "global_tier_filters": ["all", "core", "episodic", "archival"],
        "global_context_mode": "session_bootstrap",
        "global_context_delivery": "bounded_typed_records",
        "global_context_typed_records": "verified",
        "global_context_repository_memory_queried": False,
        "global_context_host_invocation": "instruction_guided_unverified",
        "conversation_context_status": "available",
        "conversation_context_query_source": "caller_current_request",
        "conversation_context_native_composition": "python_sidecar_exact_scope",
        "conversation_context_source_count": 4,
        "conversation_context_selected_sections": 2,
        "conversation_context_client_loaded": "not_tested",
        "conversation_context_behavior_accepted": "not_tested",
        "retrieval_modes": ["adaptive", "lexical", "associative"],
        "association_state": "empty",
        "retention_profile": "long_rotation",
        "workflow_schema": local_acceptance.WORKFLOW_CONTRACT["schema_version"],
        "workflow_profile": "research",
        "workflow_depth": local_acceptance.EXPECTED_RESEARCH_PROFILE["preset_value"],
        "workflow_source": "repository_shield_config",
        "hela_process_mode": "learn",
        "hela_process_matches_config": True,
        "evidence_profile": "forensic",
        "evidence_packet_max_bytes": local_acceptance.EXPECTED_FORENSIC_PROFILE[
            "max_bytes"
        ],
        "evidence_response_max_bytes": local_acceptance.EXPECTED_FORENSIC_PROFILE[
            "max_bytes"
        ]
        + local_acceptance.WORKFLOW_CONTRACT["evidence_packet"][
            "outer_envelope_allowance_bytes"
        ],
    }


@pytest.mark.parametrize(
    "surface", ["initialize_identity", "session.server", "status.server"]
)
@pytest.mark.parametrize(
    "field",
    [
        "name",
        "implementation",
        "version",
        "product_version",
        "mcp_protocol",
        "schemas",
        "build_provenance",
        "bound_repository",
    ],
)
def test_native_contract_rejects_identity_drift(scoped_native_contract, surface, field):
    _set_native_field(scoped_native_contract, f"{surface}.{field}", "foreign-or-stale")
    expected_surface = {
        "initialize_identity": "initialize",
        "session.server": "begin_session",
        "status.server": "get_memory_status",
    }[surface]

    with pytest.raises(
        RuntimeError, match=f"native {expected_surface} runtime identity"
    ):
        local_acceptance._validate_native_contract(**scoped_native_contract)


@pytest.mark.parametrize(
    "tool,message",
    [
        ("query_memory", "native MCP tier schemas are incomplete"),
        ("query_global_memory", "native MCP tier schemas are incomplete"),
        ("get_workflow_profile", "native workflow profile tool is missing"),
        ("get_global_context", "native typed global-context tool is missing"),
        ("begin_session", "native conversation-aware begin_session schema is missing"),
        *[
            (name, "native HeLa lifecycle tool surface is incomplete")
            for name in (
                "inspect_hela_lifecycle",
                "review_hela_lifecycle",
                "reverse_hela_lifecycle",
            )
        ],
        *[
            (name, "native HeLa consolidation tool surface is incomplete")
            for name in (
                "inspect_hela_consolidations",
                "propose_hela_consolidation",
                "review_hela_consolidation",
                "reverse_hela_consolidation",
            )
        ],
    ],
)
def test_native_contract_rejects_missing_tools(scoped_native_contract, tool, message):
    scoped_native_contract["tools"] = [
        entry for entry in scoped_native_contract["tools"] if entry["name"] != tool
    ]

    with pytest.raises(RuntimeError) as error:
        local_acceptance._validate_native_contract(**scoped_native_contract)
    assert str(error.value) == message


@pytest.mark.parametrize(
    "path,value,message",
    [
        *_rejection_cases(
            "native MCP tier schemas are incomplete",
            [
                ("tools.query_memory.inputSchema", {}),
                ("tools.query_memory.inputSchema.properties.tier.enum", None),
                ("tools.query_memory.inputSchema.properties.retrieval_mode.enum", None),
                ("tools.query_global_memory.inputSchema.properties.tier.enum", None),
            ],
        ),
        (
            "tools.query_memory.inputSchema.properties.tier.enum",
            ["all", "core", "episodic", "archival"],
            "repository tier filter drifted: ('all', 'core', 'episodic', 'archival')",
        ),
        (
            "tools.query_global_memory.inputSchema.properties.tier.enum",
            ["all", "core", "episodic", "archival", "source"],
            "global tier filter drifted: "
            "('all', 'core', 'episodic', 'archival', 'source')",
        ),
        (
            "tools.query_memory.inputSchema.properties.retrieval_mode.enum",
            ["lexical"],
            "repository retrieval modes drifted: ('lexical',)",
        ),
        (
            "tools.begin_session.inputSchema.properties",
            {"repo_scope": {}},
            "native conversation-aware begin_session schema is missing",
        ),
        (
            "tools.begin_session.inputSchema.properties.current_request.maxLength",
            999,
            "native current_request generated limit drifted",
        ),
        (
            "tools.review_hela_lifecycle.inputSchema.properties.decision.enum",
            ["retire"],
            "HeLa lifecycle review schema drifted: ('retire',)",
        ),
        (
            "tools.propose_hela_consolidation.inputSchema.properties.target.enum",
            ["episodic"],
            "HeLa consolidation target schema drifted: ('episodic',)",
        ),
        (
            "tools.review_hela_consolidation.inputSchema.properties.decision.enum",
            ["approve"],
            "HeLa consolidation review schema drifted: ('approve',)",
        ),
        (
            "session.session_storage",
            "persisted",
            "begin_session unexpectedly stores session content",
        ),
        *_rejection_cases(
            "native conversation-context composition is incomplete",
            [
                ("session.conversation_context.status", "unavailable"),
                ("session.conversation_context.retrieval_performed", 1),
                ("session.conversation_context.query_source", "saved_query"),
                ("session.conversation_context.query_text_stored", 0),
                ("session.conversation_context.native_composition", "unscoped"),
                ("session.conversation_context.packet.repo_scope", "foreign-repo"),
                *[
                    (f"session.conversation_context.packet.memory_boundary.{key}", 0)
                    for key in (
                        "durable_memory_written",
                        "original_sources_mutated",
                        "output_persisted",
                    )
                ],
            ],
        ),
        *_rejection_cases(
            "native typed session-bootstrap contract is incomplete",
            [
                ("session.global_context.mode", "on_demand"),
                ("session.global_context.retrieval_performed", 1),
                ("session.global_context.repository_memory_queried", 0),
                ("session.global_context.records", []),
            ],
        ),
        (
            "session.global_context.policy.enforcement.spawn_interception",
            0,
            "native global-context host boundary drifted",
        ),
        ("status.health_schema", 0, "native health schema drifted: 0"),
        ("status.tier_model", "four_tiers", "native tier model drifted: 'four_tiers'"),
        ("status.repository_tiers", {}, "native repository tier health is incomplete"),
        ("status.global_tiers", {}, "native global tier health is incomplete"),
        (
            "status.auxiliary_surfaces",
            {},
            "native auxiliary lifecycle accounting is incomplete",
        ),
        *_rejection_cases(
            "an auxiliary lifecycle file was misreported as a tier",
            [
                (f"status.auxiliary_surfaces.{surface}.tier", 0)
                for surface in ("work_journal", "project_patterns", "pattern_archive")
            ],
        ),
        *_rejection_cases(
            "native HeLa generated-state boundary is incomplete",
            [
                ("status.association_memory.tier", 0),
                ("status.association_memory.mode", "off"),
            ],
        ),
        *_rejection_cases(
            "native HeLa process learning reason is incomplete",
            [
                ("status.association_memory.association_retrieval_enabled", 1),
                ("status.association_memory.learning_enabled", 1),
                ("status.association_memory.learning_reason", "disabled"),
            ],
        ),
        (
            "status.association_memory.records_query_text",
            0,
            "native HeLa state privacy contract is incomplete",
        ),
        (
            "status.association_memory.retirement_policy",
            "automatic",
            "native HeLa retirement boundary is incomplete",
        ),
        (
            "status.association_memory.retention_profile",
            "short_rotation",
            "native HeLa retention profile is not long_rotation",
        ),
        (
            "status.hela_consolidation.promotion_automatic",
            0,
            "native HeLa consolidation review boundary is incomplete",
        ),
        *_rejection_cases(
            "native workflow profile report is missing",
            [("workflow_report", None), ("workflow_report", [])],
        ),
        *_rejection_cases(
            "native workflow/evidence report is incomplete",
            [
                ("workflow_report.workflow", None),
                ("workflow_report.evidence_packet", []),
            ],
        ),
        ("workflow_report.workflow.schema", 0, "native workflow schema drifted"),
        *_rejection_cases(
            "native Research workflow resolution drifted",
            [
                ("workflow_report.workflow.depth", 0),
                ("workflow_report.workflow.profile.id", "exploratory"),
                ("workflow_report.workflow.effective.retrieval_mode", "adaptive"),
                ("workflow_report.workflow.source", "global_config"),
                ("workflow_report.workflow.mutation_permission", "automatic"),
            ],
        ),
        *[
            pytest.param(
                f"workflow_report.workflow.effective.{key}",
                None,
                f"native Research control drifted: {key}",
                id=f"research-control-{key}",
            )
            for key in local_acceptance.EXPECTED_RESEARCH_PROFILE["settings"]
            if key != "retrieval_mode"
        ],
        *_rejection_cases(
            "native Research HeLa process status drifted",
            [
                (f"workflow_report.workflow.process_retrieval.{key}", None)
                for key in (
                    "configured_mode",
                    "observed_mode",
                    "matches_config",
                    "restart_required",
                    "association_retrieval_enabled",
                    "learning_enabled",
                    "learning_reason",
                )
            ],
        ),
        *_rejection_cases(
            "native Forensic evidence budget drifted",
            [
                ("workflow_report.evidence_packet.percent", 99),
                ("workflow_report.evidence_packet.profile.id", "standard"),
                ("workflow_report.evidence_packet.max_bytes", 1),
                ("workflow_report.evidence_packet.max_response_bytes", 1),
            ],
        ),
        ("session.workflow", {}, "native begin_session workflow report drifted"),
        ("status.workflow", {}, "native status workflow report drifted"),
        (
            "session.evidence_packet",
            {},
            "native begin_session evidence budget report drifted",
        ),
        ("status.evidence_packet", {}, "native status evidence budget report drifted"),
        (
            "session.evidence_packet_max_bytes",
            1,
            "begin_session compatibility evidence cap drifted",
        ),
        *_rejection_cases(
            "workflow separation contract is incomplete",
            [
                ("workflow_report.separation.evidence_depth_independent", 1),
                ("workflow_report.separation.mutation_permission_independent", 1),
            ],
        ),
    ],
)
def test_native_contract_rejects_field_drift(
    scoped_native_contract, path, value, message
):
    _set_native_field(scoped_native_contract, path, value)

    with pytest.raises(RuntimeError) as error:
        local_acceptance._validate_native_contract(**scoped_native_contract)
    assert str(error.value) == message


@pytest.mark.parametrize(
    "path,value,error_type,message",
    [
        ("tools.review_hela_lifecycle.inputSchema", {}, KeyError, "'properties'"),
        (
            "tools.propose_hela_consolidation.inputSchema.properties.target.enum",
            None,
            TypeError,
            "'NoneType' object is not iterable",
        ),
        (
            "session.conversation_context.packet",
            None,
            AttributeError,
            "'NoneType' object has no attribute 'get'",
        ),
        (
            "status.repository_tiers",
            None,
            TypeError,
            "'NoneType' object is not iterable",
        ),
    ],
)
def test_native_contract_preserves_malformed_input_errors(
    scoped_native_contract, path, value, error_type, message
):
    _set_native_field(scoped_native_contract, path, value)

    with pytest.raises(error_type) as error:
        local_acceptance._validate_native_contract(**scoped_native_contract)
    assert str(error.value) == message


def test_native_contract_preserves_validation_order(scoped_native_contract):
    arguments = scoped_native_contract
    arguments["tools"] = []
    arguments["session"]["session_storage"] = "persisted"
    arguments["status"]["health_schema"] = 0
    arguments["workflow_report"] = None

    with pytest.raises(RuntimeError, match="native MCP tier schemas are incomplete"):
        local_acceptance._validate_native_contract(**arguments)
    arguments["tools"] = _native_contract_arguments()["tools"]
    with pytest.raises(RuntimeError, match="begin_session unexpectedly stores"):
        local_acceptance._validate_native_contract(**arguments)
    arguments["session"]["session_storage"] = "none"
    with pytest.raises(RuntimeError, match="native health schema drifted: 0"):
        local_acceptance._validate_native_contract(**arguments)
    arguments["status"]["health_schema"] = local_acceptance.EXPECTED_HEALTH_SCHEMA
    with pytest.raises(RuntimeError, match="native workflow profile report is missing"):
        local_acceptance._validate_native_contract(**arguments)


def test_native_contract_unscoped_call_keeps_optional_checks_optional(
    scoped_native_contract,
):
    scoped_native_contract["expected_repository"] = None
    scoped_native_contract["initialize_identity"] = None
    scoped_native_contract["workflow_report"] = None
    scoped_native_contract["session"]["server"] = None
    scoped_native_contract["status"]["server"] = None
    scoped_native_contract["session"]["conversation_context"] = {}

    observed = local_acceptance._validate_native_contract(**scoped_native_contract)

    assert "workflow_schema" not in observed
    assert observed["conversation_context_status"] is None
    assert observed["conversation_context_client_loaded"] == "not_tested"
    assert observed["conversation_context_behavior_accepted"] == "not_tested"


def test_native_contract_ignores_non_tool_entries_and_uses_last_named_schema(
    scoped_native_contract,
):
    tools = scoped_native_contract["tools"]
    tools.insert(0, {"name": "query_memory", "inputSchema": {}})
    tools.extend([None, "not-a-tool", 1])

    observed = local_acceptance._validate_native_contract(**scoped_native_contract)

    assert observed["repository_tier_filters"][-1] == "source"
