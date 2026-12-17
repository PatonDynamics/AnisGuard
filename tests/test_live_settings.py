"""Scoped transaction and immutable observation boundaries for live settings."""

import concurrent.futures
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from anisguard.core import live_settings as live
from anisguard.platform import deployment_transaction as files


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "project"
    (repo / ".agents/memory").mkdir(parents=True)
    for name in ("core_memory", "episodic_memory", "archival_memory"):
        (repo / f".agents/memory/{name}.md").write_text("protected memory\n")
    (repo / ".agents/shield_config.json").write_text(
        json.dumps({"workflow_depth": 70, "owner_key": {"preserved": True}})
    )
    return repo


def apply_patch(repo, patch):
    preview = live.preview(repo, patch)
    return live.apply(repo, preview, preview["preview_id"])


def test_snapshot_is_immutable_and_one_operation_survives_later_apply(project):
    old = live.capture(project)
    with pytest.raises(TypeError):
        old.values["workflow_depth"] = 20
    outcome = apply_patch(project, {"workflow_depth": 30})
    new = live.capture(project)
    assert old.values["workflow_depth"] == 70
    assert new.values["workflow_depth"] == 30
    assert new.source_hash != old.source_hash and new.revision == 1
    assert outcome["saved"]["source_hash"] == new.source_hash
    assert not outcome["client_accepted"]
    receipt = json.loads((Path(outcome["receipt_dir"]) / "receipt.json").read_text())
    assert receipt["state"] == "applied"
    assert receipt["operation"] == "live_workspace_settings"
    assert len(receipt["files"]) == 1
    data = json.loads((project / ".agents/shield_config.json").read_text())
    assert data["owner_key"] == {"preserved": True}


def test_apply_refuses_shared_validator_source_drift(project, tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    sources = live._sources(live.ROOT)
    assert "anisguard/platform/settings_state.py" in sources
    for name in sources:
        target = runtime / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(live.ROOT / name, target)
    monkeypatch.setattr(live, "ROOT", runtime)
    preview = live.preview(project, {"workflow_depth": 30})
    config = project / ".agents/shield_config.json"
    before = config.read_bytes()
    validator = runtime / "anisguard/platform/settings_state.py"
    validator.write_bytes(validator.read_bytes() + b"\n# changed after preview\n")
    with pytest.raises(ValueError, match="changed since preview"):
        live.apply(project, preview, preview["preview_id"])
    assert config.read_bytes() == before


def test_scope_memory_retention_and_saved_template_are_preserved(project, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    saved = tmp_path / "preferences.json"
    saved.write_text('{"workflow":{"depth":90},"slider-context":"80"}')
    memory = {p: p.read_bytes() for p in (project / ".agents/memory").iterdir()}
    before_template = saved.read_bytes()
    patch = live.saved_patch(saved)
    preview = live.preview(project, patch)
    with pytest.raises(ValueError, match="exact project"):
        live.apply(other, preview, preview["preview_id"])
    result = live.apply(project, preview, preview["preview_id"])
    assert result["memory_changes"] == "none"
    assert live.capture(project).values["workflow_depth"] == 90
    assert live.capture(other).revision == 0
    assert saved.read_bytes() == before_template
    assert {p: p.read_bytes() for p in memory} == memory


def test_rapid_changes_revision_and_stale_ack(project):
    first = live.capture(project)
    ackdir = project / ".agents/working/live-settings-consumers"
    ackdir.mkdir(parents=True)
    (ackdir / "native-123-session.json").write_text(
        json.dumps(
            {
                "repo_scope": str(project),
                "source_hash": first.source_hash,
                "effective": {"workflow_depth": 70},
                "operation_success": True,
            }
        )
    )
    for depth in (30, 90, 10, 50):
        apply_patch(project, {"workflow_depth": depth})
    report = live.inspect(project)
    assert report["saved"]["project"][live.REVISION] == 4
    assert report["effective"]["values"]["workflow_depth"] == 50
    assert report["clients"][0]["configuration_state"] == "superseded"


def test_two_simultaneous_previews_refuse_drift_then_preserve_both_changes(project):
    previews = [
        live.preview(project, patch)
        for patch in ({"query_branches": 2}, {"context_limit_percent": 80})
    ]

    def attempt(p):
        try:
            return live.apply(project, p, p["preview_id"])
        except ValueError as exc:
            return str(exc)

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt, previews))
    assert sum(isinstance(r, dict) for r in results) == 1
    refused = next(i for i, r in enumerate(results) if isinstance(r, str))
    assert "review again" in results[refused]
    apply_patch(project, previews[refused]["patch"])
    values = live.capture(project).values
    assert values["query_branches"] == 2 and values["context_limit_percent"] == 80


