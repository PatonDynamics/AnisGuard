import os
from pathlib import Path

import pytest

from anisguard.platform import guided_journey


def _capability_report(client_id="antigravity"):
    return {
        "evidence_ladder": [
            "configured",
            "process_observed",
            "protocol_responsive",
            "client_loaded",
            "build_package_provenance",
            "behavior_accepted",
        ],
        "build_package_provenance": {
            "package_verified": False,
            "package_state": "not_tested_no_package_built_by_read_only_probe",
        },
        "fresh_client_acceptance_task": "T702",
        "clients": [
            {
                "id": client_id,
                "configured": {"state": "verified_exact_scope"},
                "version": {"state": "observed", "current_version": "1.2.3"},
                "process_observed": {"state": "not_observed"},
                "protocol_responsive": {"state": "not_tested"},
                "client_loaded": {"state": "not_tested"},
                "behavior_accepted": {"state": "not_tested"},
            }
        ],
    }


def test_project_map_is_bounded_metadata_only_and_marks_special_entries(tmp_path):
    repo = tmp_path / "Map repo"
    repo.mkdir()
    (repo / "source").mkdir()
    (repo / "source" / "app.py").write_text("raise AssertionError('must not read')")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "ignored.js").write_text("ignored")
    (repo / "AGENTS.md").write_text("instructions")
    (repo / "linked").symlink_to(repo / "source", target_is_directory=True)
    if hasattr(os, "mkfifo"):
        os.mkfifo(repo / "events.pipe")

    result = guided_journey.build_project_map(repo, show_ignored=True)

    entries = {item["path"]: item for item in result["entries"]}
    assert result["read_only"] is True
    assert result["file_contents_read"] is False
    assert entries["AGENTS.md"]["anisguard_surface"] == "repository_instructions"
    assert entries["linked"]["scan_state"] == "skipped_symlink"
    assert entries["node_modules"]["scan_state"] == "excluded_by_policy"
    assert "node_modules/ignored.js" not in entries
    if hasattr(os, "mkfifo"):
        assert entries["events.pipe"]["scan_state"] == "skipped_special"


def test_project_map_depth_and_entry_limits_are_explicit(tmp_path):
    repo = tmp_path / "repo"
    (repo / "one" / "two").mkdir(parents=True)
    (repo / "one" / "two" / "three.txt").write_text("three")
    for index in range(5):
        (repo / f"item-{index}.txt").write_text(str(index))

    depth = guided_journey.build_project_map(repo, maximum_depth=1)
    limited = guided_journey.build_project_map(repo, maximum_entries=3)

    assert depth["truncated"] is True
    assert depth["truncation_reason"] == "depth_limit"
    assert all(item["depth"] <= 1 for item in depth["entries"])
    assert limited["truncated"] is True
    assert limited["truncation_reason"] == "entry_limit"
    assert limited["scanned_entries"] == 3


def test_project_map_refuses_invalid_limits_and_missing_scope(tmp_path):
    with pytest.raises(guided_journey.GuidedJourneyError):
        guided_journey.build_project_map(tmp_path / "missing")
    with pytest.raises(guided_journey.GuidedJourneyError):
        guided_journey.build_project_map(tmp_path, maximum_entries=0)


def test_client_preview_preserves_unicode_spaces_and_evidence(monkeypatch, tmp_path):
    repo = tmp_path / "- option's 日本語 repo"
    repo.mkdir()
    executable = tmp_path / "client executable"
    executable.write_text("client")
    executable.chmod(0o755)

    monkeypatch.setattr(
        guided_journey,
        "_resolve_launch",
        lambda client_id, exact_repo, system: {
            "label": "Antigravity",
            "argv": [str(executable), str(exact_repo)],
            "executables": [guided_journey._file_identity(str(executable))],
            "adapter": "direct_workspace_argument",
        },
    )
    preview = guided_journey.build_client_launch_preview(
        repo,
        "antigravity",
        system="linux",
        capability_report=_capability_report(),
    )

    assert preview["available"] is True
    assert preview["shell"] is False
    assert preview["argv"] == [str(executable), str(repo.resolve())]
    assert preview["configuration"]["state"] == "verified_exact_scope"
    assert preview["evidence_ladder"]["protocol_responsive"]["state"] == "not_tested"
    assert preview["environment_additions"] == []
    assert preview["environment_removals"] == ["ELECTRON_RUN_AS_NODE"]
    assert preview["process_observation_seconds"] == 1.0
    assert preview["display_command"].startswith("env -u ELECTRON_RUN_AS_NODE ")


