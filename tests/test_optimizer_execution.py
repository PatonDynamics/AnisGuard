import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import server as srv


@pytest.fixture
def editor_scope(tmp_path, monkeypatch):
    home = tmp_path / "home"
    state = tmp_path / "state"
    first = home / ".config" / "Code" / "User" / "settings.json"
    second = home / ".config" / "VSCodium" / "User" / "settings.json"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    original = (
        '// owner formatting\n{"owner.url":"https://example.invalid/a",'
        '"github.copilot.advanced":{"authPermissions":"minimal"}}\n'
    ).encode()
    first.write_bytes(original)
    second.write_bytes(original)
    policy = {
        key: True
        for key in (
            "cb-wsindex",
            "cb-localindex",
            "cb-watchers",
            "cb-symlinks",
            "cb-telemetry",
            "cb-manualcompletions",
        )
    }
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    monkeypatch.setattr(
        srv, "get_all_settings_paths", lambda: [str(first), str(second)]
    )
    return first, second, state, original, policy


def receipts():
    return srv.BackupManager().load_changelog()


def apply_profile(path, policy, **kwargs):
    return srv.apply_optimizer_settings_file(
        str(path), policy, enable_completions=False, **kwargs
    )


def handler_with_capture(controller=None):
    handler = object.__new__(srv.ShieldProHandler)
    handler.server = controller
    captured = []
    handler.send_json = lambda body, status=200: captured.append((body, status))
    return handler, captured


@pytest.fixture
def antigravity_scope(tmp_path, monkeypatch):
    home = tmp_path / "home"
    profile = home / ".gemini" / "config" / "config.json"
    profile.parent.mkdir(parents=True)
    original = b'{"owner":{"keep":true},"userSettings":{"owner":"keep"}}\n'
    profile.write_bytes(original)
    state = tmp_path / "state"
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    return profile, state, original


@pytest.fixture
def missing_global_prompt_scope(tmp_path, monkeypatch):
    home = tmp_path / "fresh-home"
    home.mkdir()
    state = tmp_path / "fresh-state"
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    return home / ".gemini" / "GEMINI.md", state


@pytest.mark.parametrize("api", ["direct", "preference"])
def test_global_prompt_first_create_with_absent_parent(
    missing_global_prompt_scope, api
):
    profile, state = missing_global_prompt_scope
    assert not profile.parent.exists()
    if api == "direct":
        changed, message = srv.apply_global_prompt_optimization(True, str(profile))
        assert changed is True and "written" in message
        assert not state.exists()
    else:
        assert "written" in srv.apply_global_prompt_preference(
            {"cb-globalprompt": True}
        )
        row = receipts()[-1]
        assert row["operation"] == "CREATE"
        assert row["status"] == "ready"
        assert row["pre_hash"] is None and row["backup_path"] is None
        assert row["post_hash"] == hashlib.sha256(profile.read_bytes()).hexdigest()
    assert profile.read_text().startswith(srv.GLOBAL_PROMPT_BLOCK_BEGIN)


def test_global_prompt_parent_link_race_refused_before_text_staging(
    missing_global_prompt_scope, monkeypatch, tmp_path
):
    profile, _ = missing_global_prompt_scope
    outside = tmp_path / "owner-directory"
    outside.mkdir()
    atomic = srv.atomic_write_text

    def link_parent(path, content, **kwargs):
        profile.parent.symlink_to(outside, target_is_directory=True)
        return atomic(path, content, **kwargs)

    monkeypatch.setattr(srv, "atomic_write_text", link_parent)
    assert "failed:" in srv.apply_global_prompt_preference({"cb-globalprompt": True})
    assert not list(outside.iterdir())
    assert receipts()[-1]["status"] == "pending"


