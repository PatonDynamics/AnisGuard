"""Settings readback must preserve files and separate disk from process proof."""

import json
from pathlib import Path

import pytest

from anisguard.core import workflow_profiles
from anisguard.platform import settings_state as state

BASE = Path(__file__).resolve().parents[1]


def fixture(tmp_path, mode="learn"):
    repo = tmp_path / "project"
    (repo / ".agents").mkdir(parents=True)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"slider-context": "50", "workflow": {"depth": 70}}))
    values = state.saved_values(
        json.loads(config.read_text()),
        str(BASE),
        workflow_profiles.load_workflow_contract(),
    )
    values["hela_process_mode"] = mode
    (repo / ".agents/shield_config.json").write_text(json.dumps(values))
    return repo, config


def worker(proc, pid, repo, executable, mode="learn", extra=b""):
    child = proc / str(pid)
    child.mkdir(parents=True)
    (child / "exe").symlink_to(executable)
    (child / "stat").write_bytes(
        f"{pid} (gem-core) ".encode() + b" ".join([b"0"] * 19 + [b"42"] + [b"0"] * 4)
    )
    (child / "cmdline").write_bytes(str(executable).encode() + b"\0mcp\0")
    (child / "environ").write_bytes(
        b"ANISGUARD_REPO_ROOT="
        + str(repo).encode()
        + b"\0ANISGUARD_HELA_MODE="
        + mode.encode()
        + b"\0"
        + extra
    )
    return child


def test_saved_applied_comparison_is_exact_read_only_and_bounded(tmp_path):
    repo, config = fixture(tmp_path)
    paths = [config, repo / ".agents/shield_config.json"]
    before = {p: p.read_bytes() for p in paths}
    report = state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")
    assert all(row["comparison"] == "matches" for row in report["rows"])
    assert report["running"]["state"] == "unavailable"
    assert report["restart_required"] is None
    assert not report["client_loaded"] and not report["protocol_verified"]
    assert {p: p.read_bytes() for p in paths} == before
    assert len(list(repo.rglob("*"))) == 2


def test_changed_mode_including_off_requires_existing_worker_restart(tmp_path):
    repo, config = fixture(tmp_path, "off")
    binary = tmp_path / "gem-core"
    binary.write_text("native")
    proc = tmp_path / "proc"
    worker(proc, 123, repo, binary, extra=b"PRIVATE_TOKEN=never-return-this\0")
    observed = state.observe_workers(repo, binary, proc)
    assert observed["state"] == "observed"
    assert observed["workers"][0]["hela_mode"] == "learn"
    rows = [{"comparison": "matches"}]
    guidance, restart = state._guidance(rows, [], observed, "off")
    assert restart is True
    assert "restart" in " ".join(guidance)
    assert "never-return-this" not in json.dumps(observed)
    assert state._guidance(rows, [], observed, "learn")[1] is None


def test_foreign_index_and_replaced_workers_are_not_confused(tmp_path):
    repo, config = fixture(tmp_path)
    binary = tmp_path / "gem-core"
    binary.write_text("native")
    proc = tmp_path / "proc"
    worker(proc, 101, tmp_path / "foreign", binary)
    indexer = worker(proc, 102, repo, binary)
    (indexer / "cmdline").write_bytes(b"gem-core\0index\0")
    worker(proc, 103, repo, binary)
    replacement = tmp_path / "new"
    replacement.write_text("replacement")
    # A /proc exe link references the loaded inode after an atomic update.
    old = tmp_path / "old/gem-core"
    old.parent.mkdir()
    binary.rename(old)
    (proc / "103/exe").unlink()
    (proc / "103/exe").symlink_to(old)
    replacement.rename(binary)
    result = state.observe_workers(repo, binary, proc)
    assert [w["pid"] for w in result["workers"]] == [103]
    assert result["workers"][0]["runtime_matches"] is False
    assert state._guidance([], [], result, "learn")[1] is True


def test_bad_or_missing_files_never_become_matching_defaults(tmp_path):
    repo, config = fixture(tmp_path)
    shield = repo / ".agents/shield_config.json"
    shield.write_text('{"workflow_depth":70,"workflow_depth":30}')
    report = state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")
    assert report["applied"]["state"] == "unreadable"
    assert {r["comparison"] for r in report["rows"]} == {"unknown"}
    config.write_text("broken json")
    shield.unlink()
    report = state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")
    assert report["saved"]["state"] == "unreadable"
    assert report["applied"]["state"] == "missing"
    assert {r["comparison"] for r in report["rows"]} == {"unknown"}


def test_other_workspace_and_private_keys_do_not_leak(tmp_path):
    repo, config = fixture(tmp_path)
    other = tmp_path / "other"
    (other / ".agents").mkdir(parents=True)
    (other / ".agents/shield_config.json").write_text(
        '{"workflow_depth":10,"owner_secret":"not-in-report"}'
    )
    a = state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")
    b = state.build_report(other, BASE, config, proc_root=tmp_path / "no-proc")
    assert a["applied"]["values"]["workflow_depth"] == 70
    assert b["applied"]["values"]["workflow_depth"] == 10
    assert b["rows"][0]["comparison"] == "differs"
    assert "not-in-report" not in json.dumps(b)