def test_unavailable_client_preview_never_installs_or_mutates(monkeypatch, tmp_path):
    monkeypatch.setattr(
        guided_journey,
        "_resolve_launch",
        lambda *_args: (_ for _ in ()).throw(
            guided_journey.GuidedJourneyError("Executable was not observed")
        ),
    )
    result = guided_journey.build_client_launch_preview(
        tmp_path, "antigravity", capability_report=_capability_report()
    )
    assert result["available"] is False
    assert result["mutation_performed"] is False
    assert "made no installation or config change" in result["installation_guidance"]


def test_launch_requires_exact_ack_and_rechecks_executable(monkeypatch, tmp_path):
    executable = tmp_path / "client"
    executable.write_text("v1")
    executable.chmod(0o755)
    preview = {
        "available": True,
        "preview_id": "client-launch-test",
        "client_id": "antigravity",
        "repo_scope": str(tmp_path),
        "working_directory": str(tmp_path),
        "platform": "linux",
        "argv": [str(executable), str(tmp_path)],
        "resolved_executables": [guided_journey._file_identity(str(executable))],
        "environment_removals": ["ELECTRON_RUN_AS_NODE"],
        "process_observation_seconds": 1.0,
    }
    with pytest.raises(guided_journey.GuidedJourneyError, match="acknowledgement"):
        guided_journey.launch_client(preview, "wrong")

    executable.write_text("a changed executable")
    with pytest.raises(guided_journey.GuidedJourneyError, match="identity changed"):
        guided_journey.launch_client(preview, preview["preview_id"])


def test_launch_uses_argv_shell_false_and_keeps_loaded_evidence_pending(
    monkeypatch, tmp_path
):
    executable = tmp_path / "client"
    executable.write_text("v1")
    executable.chmod(0o755)
    preview = {
        "available": True,
        "preview_id": "client-launch-test",
        "client_id": "antigravity",
        "repo_scope": str(tmp_path),
        "working_directory": str(tmp_path),
        "platform": "linux",
        "argv": [str(executable), str(tmp_path)],
        "resolved_executables": [guided_journey._file_identity(str(executable))],
        "environment_removals": ["ELECTRON_RUN_AS_NODE"],
        "process_observation_seconds": 1.0,
    }
    observed = {}

    class FakeProcess:
        pid = 1234

        @staticmethod
        def poll():
            return None

    def fake_popen(argv, **options):
        observed["argv"] = argv
        observed["options"] = options
        return FakeProcess()

    monkeypatch.setenv("ELECTRON_RUN_AS_NODE", "1")
    monkeypatch.setenv("ANISGUARD_TEST_PRESERVED", "yes")
    result = guided_journey.launch_client(
        preview,
        preview["preview_id"],
        popen=fake_popen,
        sleeper=lambda _seconds: None,
    )

    assert observed["argv"] == preview["argv"]
    assert observed["options"]["shell"] is False
    assert observed["options"]["cwd"] == str(tmp_path)
    assert "ELECTRON_RUN_AS_NODE" not in observed["options"]["env"]
    assert observed["options"]["env"]["ANISGUARD_TEST_PRESERVED"] == "yes"
    assert result["process_observed"] is True
    assert result["process_exit_code"] is None
    assert (
        result["evidence_ladder"]["client_loaded"] == "not_tested_requires_fresh_client"
    )