def test_global_prompt_exact_owner_text_no_change_receipts_and_undo(antigravity_scope):
    profile = Path(srv.get_global_agents_md_path())
    original = b"\xef\xbb\xbf\r\n# Owner rules\r\nPreserve all blank lines.\r\n\r\n"
    profile.write_bytes(original)
    assert "written" in srv.apply_global_prompt_preference({"cb-globalprompt": True})
    enabled = profile.read_bytes()
    row = receipts()[-1]
    assert row["status"] == "ready"
    assert row["pre_hash"] == hashlib.sha256(original).hexdigest()
    assert Path(row["backup_path"]).read_bytes() == original
    assert row["post_hash"] == hashlib.sha256(enabled).hexdigest()
    before = enabled, profile.stat().st_mtime_ns, len(receipts())
    assert srv.apply_global_prompt_preference({"cb-globalprompt": True}) == ""
    assert (profile.read_bytes(), profile.stat().st_mtime_ns, len(receipts())) == before
    assert "removed" in srv.apply_global_prompt_preference({"cb-globalprompt": False})
    assert profile.read_bytes() == original
    assert srv.BackupManager().undo_last_operation()[0] is True
    assert profile.read_bytes() == enabled
    assert srv.BackupManager().undo_last_operation()[0] is True
    assert profile.read_bytes() == original


@pytest.mark.parametrize(
    "stage", ["parsed_snapshot", "backup", "receipt", "atomic_replace"]
)
def test_global_prompt_foreign_drift_refused_with_exact_text_recovery(
    antigravity_scope, monkeypatch, stage
):
    _, state, _ = antigravity_scope
    profile = Path(srv.get_global_agents_md_path())
    original = b"# Owner text before review\r\n"
    profile.write_bytes(original)
    foreign = b"# Owner edit must survive\r\n"
    if stage == "parsed_snapshot":
        commit = srv._commit_profile_change

        def drift(*args, **kwargs):
            profile.write_bytes(foreign)
            return commit(*args, **kwargs)

        monkeypatch.setattr(srv, "_commit_profile_change", drift)
    elif stage == "backup":
        backup = srv.BackupManager.backup_file

        def drift(self, path):
            profile.write_bytes(foreign)
            return backup(self, path)

        monkeypatch.setattr(srv.BackupManager, "backup_file", drift)
    elif stage == "receipt":
        record = srv.BackupManager.record_change

        def drift(self, *args, **kwargs):
            profile.write_bytes(foreign)
            return record(self, *args, **kwargs)

        monkeypatch.setattr(srv.BackupManager, "record_change", drift)
    else:
        atomic = srv.atomic_write_text

        def drift(path, data, **kwargs):
            profile.write_bytes(foreign)
            return atomic(path, data, **kwargs)

        monkeypatch.setattr(srv, "atomic_write_text", drift)
    result = srv.apply_global_prompt_preference({"cb-globalprompt": True})
    assert "failed:" in result
    assert profile.read_bytes() == foreign
    assert not list(profile.parent.glob(".anisguard-*.tmp"))
    changelog = state / "backups" / "changelog.json"
    rows = json.loads(changelog.read_text()) if changelog.exists() else []
    if stage in ("receipt", "atomic_replace"):
        row = rows[-1]
        assert row["status"] == "pending"
        assert row["pre_hash"] == hashlib.sha256(original).hexdigest()
        assert Path(row["backup_path"]).read_bytes() == original
        assert row["id"] in result
        assert srv.BackupManager().undo_last_operation()[0] is False
        assert profile.read_bytes() == foreign
    else:
        assert rows == []


def test_global_prompt_new_profile_foreign_creation_is_preserved(
    antigravity_scope, monkeypatch
):
    _, state, _ = antigravity_scope
    profile = Path(srv.get_global_agents_md_path())
    foreign = b"# Created by owner after preview\n"
    commit = srv._commit_profile_change

    def drift(*args, **kwargs):
        assert args[2:4] == (None, None)
        profile.write_bytes(foreign)
        return commit(*args, **kwargs)

    monkeypatch.setattr(srv, "_commit_profile_change", drift)
    assert "failed:" in srv.apply_global_prompt_preference({"cb-globalprompt": True})
    assert profile.read_bytes() == foreign
    assert not (state / "backups" / "changelog.json").exists()