@pytest.mark.parametrize(
    "patch",
    [
        {"workflow_depth": True},
        {"query_branches": 1000},
        {"context_limit_percent": -1},
        {"evidence_selection_mode": "magic"},
        {"continuity_packet_max_bytes": 9999999},
        {"global_context_mode": "all"},
        {"provider_reasoning_effort": "high"},
        {"max_active_episodes": 0},
        {"memory_tier_policy": "foreign"},
        {},
    ],
)
def test_invalid_or_protected_control_never_mutates(project, patch):
    path = project / ".agents/shield_config.json"
    before = path.read_bytes()
    with pytest.raises(ValueError):
        live.preview(project, patch)
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "raw",
    [
        b'{"query_branches":2,"query_branches":3}',
        b'{"live_settings_revision":true}',
        b"[]",
        b"{",
    ],
)
def test_invalid_existing_config_fails_closed(project, raw):
    path = project / ".agents/shield_config.json"
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        live.capture(project)
    with pytest.raises(ValueError):
        live.preview(project, {"workflow_depth": 30})
    assert path.read_bytes() == raw


@pytest.mark.parametrize(
    "field,value",
    [
        ("workflow_depth", True),
        ("query_branches", 1000),
        ("global_context_mode", "all"),
        (live.REVISION, 2**31),
    ],
)
def test_live_consumer_refuses_invalid_applied_values_without_rewriting(
    project, field, value
):
    path = project / ".agents/shield_config.json"
    config = json.loads(path.read_text())
    config[field] = value
    raw = json.dumps(config).encode()
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        live.capture(project)
    with pytest.raises(ValueError):
        live.preview(project, {"context_limit_percent": 75})
    assert path.read_bytes() == raw


def test_symlink_target_refused_and_foreign_helper_scope_refused(project, tmp_path):
    link = tmp_path / "linked"
    link.symlink_to(project, target_is_directory=True)
    with pytest.raises(ValueError, match="Linked"):
        live.preview(link, {"workflow_depth": 30})
    helper = live.ROOT / "scripts/live_settings.py"
    request = json.dumps(
        {
            "operation": "preview",
            "repo_scope": str(tmp_path),
            "patch": {"workflow_depth": 30},
        }
    )
    process = subprocess.run(
        [sys.executable, str(helper), "--repo", str(project)],
        input=request,
        capture_output=True,
        text=True,
    )
    assert process.returncode == 1 and not json.loads(process.stdout)["success"]


def test_recoverable_reverse_refuses_later_drift(project):
    path = project / ".agents/shield_config.json"
    before = path.read_bytes()
    applied = apply_patch(project, {"workflow_depth": 30})
    options = {
        "operation": "live_workspace_settings",
        "recovery": live.RECOVERY,
        "project_files": (".agents/shield_config.json",),
        "global_files": (),
    }
    preview = files.reverse(project, applied["receipt_dir"], **options)
    files.reverse(project, applied["receipt_dir"], preview["preview_id"], **options)
    assert path.read_bytes() == before
    second = apply_patch(project, {"workflow_depth": 50})
    apply_patch(project, {"context_limit_percent": 80})
    with pytest.raises(ValueError, match="Changed after apply"):
        files.reverse(project, second["receipt_dir"], **options)


def test_exact_receipt_reverse_is_scoped_mixed_safe_and_fresh_process_visible(
    project, tmp_path
):
    other = tmp_path / "other-project"
    (other / ".agents").mkdir(parents=True)
    (other / ".agents/shield_config.json").write_text(
        '{"other_project":true,"workflow_depth":90}\n'
    )
    path = project / ".agents/shield_config.json"
    before = path.read_bytes()
    other_before = (other / ".agents/shield_config.json").read_bytes()

    applied = apply_patch(project, {"workflow_depth": 30})
    receipt_id = applied["receipt_id"]
    preview = live.preview_reverse(project, receipt_id)
    with pytest.raises(ValueError, match="exact project"):
        live.reverse(other, preview, preview["preview_id"])
    reversed_result = live.reverse(project, preview, preview["preview_id"])

    assert reversed_result["reversed"] is True
    assert path.read_bytes() == before
    assert (other / ".agents/shield_config.json").read_bytes() == other_before
    receipt = json.loads((Path(applied["receipt_dir"]) / "receipt.json").read_text())
    assert receipt["state"] == "reversed"
    displaced = list(Path(applied["receipt_dir"]).glob("reverse-*/0"))
    assert len(displaced) == 1
    assert json.loads(displaced[0].read_text())["workflow_depth"] == 30
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from anisguard.core import live_settings; import sys; print(live_settings.capture(sys.argv[1]).values['workflow_depth'])",
            str(project),
        ],
        cwd=live.ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "70"