def test_launch_does_not_report_immediate_exit_as_running(tmp_path):
    executable = tmp_path / "client"
    executable.write_text("v1")
    executable.chmod(0o755)
    preview = {
        "available": True,
        "preview_id": "client-launch-test",
        "client_id": "antigravity",
        "repo_scope": str(tmp_path),
        "working_directory": str(tmp_path),
        "platform": "linux",
        "argv": [str(executable), str(tmp_path)],
        "resolved_executables": [guided_journey._file_identity(str(executable))],
        "environment_removals": ["ELECTRON_RUN_AS_NODE"],
        "process_observation_seconds": 1.0,
    }

    class ExitedProcess:
        pid = 1234

        @staticmethod
        def poll():
            return 9

    result = guided_journey.launch_client(
        preview,
        preview["preview_id"],
        popen=lambda *_args, **_options: ExitedProcess(),
        sleeper=lambda _seconds: None,
    )

    assert result["process_observed"] is False
    assert result["pid"] is None
    assert result["process_exit_code"] == 9
    assert result["evidence_ladder"]["process_observed"] == "not_observed"


def test_health_report_keeps_unknown_evidence_and_compaction_unavailable(
    monkeypatch, tmp_path
):
    repo = tmp_path / "repo"
    repo.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(
        guided_journey.client_capability,
        "build_report",
        lambda *_args, **_kwargs: _capability_report(),
    )
    monkeypatch.setattr(
        guided_journey,
        "_continuity_health",
        lambda *_args: {
            "state": "no_sources_found",
            "source_count": 0,
            "source_count_by_client": {"codex": 0, "antigravity": 0},
            "newest_by_client": {"codex": None, "antigravity": None},
            "truncated": False,
            "source_content_read": False,
            "selected_section_count": None,
            "packet_bytes": None,
            "sample_state": "not_sampled_in_health_refresh",
        },
    )
    monkeypatch.setattr(
        guided_journey.working_set,
        "inspect_working_set",
        lambda *_args, **_kwargs: {
            "success": True,
            "state": "absent",
            "recovery_required": False,
        },
    )
    monkeypatch.setattr(
        guided_journey,
        "estimate_repository_context",
        lambda *_args, **_kwargs: {"aggregate_only": True},
    )

    report = guided_journey.build_health_report(
        repo,
        base_dir=Path(__file__).resolve().parents[1],
        state_root=state,
        home=tmp_path,
        config={"slider-context": 20, "workflow": {"depth": 0}},
    )

    assert (
        report["retrieval_controls"]["workflow"]["effective_settings"][
            "hela_process_mode"
        ]
        == "off"
    )
    assert (
        report["retrieval_controls"]["restart_need"]
        == "required_after_deploy_for_hela_process_change"
    )
    client = report["client_evidence"]["clients"][0]
    assert report["read_only"] is True
    assert client["protocol_responsive"]["state"] == "not_tested"
    assert client["client_loaded"]["state"] == "not_tested"
    assert report["continuity"]["sample_state"] == "not_sampled_in_health_refresh"
    assert report["context_accounting"]["provider_reported_usage"]["state"] == (
        "unavailable_no_exact_workspace_codex_session"
    )
    assert report["context_accounting"]["client_compaction"]["state"] == (
        "unavailable_no_exact_workspace_codex_session"
    )