@pytest.mark.parametrize(
    "markers",
    [
        "{begin}",
        "{end}",
        "{end}\n{begin}",
        "{begin}\n{end}\n{begin}\n{end}",
    ],
)
def test_global_prompt_ambiguous_blocks_preserve_owner_text(antigravity_scope, markers):
    _, state, _ = antigravity_scope
    profile = Path(srv.get_global_agents_md_path())
    raw = markers.format(
        begin=srv.GLOBAL_PROMPT_BLOCK_BEGIN, end=srv.GLOBAL_PROMPT_BLOCK_END
    ).encode()
    profile.write_bytes(raw)
    assert "failed:" in srv.apply_global_prompt_preference({"cb-globalprompt": False})
    assert profile.read_bytes() == raw
    assert not (state / "backups" / "changelog.json").exists()


def test_global_prompt_direct_helper_refuses_text_drift_without_adding_receipts(
    antigravity_scope, monkeypatch
):
    _, state, _ = antigravity_scope
    profile = Path(srv.get_global_agents_md_path())
    profile.write_bytes(b"# Owner original\n")
    foreign = b"# Owner changed before replace\n"
    atomic = srv.atomic_write_text

    def drift(path, data, **kwargs):
        profile.write_bytes(foreign)
        return atomic(path, data, **kwargs)

    monkeypatch.setattr(srv, "atomic_write_text", drift)
    with pytest.raises(ValueError, match="changed before atomic replacement"):
        srv.apply_global_prompt_optimization(True, str(profile))
    assert profile.read_bytes() == foreign
    assert not list(profile.parent.glob(".anisguard-*.tmp"))
    assert not (state / "backups" / "changelog.json").exists()


def test_antigravity_apply_preserves_unknown_keys_exact_backup_and_undo(
    antigravity_scope,
):
    profile, _, original = antigravity_scope
    result = srv.apply_antigravity_config_preferences({"cb-aicredits": False})
    assert "updated with a recovery receipt" in result
    row = receipts()[-1]
    assert row["status"] == "ready"
    assert row["pre_hash"] == hashlib.sha256(original).hexdigest()
    assert Path(row["backup_path"]).read_bytes() == original
    assert row["post_hash"] == hashlib.sha256(profile.read_bytes()).hexdigest()
    assert json.loads(profile.read_bytes()) == {
        "owner": {"keep": True},
        "userSettings": {
            "owner": "keep",
            "useAiCredits": False,
            "browserJsExecutionPolicy": "BROWSER_JS_EXECUTION_POLICY_OFF",
        },
    }
    before = profile.read_bytes(), profile.stat().st_mtime_ns, len(receipts())
    assert "already match" in srv.apply_antigravity_config_preferences(
        {"cb-aicredits": False}
    )
    assert (profile.read_bytes(), profile.stat().st_mtime_ns, len(receipts())) == before
    assert srv.BackupManager().undo_last_operation()[0] is True
    assert profile.read_bytes() == original


@pytest.mark.parametrize(
    "stage", ["parsed_snapshot", "backup", "receipt", "atomic_replace"]
)
def test_antigravity_foreign_drift_refused_with_snapshot_bound_recovery(
    antigravity_scope, monkeypatch, stage
):
    profile, state, original = antigravity_scope
    foreign = b'{"owner":"foreign edit must survive"}\n'
    if stage == "parsed_snapshot":
        commit = srv._commit_profile_change

        def drift(*args, **kwargs):
            profile.write_bytes(foreign)
            return commit(*args, **kwargs)

        monkeypatch.setattr(srv, "_commit_profile_change", drift)
    elif stage == "backup":
        backup = srv.BackupManager.backup_file

        def drift(self, path):
            profile.write_bytes(foreign)
            return backup(self, path)

        monkeypatch.setattr(srv.BackupManager, "backup_file", drift)
    elif stage == "receipt":
        record = srv.BackupManager.record_change

        def drift(self, *args, **kwargs):
            profile.write_bytes(foreign)
            return record(self, *args, **kwargs)

        monkeypatch.setattr(srv.BackupManager, "record_change", drift)
    else:
        atomic = srv.atomic_write_json

        def drift(path, data, **kwargs):
            profile.write_bytes(foreign)
            return atomic(path, data, **kwargs)

        monkeypatch.setattr(srv, "atomic_write_json", drift)
    result = srv.apply_antigravity_config_preferences({"cb-aicredits": False})
    assert "failed:" in result
    assert profile.read_bytes() == foreign
    assert not list(profile.parent.glob(".anisguard-*.tmp"))
    changelog = state / "backups" / "changelog.json"
    rows = json.loads(changelog.read_text()) if changelog.exists() else []
    if stage in ("receipt", "atomic_replace"):
        row = rows[-1]
        assert row["status"] == "pending"
        assert row["pre_hash"] == hashlib.sha256(original).hexdigest()
        assert Path(row["backup_path"]).read_bytes() == original
        assert row["id"] in result
        assert srv.BackupManager().undo_last_operation()[0] is False
        assert profile.read_bytes() == foreign
    else:
        assert rows == []