def test_reverse_preview_and_apply_refuse_target_drift_and_wrong_receipt(project):
    applied = apply_patch(project, {"workflow_depth": 30})
    receipt_id = applied["receipt_id"]
    with pytest.raises(ValueError, match="exact live-settings receipt ID"):
        live.preview_reverse(project, "../foreign")
    preview = live.preview_reverse(project, receipt_id)
    path = project / ".agents/shield_config.json"
    path.write_text(json.dumps({"workflow_depth": 30, "external_owner_key": "keep"}))
    drifted = path.read_bytes()
    with pytest.raises(ValueError, match="Changed after apply"):
        live.reverse(project, preview, preview["preview_id"])
    assert path.read_bytes() == drifted


def test_ack_limits_and_foreign_records_are_not_treated_as_acceptance(project):
    directory = project / ".agents/working/live-settings-consumers"
    directory.mkdir(parents=True)
    for i in range(live.MAX_ACKS + 4):
        (directory / f"native-{i}-session.json").write_text('{"repo_scope":"/foreign"}')
    report = live.inspect(project)
    assert not report["clients"]
    assert report["acknowledgement_coverage"]["omitted"]
    assert len(report["acknowledgement_coverage"]["failures"]) == live.MAX_ACKS
    assert not report["client_accepted"]


def test_ack_separates_current_source_failed_operation_and_pid_observation(project):
    snapshot = live.capture(project)
    directory = project / ".agents/working/live-settings-consumers"
    directory.mkdir(parents=True)
    (directory / "native-999999999-session.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "repo_scope": str(project),
                "source_hash": snapshot.source_hash,
                "live_settings_revision": snapshot.revision,
                "config_valid": True,
                "operation_success": False,
                "effective": snapshot.public()["values"],
                "pid": 999999999,
            }
        )
    )
    client = live.inspect(project)["clients"][0]
    assert client["source_state"] == client["configuration_state"] == "current"
    assert client["operation_state"] == "failed"
    assert client["process_alive"] is False
    assert client["process_observation"] == "pid_not_observed"
    assert not live.inspect(project)["client_accepted"]


def test_missing_source_hash_is_unknown_even_when_project_config_is_missing(project):
    (project / ".agents/shield_config.json").unlink()
    directory = project / ".agents/working/live-settings-consumers"
    directory.mkdir(parents=True)
    (directory / "native-42-missing-hash.json").write_text(
        json.dumps({"repo_scope": str(project), "effective": {}})
    )
    client = live.inspect(project)["clients"][0]
    assert client["source_state"] == client["configuration_state"] == "unknown"
    assert client["operation_state"] == "unknown"


def test_malformed_ack_fields_are_reported_and_recovery_failures_are_visible(
    project, tmp_path
):
    directory = project / ".agents/working/live-settings-consumers"
    directory.mkdir(parents=True)
    (directory / "native-12-invalid.json").write_text(
        json.dumps(
            {
                "repo_scope": str(project),
                "schema_version": True,
                "operation_success": "false",
            }
        )
    )
    report = live.inspect(project)
    assert not report["clients"]
    assert (
        "Unsupported client acknowledgement schema"
        in report["acknowledgement_coverage"]["failures"][0]["error"]
    )

    recovery = project / live.RECOVERY
    recovery.mkdir()
    (recovery / ("a" * 32)).write_text("not a receipt")
    report = live.inspect(project)
    assert report["recovery_receipts"]["available"]
    assert report["recovery_receipts"]["failures"]
    assert not report["recovery_receipts"]["receipt_ids"]


def test_unavailable_recovery_path_does_not_hide_settings_report(project, tmp_path):
    foreign = tmp_path / "foreign-recovery"
    foreign.mkdir()
    (project / live.RECOVERY).symlink_to(foreign, target_is_directory=True)
    report = live.inspect(project)
    assert report["success"]
    assert report["recovery_receipts"]["available"] is False
    assert report["recovery_receipts"]["failures"]