def test_health_report_surfaces_a_contradictory_stale_frontier(monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    state = tmp_path / "state"
    repo.mkdir()
    state.mkdir()
    monkeypatch.setattr(
        guided_journey.client_capability,
        "build_report",
        lambda *_args, **_kwargs: _capability_report(),
    )
    monkeypatch.setattr(
        guided_journey,
        "_continuity_health",
        lambda *_args: {
            "state": "no_sources_found",
            "source_count": 0,
            "source_count_by_client": {"codex": 0, "antigravity": 0},
            "newest_by_client": {"codex": None, "antigravity": None},
            "truncated": False,
            "source_content_read": False,
            "selected_section_count": None,
            "packet_bytes": None,
            "sample_state": "not_sampled_in_health_refresh",
        },
    )
    alignment = {
        "state": "contradictory_stale",
        "current_task": "T705",
        "conflicting_completed_tasks": ["T704"],
        "frontier_guidance_usable": False,
        "reason": "Active frontier guidance references completed task T704.",
    }
    monkeypatch.setattr(
        guided_journey.working_set,
        "inspect_working_set",
        lambda *_args, **_kwargs: {
            "success": True,
            "state": "contradictory_stale",
            "effective_expired": False,
            "recovery_required": False,
            "canonical_alignment": alignment,
        },
    )
    monkeypatch.setattr(
        guided_journey,
        "estimate_repository_context",
        lambda *_args, **_kwargs: {"aggregate_only": True},
    )

    report = guided_journey.build_health_report(
        repo,
        base_dir=Path(__file__).resolve().parents[1],
        state_root=state,
        home=tmp_path,
        config={"slider-context": 20},
    )

    assert report["auxiliary"]["working_frontier"]["canonical_alignment"] == alignment
    assert report["attention"][0] == {
        "id": "working_frontier_contradictory_stale",
        "severity": "warning",
        "message": "Active frontier guidance references completed task T704.",
    }


def test_health_report_preserves_observed_codex_usage_provenance(monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    state = tmp_path / "state"
    repo.mkdir()
    state.mkdir()
    (repo / "AGENTS.md").write_text("rules")
    observed = {
        "provider_reported_usage": {
            "state": "observed_codex_session_log",
            "value": {"cumulative_input_tokens": 1200},
            "billing_claim": False,
        },
        "client_context_pressure": {
            "state": "observed_codex_session_log",
            "value": {
                "active_total_tokens": 250,
                "model_context_window": 1000,
                "active_window_share": 0.25,
            },
        },
        "client_compaction": {
            "state": "observed_codex_session_log",
            "value": {"compaction_events": 2},
            "causation_claim": False,
        },
    }
    monkeypatch.setattr(
        guided_journey.client_capability,
        "build_report",
        lambda *_args, **_kwargs: _capability_report("codex"),
    )
    monkeypatch.setattr(
        guided_journey,
        "_continuity_health",
        lambda *_args: {
            "state": "sources_available",
            "source_count": 1,
            "source_count_by_client": {"codex": 1, "antigravity": 0},
            "newest_by_client": {"codex": "2026-09-10T06:00:00Z", "antigravity": None},
            "truncated": False,
            "source_content_read": False,
            "selected_section_count": None,
            "packet_bytes": None,
            "sample_state": "not_sampled_in_health_refresh",
        },
    )
    monkeypatch.setattr(
        guided_journey.working_set,
        "inspect_working_set",
        lambda *_args, **_kwargs: {
            "success": True,
            "state": "absent",
            "recovery_required": False,
        },
    )
    monkeypatch.setattr(
        guided_journey,
        "estimate_repository_context",
        lambda *_args, **_kwargs: {"aggregate_only": True},
    )
    monkeypatch.setattr(
        guided_journey.audit_codex_session_context,
        "workspace_context_accounting",
        lambda *_args, **_kwargs: observed,
    )

    report = guided_journey.build_health_report(
        repo,
        base_dir=Path(__file__).resolve().parents[1],
        state_root=state,
        home=tmp_path,
        config={"slider-context": 20},
    )

    assert report["context_accounting"] == {
        "local_estimate": {"aggregate_only": True},
        "local_retrieval_aggregate": {
            "queries": 0,
            "uncompressed_bytes": 0,
            "compressed_bytes": 0,
            "compression_delta_estimated_tokens": 0,
            "state": "no_recorded_local_queries",
        },
        **observed,
    }