def test_antigravity_staged_write_failure_preserves_and_cancels_receipt(
    antigravity_scope,
    monkeypatch,
):
    profile, _, original = antigravity_scope

    def fail(*args, **kwargs):
        raise OSError("injected staged write failure")

    monkeypatch.setattr(srv, "atomic_write_json", fail)
    result = srv.apply_antigravity_config_preferences({"cb-aicredits": False})
    assert "failed:" in result and "staged write failure" in result
    assert profile.read_bytes() == original
    row = receipts()[-1]
    assert row["status"] == "cancelled"
    assert Path(row["backup_path"]).read_bytes() == original


@pytest.mark.parametrize("failure", ["false", "exception"])
def test_antigravity_finalize_failure_preserves_pending_recovery(
    antigravity_scope, monkeypatch, failure
):
    profile, _, original = antigravity_scope

    def fail(self, receipt_id):
        if failure == "exception":
            raise OSError("injected finalize failure")
        return False

    monkeypatch.setattr(srv.BackupManager, "finalize_change", fail)
    result = srv.apply_antigravity_config_preferences({"cb-aicredits": False})
    assert "failed:" in result
    assert profile.read_bytes() != original
    row = receipts()[-1]
    assert row["status"] == "pending"
    assert row["id"] in result
    assert Path(row["backup_path"]).read_bytes() == original


@pytest.mark.parametrize(
    "raw", [b"[]", b'{"userSettings":false}', b'{"owner":1,"owner":2}']
)
def test_antigravity_invalid_structure_preserved_without_receipts(
    antigravity_scope, raw
):
    profile, state, _ = antigravity_scope
    profile.write_bytes(raw)
    assert "failed:" in srv.apply_antigravity_config_preferences({})
    assert profile.read_bytes() == raw
    assert not (state / "backups" / "changelog.json").exists()


def test_manual_and_headless_use_recoverable_exact_preimages(editor_scope):
    first, second, _, original, policy = editor_scope
    handler, captured = handler_with_capture()
    handler.handle_api_optimize_vscode({"enableCompletions": False})
    assert captured[-1][0]["success"] is True
    rows = receipts()
    assert len(rows) == 2
    for row in rows:
        assert row["status"] == "ready"
        assert row["pre_hash"] == hashlib.sha256(original).hexdigest()
        assert Path(row["backup_path"]).read_bytes() == original
        assert row["post_hash"] == srv.BackupManager.hash_file(row["target_path"])
    assert json.loads(first.read_text())["github.copilot.advanced"] == {
        "authPermissions": "minimal",
        "workspaceIndexing": False,
    }
    result = srv.optimize_settings_headless(config=policy)
    assert result["success"] is True
    assert result["outcome"] == "already_applied"
    assert set(result["unchanged_paths"]) == {str(first), str(second)}
    assert len(receipts()) == 2


def test_matching_profile_preserves_bytes_mtime_and_receipt_count(editor_scope):
    first, _, _, _, policy = editor_scope
    apply_profile(first, policy)
    before = first.read_bytes(), first.stat().st_mtime_ns, len(receipts())
    result = apply_profile(first, policy)
    assert result["status"] == "unchanged"
    assert (first.read_bytes(), first.stat().st_mtime_ns, len(receipts())) == before