@pytest.mark.parametrize("value", [True, 101, "bad", 1.5])
def test_invalid_saved_allowance_is_not_silently_defaulted(tmp_path, value):
    repo, config = fixture(tmp_path)
    config.write_text(json.dumps({"slider-context": value}))
    result = state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")
    assert result["saved"]["state"] == "unreadable"


def test_linked_project_config_is_unreadable(tmp_path):
    repo, config = fixture(tmp_path)
    shield = repo / ".agents/shield_config.json"
    shield.unlink()
    shield.symlink_to(config)
    assert (
        state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")[
            "applied"
        ]["state"]
        == "unreadable"
    )


def test_continuity_equal_cap_with_different_basis_requires_apply(tmp_path):
    repo, config = fixture(tmp_path)
    config.write_text(
        json.dumps(
            {
                "slider-context": "50",
                "workflow": {"depth": 70},
                "evidence-selection-mode": "auto",
                "continuity-packet-bytes": "49152",
            }
        )
    )
    report = state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")
    rows = {row["key"]: row for row in report["rows"]}
    assert rows["continuity_packet_max_bytes"]["comparison"] == "matches"
    assert rows["continuity_budget_source"]["comparison"] == "differs"
    assert rows["evidence_selection_mode"]["comparison"] == "differs"
    assert (
        report["applied"]["evidence_policy"]["continuity_source"]
        == "legacy_min_evidence_and_sampler"
    )
    assert not report["saved"]["evidence_policy"]["query_selection_observed"]


@pytest.mark.parametrize("value", [None, True, 1024.0, "8192", 1023, 65537])
def test_invalid_applied_continuity_is_unreadable_not_matching(tmp_path, value):
    repo, config = fixture(tmp_path)
    shield = repo / ".agents/shield_config.json"
    values = json.loads(shield.read_text())
    values["continuity_packet_max_bytes"] = value
    shield.write_text(json.dumps(values))
    report = state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")
    assert report["applied"]["state"] == "unreadable"
    assert {row["comparison"] for row in report["rows"]} == {"unknown"}


@pytest.mark.parametrize(
    "patch",
    [
        {"workflow_depth": True},
        {"query_branches": 999},
        {"hela_process_mode": "magic"},
        {"global_context_mode": "all"},
        {"live_settings_revision": True},
        {"query_branches": float("nan")},
    ],
)
def test_invalid_applied_controls_never_report_readable_matches(tmp_path, patch):
    repo, config = fixture(tmp_path)
    shield = repo / ".agents/shield_config.json"
    values = json.loads(shield.read_text())
    values.update(patch)
    shield.write_text(json.dumps(values))
    before = shield.read_bytes()

    report = state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")

    assert report["applied"]["state"] == "unreadable"
    assert {row["comparison"] for row in report["rows"]} == {"unknown"}
    assert shield.read_bytes() == before


@pytest.mark.parametrize("value", [None, "invalid", [], 17])
def test_explicit_invalid_saved_workflow_does_not_become_defaults(tmp_path, value):
    repo, config = fixture(tmp_path)
    config.write_text(json.dumps({"workflow": value}))
    before = config.read_bytes()

    report = state.build_report(repo, BASE, config, proc_root=tmp_path / "no-proc")

    assert report["saved"]["state"] == "unreadable"
    assert {row["comparison"] for row in report["rows"]} == {"unknown"}
    assert config.read_bytes() == before


@pytest.mark.parametrize(
    "change",
    [{"args": ["index"]}, {"args": []}, {"enabled": False}, {"disabled": True}],
)
def test_binding_cannot_match_wrong_command_mode_or_disabled_entry(tmp_path, change):
    repo, _ = fixture(tmp_path)
    command = BASE / "gem-core"
    entry = {
        "command": str(command),
        "args": ["mcp"],
        "cwd": str(repo),
        "env": {"ANISGUARD_REPO_ROOT": str(repo), "ANISGUARD_HELA_MODE": "learn"},
    }
    target = repo / ".agents/mcp_config.json"
    target.write_text(json.dumps({"mcpServers": {"anisguard-memory": entry}}))
    assert state.binding(repo, "antigravity", command, "learn")["state"] == (
        "scope_path_mode_match"
    )
    entry.update(change)
    target.write_text(json.dumps({"mcpServers": {"anisguard-memory": entry}}))

    report = state.binding(repo, "antigravity", command, "learn")

    assert report["state"] == "differs_or_incomplete"
    assert not report["args_matches"] or not report["enabled_matches"]


def test_changed_runtime_requires_review_even_when_project_mode_is_unknown():
    running = {"workers": [{"runtime_matches": False, "hela_mode": "learn"}]}
    guidance, restart = state._guidance([], [], running, None)
    assert restart is True
    assert any(
        "current executable" in message.replace("\n", " ") for message in guidance
    )


def test_live_pulse_probe_process_is_not_counted_as_running_client_worker(tmp_path):
    repo, _ = fixture(tmp_path)
    binary = tmp_path / "gem-core"
    binary.write_text("native")
    proc = tmp_path / "proc"
    worker(proc, 404, repo, binary, extra=b"ANISGUARD_LIVE_PULSE_PROBE=1\0")
    observed = state.observe_workers(repo, binary, proc)
    assert observed["state"] == "not_observed"
    assert observed["workers"] == []