def test_atomic_failure_preserves_preimage_and_cancels_only_pending_attempt(
    editor_scope, monkeypatch
):
    first, _, _, original, policy = editor_scope

    def fail(*args, **kwargs):
        raise OSError("simulated staged write failure")

    monkeypatch.setattr(srv, "atomic_write_json", fail)
    with pytest.raises(OSError, match="simulated staged"):
        apply_profile(first, policy)
    assert first.read_bytes() == original
    assert receipts()[-1]["status"] == "cancelled"
    assert Path(receipts()[-1]["backup_path"]).read_bytes() == original


def test_stop_immediately_before_replace_preserves_profile_and_cleans_stage(
    editor_scope, monkeypatch
):
    first, _, _, original, policy = editor_scope
    stopped = threading.Event()
    atomic_write = srv.atomic_write_json

    def stop_before_commit(path, data, *, pre_replace=None):
        def guarded_replace():
            stopped.set()
            pre_replace()

        return atomic_write(path, data, pre_replace=guarded_replace)

    monkeypatch.setattr(srv, "atomic_write_json", stop_before_commit)
    result = apply_profile(first, policy, stop_requested=stopped.is_set)
    assert result["status"] == "stopped"
    assert first.read_bytes() == original
    assert receipts()[-1]["status"] == "cancelled"
    assert not list(first.parent.glob(".anisguard-*.tmp"))


def test_foreign_drift_before_replace_retains_receipt_and_foreign_bytes(
    editor_scope, monkeypatch
):
    first, _, _, original, policy = editor_scope
    foreign = b'{"owner.new":"preserve foreign edit"}\n'
    atomic_write = srv.atomic_write_json

    def race(path, data, *, pre_replace=None):
        first.write_bytes(foreign)
        return atomic_write(path, data, pre_replace=pre_replace)

    monkeypatch.setattr(srv, "atomic_write_json", race)
    result = srv.optimize_settings_headless(config=policy, profile_paths=[str(first)])
    assert result["success"] is False
    assert result["outcome"] == "failed"
    row = receipts()[-1]
    assert row["status"] == "pending"
    assert result["failures"][0]["receipt_id"] == row["id"]
    assert result["recovery_receipt_ids"] == [row["id"]]
    assert Path(row["backup_path"]).read_bytes() == original
    assert first.read_bytes() == foreign
    assert not list(first.parent.glob(".anisguard-*.tmp"))


@pytest.mark.parametrize("failure", ["false", "exception"])
def test_after_write_finalize_failure_keeps_recovery_evidence(
    editor_scope, monkeypatch, failure
):
    first, _, _, original, policy = editor_scope

    def fail_finalize(self, receipt_id):
        if failure == "exception":
            raise OSError("simulated receipt finalization failure")
        return False

    monkeypatch.setattr(srv.BackupManager, "finalize_change", fail_finalize)
    result = srv.optimize_settings_headless(config=policy, profile_paths=[str(first)])
    row = receipts()[-1]
    assert result["success"] is False
    assert result["recovery_receipt_ids"] == [row["id"]]
    assert row["status"] == "pending"
    assert row["pre_hash"] == hashlib.sha256(original).hexdigest()
    assert Path(row["backup_path"]).read_bytes() == original
    assert first.read_bytes() != original
    before_undo = first.read_bytes()
    success, _ = srv.BackupManager().undo_last_operation()
    assert success is False
    assert first.read_bytes() == before_undo


def test_hardlinked_profile_is_refused_without_writing_either_name(editor_scope):
    first, _, state, original, policy = editor_scope
    alias = first.parent / "owner-alias.json"
    os.link(first, alias)
    with pytest.raises(ValueError, match="singly owned"):
        apply_profile(first, policy)
    assert first.read_bytes() == alias.read_bytes() == original
    assert not (state / "backups" / "changelog.json").exists()


def test_oversized_profile_is_refused_before_open(editor_scope, monkeypatch):
    first, _, state, _, policy = editor_scope
    with first.open("r+b") as handle:
        handle.truncate(srv._OPTIMIZER_MAX_PROFILE_BYTES + 1)
    real_open = os.open

    def watched_open(path, *args, **kwargs):
        assert os.fspath(path) != str(first), "oversize file must not be opened"
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(srv.os, "open", watched_open)
    with pytest.raises(ValueError, match="8 MiB"):
        apply_profile(first, policy)
    assert first.stat().st_size == srv._OPTIMIZER_MAX_PROFILE_BYTES + 1
    assert not (state / "backups" / "changelog.json").exists()


def test_expanded_output_limit_refuses_before_backup(editor_scope, monkeypatch):
    first, _, state, _, policy = editor_scope
    first.write_text(json.dumps({"owner": "🙂" * 200}, ensure_ascii=False))
    before = first.read_bytes()
    monkeypatch.setattr(srv, "_OPTIMIZER_MAX_PROFILE_BYTES", 1024)
    with pytest.raises(ValueError, match="Optimized editor profile"):
        apply_profile(first, policy)
    assert first.read_bytes() == before
    assert not (state / "backups" / "changelog.json").exists()


def test_real_cli_reports_partial_failure_and_nonzero_exit(editor_scope):
    first, second, state, original, _ = editor_scope
    second.write_text('{"github.copilot.advanced":false}')
    foreign = second.read_bytes()
    env = dict(os.environ)
    env["ANISGUARD_STATE_DIR"] = str(state)
    result = subprocess.run(
        [sys.executable, str(Path(srv.__file__).resolve()), "--optimize"],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    packet = json.loads(result.stdout)
    assert result.returncode != 0
    assert packet["success"] is False
    assert packet["outcome"] == "partial"
    assert packet["optimized_paths"] == [str(first)]
    assert packet["skipped_paths"] == [str(second)]
    assert first.read_bytes() != original
    assert second.read_bytes() == foreign


def test_headless_editor_action_never_applies_credit_or_js_preferences(
    editor_scope, monkeypatch
):
    first, _, _, _, policy = editor_scope

    def forbidden(*args, **kwargs):
        pytest.fail("editor-only action must not apply Antigravity preferences")

    monkeypatch.setattr(srv, "apply_antigravity_config_preferences", forbidden)
    assert (
        srv.optimize_settings_headless(config=policy, profile_paths=[str(first)])[
            "success"
        ]
        is True
    )


def test_frozen_controller_stop_save_and_shutdown_preserve_editor_bytes(
    editor_scope, monkeypatch
):
    first, _, _, original, policy = editor_scope

    class FakeWorker:
        def __init__(self, applied_config, profile_paths):
            self.applied_config = dict(applied_config)
            self.profile_paths = tuple(profile_paths)
            self.stop_event = threading.Event()
            self.alive = False
            self.join_timeout = None

        def start(self):
            self.alive = True

        def is_alive(self):
            return self.alive

        def join(self, timeout):
            self.join_timeout = timeout
            self.alive = False

    monkeypatch.setattr(srv, "ReflexShield", FakeWorker)
    controller = srv.ForkingHTTPServer(("127.0.0.1", 0), srv.ShieldProHandler)
    try:
        marker = object()
        controller.scheduler_reviews["owner"] = marker
        controller.start_editor_live_enforcement(policy, [str(first)])
        worker = controller.editor_worker
        before = first.stat().st_mtime_ns
        policy["cb-watchers"] = False
        assert controller.editor_live_status()["applied_policy"]["cb-watchers"] is True
        handler, captured = handler_with_capture(controller)
        handler.handle_api_save_config({"cb-liveenforce": False, "cb-watchers": False})
        assert captured[-1][0]["side_effects"] == "preference_store_only"
        assert worker.applied_config["cb-watchers"] is True
        assert worker.stop_event.is_set() is False
        assert controller.stop_editor_live_enforcement()["state"] == "stopping"
        assert first.read_bytes() == original
        assert first.stat().st_mtime_ns == before
        assert controller.scheduler_reviews["owner"] is marker
        controller.server_close()
        assert worker.stop_event.is_set()
        assert 0 < worker.join_timeout <= 1
        assert controller.editor_live_status()["state"] == "stopped"
    finally:
        controller.server_close()
