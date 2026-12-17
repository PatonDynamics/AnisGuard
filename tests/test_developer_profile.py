"""Unit tests for developer profile registry and isolated learning paths."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from anisguard.core import developer_profile
from anisguard.core.developer_profile import (
    DeveloperProfileError,
    create_profile,
    delete_profile,
    get_active_profile,
    get_profile,
    get_profiles_state,
    list_profiles,
    profile_learning_dir,
    recover_profiles,
    resolve_profile_id,
    reverse_profile,
    set_active_profile,
    update_profile,
)

NOW = datetime(2026, 10, 24, 15, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo_dir = tmp_path / "workspace"
    repo_dir.mkdir(parents=True)
    return repo_dir


def test_migration_refuses_registry_appearing_after_observed_absence(repo, monkeypatch):
    _write_legacy_profiles(repo)
    path = repo / developer_profile.STATE
    writer = developer_profile._write_state_with_receipt
    appeared_bytes = None

    def destination_appears(repo_arg, state, operation, now=None, **kwargs):
        nonlocal appeared_bytes
        if operation == "migrate_legacy_profiles":
            appeared = developer_profile._bootstrap_state(repo_arg, now)
            appeared["revision"] = state["revision"] - 1
            appeared["profiles"]["default"]["display_name"] = "New owner registry"
            appeared_bytes = developer_profile._encoded(appeared)
            path.write_bytes(appeared_bytes)
        return writer(repo_arg, state, operation, now, **kwargs)

    monkeypatch.setattr(
        developer_profile, "_write_state_with_receipt", destination_appears
    )
    with pytest.raises(DeveloperProfileError, match="drift"):
        get_profiles_state(repo)
    assert path.read_bytes() == appeared_bytes


@pytest.mark.parametrize("legacy", [False, True])
def test_reversal_refuses_same_revision_edit_before_publication(
    repo, monkeypatch, legacy
):
    if legacy:
        _write_legacy_profiles(repo)
        get_profiles_state(repo)
        receipt_id = next((repo / ".agents/working/receipts").glob("*.json")).stem
    else:
        developer_profile.bootstrap_default_profile(repo, now=NOW)
        created = create_profile(repo, "alice", "Alice", now=NOW)
        receipt_id = created["receipt"]["receipt_id"]
    path = repo / developer_profile.STATE
    writer = developer_profile._write_state_with_receipt
    external_bytes = None

    def external_edit(repo_arg, state, operation, now=None):
        nonlocal external_bytes
        if operation in {"reverse_profile", "reverse_migrate_legacy_profiles"}:
            value = json.loads(path.read_text())
            next(iter(value["profiles"].values()))["display_name"] = "External edit"
            external_bytes = json.dumps(value).encode()
            path.write_bytes(external_bytes)
        return writer(repo_arg, state, operation, now)

    monkeypatch.setattr(developer_profile, "_write_state_with_receipt", external_edit)
    with pytest.raises(DeveloperProfileError, match="drift"):
        reverse_profile(repo, receipt_id, now=NOW)
    assert path.read_bytes() == external_bytes


def test_bootstrap_creates_default_profile(repo: Path):
    res = developer_profile.bootstrap_default_profile(repo, now=NOW)
    assert res["success"] is True
    state = get_profiles_state(repo, now=NOW)
    assert state["schema_version"] == 1
    assert state["repo_scope"] == str(repo)
    assert state["active_profile_id"] == "default"
    assert len(state["profiles"]) == 1
    assert "default" in state["profiles"]
    assert state["profiles"]["default"]["display_name"] == "Default Developer"

    # Receipt exists
    receipt_dir = repo / ".agents" / "working" / "receipts"
    receipts = list(receipt_dir.glob("*.json"))
    assert len(receipts) == 1
    data = json.loads(receipts[0].read_text(encoding="utf-8"))
    assert data["operation"] == "bootstrap_default_profile"


def test_list_and_get_profiles(repo: Path):
    create_profile(repo, "developer", "Developer", role="lead", now=NOW)
    create_profile(repo, "alice", "Alice", role="tester", now=NOW)

    profiles = list_profiles(repo)
    assert len(profiles) == 3
    ids = [p["profile_id"] for p in profiles]
    assert "default" in ids
    assert "developer" in ids
    assert "alice" in ids

    # Active profile is marked
    active = get_active_profile(repo)
    assert active["profile_id"] == "default"
    assert active["is_active"] is True

    leo = get_profile(repo, "developer")
    assert leo is not None
    assert leo["display_name"] == "Developer"
    assert leo["role"] == "lead"
    assert leo["is_active"] is False


def test_max_five_users_capacity_enforced_for_local_computer(repo: Path):
    # Default profile is #1
    create_profile(repo, "dev-2", "Dev Two", now=NOW)
    create_profile(repo, "dev-3", "Dev Three", now=NOW)
    create_profile(repo, "dev-4", "Dev Four", now=NOW)
    create_profile(repo, "dev-5", "Dev Five", now=NOW)

    assert len(list_profiles(repo)) == 5

    # 6th profile creation is rejected in local mode
    with pytest.raises(DeveloperProfileError, match="Profile capacity reached"):
        create_profile(repo, "dev-6", "Dev Six", now=NOW)


def test_enterprise_mode_permits_exceeding_local_profile_limit(repo: Path):
    for i in range(2, 6):
        create_profile(repo, f"dev-{i}", f"Dev {i}", now=NOW)
    assert len(list_profiles(repo)) == 5

    # With enterprise_mode=True, 6th and 7th profiles succeed
    p6 = create_profile(repo, "enterprise-6", "Dev Six", enterprise_mode=True, now=NOW)
    assert p6["success"] is True

    p7 = create_profile(
        repo, "enterprise-7", "Dev Seven", enterprise_mode=True, now=NOW
    )
    assert p7["success"] is True
    assert len(list_profiles(repo)) == 7


def test_isolated_learning_directory_per_profile(repo: Path):
    create_profile(repo, "dev-alpha", "Dev Alpha", now=NOW)
    create_profile(repo, "dev-beta", "Dev Beta", now=NOW)

    path_alpha = profile_learning_dir(repo, "dev-alpha")
    path_beta = profile_learning_dir(repo, "dev-beta")

    assert path_alpha != path_beta
    assert path_alpha.is_dir()
    assert path_beta.is_dir()
    assert str(path_alpha).endswith("learning/profiles/dev-alpha")
    assert str(path_beta).endswith("learning/profiles/dev-beta")


def test_switch_active_profile(repo: Path):
    create_profile(repo, "user-bob", "Bob", now=NOW)
    assert get_active_profile(repo)["profile_id"] == "default"

    set_active_profile(repo, "user-bob", now=NOW)
    assert get_active_profile(repo)["profile_id"] == "user-bob"

    resolved = resolve_profile_id(repo)
    assert resolved == "user-bob"

    # Requested profile takes precedence if valid; unknown profile must be refused
    assert resolve_profile_id(repo, "default") == "default"
    with pytest.raises(DeveloperProfileError, match="Unknown developer profile"):
        resolve_profile_id(repo, "unknown")


def test_update_profile_style_preferences(repo: Path):
    create_profile(repo, "designer", "UI Designer", now=NOW)
    update_profile(
        repo,
        "designer",
        role="senior_designer",
        style_preferences={"coding_style": "modular", "explanation_detail": "concise"},
        now=NOW,
    )

    updated = get_profile(repo, "designer")
    assert updated["role"] == "senior_designer"
    assert updated["style_preferences"]["coding_style"] == "modular"
    assert updated["style_preferences"]["explanation_detail"] == "concise"
    assert (
        updated["style_preferences"]["dependency_preference"] == "minimal_third_party"
    )


def test_delete_profile_and_reassign_active(repo: Path):
    create_profile(repo, "temporary-dev", "Temp Dev", now=NOW)
    set_active_profile(repo, "temporary-dev", now=NOW)

    delete_profile(repo, "temporary-dev", now=NOW)
    assert get_profile(repo, "temporary-dev") is None
    # Reassigned active to remaining profile
    assert get_active_profile(repo)["profile_id"] == "default"

    # Refuse deleting the only remaining profile
    with pytest.raises(DeveloperProfileError, match="only remaining"):
        delete_profile(repo, "default", now=NOW)


def test_human_profile_routing_and_focus_isolation(
    tmp_path: Path, experimental_core_binary: Path
):
    from anisguard.controller.context_controller_engine import ControllerEngine
    from anisguard.core import task_focus
    from tests.test_t708_continuation_flow import _copy_canonical_task_sources
    from tests.test_task_guidance_flow import turn

    repo = _copy_canonical_task_sources(tmp_path / "workspace", frontier=False)
    bin_path = experimental_core_binary

    # Register profiles for Developer and Alice
    create_profile(repo, "developer", "Developer", role="lead", now=NOW)
    create_profile(repo, "alice", "Alice", role="frontend", now=NOW)

    client_id = "codex:workspace-shield"

    with ControllerEngine(repo, bin_path, enable_learning=True) as engine:
        ack = engine.scopes.open(client_id, developer_profile_id="developer")
        handle = ack["context_handle"]
        assert ack["developer_profile_id"] == "developer"

        # Developer requests an interruption bound to his profile
        current_task_id = json.loads((repo / "capability_ledger.json").read_text())[
            "completion_programme"
        ]["current_task"]
        task_focus.request_interruption(
            repo,
            current_task_id,
            "Developer's urgent fix",
            conversation_id=handle,
            client_id=client_id,
            profile_id="developer",
            now=NOW,
        )

        # 1. Turn with matching profile (developer) sees active focus!
        res_leo = turn(
            engine,
            handle,
            override={"developer_profile_id": "developer"},
            response_mode="diagnostic",
        )
        assert res_leo["assessment"]["focus_status"] == "active"
        assert (
            res_leo["assessment"]["active_interruption"]["child_focus"]
            == "Developer's urgent fix"
        )
        assert "Developer's urgent fix" in res_leo["packet"]

        # 2. Turn without profile identity cannot access Developer's diversion
        ack_unauth = engine.scopes.open(client_id)
        handle_unauth = ack_unauth["context_handle"]
        res_unauth = turn(engine, handle_unauth, response_mode="diagnostic")
        assert res_unauth["assessment"]["focus_unavailable"] is True
        assert "Developer's urgent fix" not in res_unauth["packet"]

        # 3. Another user (Alice) cannot access Developer's diversion
        ack_alice = engine.scopes.open(client_id, developer_profile_id="alice")
        handle_alice = ack_alice["context_handle"]
        res_alice = turn(
            engine,
            handle_alice,
            override={"developer_profile_id": "alice"},
            response_mode="diagnostic",
        )
        assert res_alice["assessment"]["focus_unavailable"] is True
        assert "Developer's urgent fix" not in res_alice["packet"]


def test_linked_lock_refuses_truncating_target(repo: Path, tmp_path: Path):
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text("precious-data-do-not-truncate", encoding="utf-8")
    lock_file = repo / ".agents" / "working" / "developer-profiles.lock"
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    os.link(sentinel, lock_file)
    with pytest.raises(DeveloperProfileError, match="unlinked regular file"):
        create_profile(repo, "alice", "Alice", now=NOW)
    assert sentinel.read_text(encoding="utf-8") == "precious-data-do-not-truncate"


def test_traversal_and_absolute_profile_learning_dir_refuses(repo: Path):
    for bad_id in ("/tmp/escape", "../escape", "foo/bar", "foo\\bar", "", "...", "."):
        with pytest.raises(DeveloperProfileError):
            profile_learning_dir(repo, bad_id)


def test_receipt_failure_does_not_commit_state(
    repo: Path, monkeypatch: pytest.MonkeyPatch
):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    state_before = get_profiles_state(repo)

    from anisguard.core import developer_profile as dp

    def bad_validate(*args, **kwargs):
        raise dp.DeveloperProfileError("Injected receipt failure")

    monkeypatch.setattr(dp, "_validate_receipt", bad_validate)
    with pytest.raises(dp.DeveloperProfileError, match="Injected receipt failure"):
        create_profile(repo, "bob", "Bob", now=NOW)

    state_after = get_profiles_state(repo)
    assert "bob" not in state_after["profiles"]
    assert state_after["revision"] == state_before["revision"]


def test_recovery_of_interrupted_write_and_reversal(repo: Path):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    res = create_profile(repo, "alice", "Alice", now=NOW)
    assert res["success"] is True
    receipt_id = res["receipt"]["receipt_id"]

    rev_res = reverse_profile(repo, receipt_id, now=NOW)
    assert rev_res["success"] is True
    state = get_profiles_state(repo)
    assert "alice" not in state["profiles"]

    rec_res = recover_profiles(repo)
    assert rec_res["success"] is True
    assert rec_res["state"] == "not_required"


def test_atomic_configuration_preserves_caller_inputs_on_failure(repo: Path):
    from anisguard.controller.context_controller_config import ConfigurationScopes
    from context_controller_contract import ControllerError

    create_profile(repo, "alice", "Alice", now=NOW)
    scopes = ConfigurationScopes(repo)
    client_id = "codex:workspace-shield"
    ack = scopes.open(client_id)
    handle = ack["context_handle"]

    patch = {"developer_profile_id": "alice", "deadline_ms": 9999999}
    patch_copy = dict(patch)

    with pytest.raises(ControllerError, match="deadline_ms"):
        scopes.configure(handle, client_id, patch)

    assert patch == patch_copy
    row = scopes.handles[handle]
    assert row["developer_profile_id"] != "alice"
    assert row["revision"] == 0


@pytest.mark.parametrize(
    ("initial_profile_id", "requested_profile_id", "expected_profile_id"),
    [
        ("alice", "bob", "alice"),
        ("alice", None, "alice"),
        (None, "alice", None),
    ],
)
def test_configuration_cannot_change_frozen_developer_identity(
    repo: Path, initial_profile_id, requested_profile_id, expected_profile_id
):
    from anisguard.controller.context_controller_config import ConfigurationScopes
    from context_controller_contract import ControllerError

    create_profile(repo, "alice", "Alice", now=NOW)
    create_profile(repo, "bob", "Bob", now=NOW)
    scopes = ConfigurationScopes(repo)
    client_id = "codex:workspace-shield"
    ack = scopes.open(client_id, developer_profile_id=initial_profile_id)
    handle = ack["context_handle"]
    row_before = copy.deepcopy(scopes.handles[handle])
    patch = {"developer_profile_id": requested_profile_id}
    patch_before = copy.deepcopy(patch)

    with pytest.raises(ControllerError, match="identity"):
        scopes.configure(handle, client_id, patch)

    assert patch == patch_before
    assert scopes.handles[handle] == row_before
    assert scopes.freeze(handle, client_id).get("developer_profile_id") == (
        expected_profile_id
    )


def test_configuration_retries_frozen_identity_and_updates_controls(repo: Path):
    from anisguard.controller.context_controller_config import ConfigurationScopes

    create_profile(repo, "alice", "Alice", now=NOW)
    scopes = ConfigurationScopes(repo)
    client_id = "codex:workspace-shield"
    handle = scopes.open(client_id, developer_profile_id="alice")["context_handle"]

    ack = scopes.configure(
        handle,
        client_id,
        {"developer_profile_id": "alice", "max_bytes": 8192},
    )

    assert ack["developer_profile_id"] == "alice"
    assert ack["effective_configuration"]["max_bytes"] == 8192
    assert scopes.handles[handle]["revision"] == 1


def test_multi_user_profile_isolated_learning_and_process_restart(
    tmp_path: Path, experimental_core_binary: Path
):
    from anisguard.controller.context_controller_engine import ControllerEngine
    from context_controller_contract import ControllerError
    from tests.test_t708_continuation_flow import _copy_canonical_task_sources
    from tests.test_task_guidance_flow import turn

    repo = _copy_canonical_task_sources(tmp_path / "workspace", frontier=False)
    bin_path = experimental_core_binary

    create_profile(repo, "alice", "Alice", role="tester", now=NOW)
    create_profile(repo, "bob", "Bob", role="developer", now=NOW)

    client_id = "codex:workspace-shield"

    # Process 1: Alice and Bob run turns, Alice learns a preference
    with ControllerEngine(repo, bin_path, enable_learning=True) as engine:
        ack_alice = engine.scopes.open(client_id, developer_profile_id="alice")
        handle_alice = ack_alice["context_handle"]
        assert ack_alice["developer_profile_id"] == "alice"

        ack_bob = engine.scopes.open(client_id, developer_profile_id="bob")
        handle_bob = ack_bob["context_handle"]
        assert ack_bob["developer_profile_id"] == "bob"

        # Alice runs a turn
        res_alice_1 = turn(engine, handle_alice, response_mode="diagnostic")
        assert res_alice_1["developer_profile_id"] == "alice"
        alice_episode_id = res_alice_1["episode_id"]
        assert alice_episode_id is not None

        # Verify Alice's episode is in Alice's isolated folder
        alice_store = (
            repo
            / ".agents"
            / "experimental-controller"
            / "learning"
            / "profiles"
            / "alice"
        )
        bob_store = (
            repo
            / ".agents"
            / "experimental-controller"
            / "learning"
            / "profiles"
            / "bob"
        )
        shared_store = repo / ".agents" / "experimental-controller" / "learning"

        assert (alice_store / "episodes" / f"{alice_episode_id}.json").exists()
        assert not (bob_store / "episodes" / f"{alice_episode_id}.json").exists()
        assert not (shared_store / "episodes" / f"{alice_episode_id}.json").exists()

        # Alice reviews and applies a conditional preference
        preview = engine._lab_dispatch(
            "lab_feedback_preview",
            {
                "run_id": alice_episode_id,
                "context_handle": handle_alice,
                "client_id": client_id,
                "developer_profile_id": "alice",
                "scope": "personal",
                "meaning": {"response_detail": "detailed"},
                "change_kind": "both",
            },
        )
        assert preview["proposed_changes"]["direct_preference_edit"] is True
        apply_receipt = engine._lab_dispatch(
            "lab_feedback_apply",
            {
                "preview_id": preview["preview_id"],
                "acknowledgement": preview["ack_sha256"],
                "reviewer": "Alice",
                "reviewer_kind": "owner",
                "context_handle": handle_alice,
                "client_id": client_id,
                "developer_profile_id": "alice",
            },
        )
        assert apply_receipt["receipt_id"] is not None

        # Verify Alice's store has the preference
        assert (alice_store / "current.json").exists()
        alice_current = json.loads(
            (alice_store / "current.json").read_text(encoding="utf-8")
        )
        assert len(alice_current["preferences"]) == 1
        assert alice_current["developer_profile_id"] == "alice"

        # Verify Bob's store does NOT have any preference
        if (bob_store / "current.json").exists():
            bob_current = json.loads(
                (bob_store / "current.json").read_text(encoding="utf-8")
            )
            assert len(bob_current.get("preferences", [])) == 0

        # Bob cannot access or review Alice's episode
        with pytest.raises(ControllerError):
            engine._lab_dispatch(
                "lab_get_run",
                {
                    "run_id": alice_episode_id,
                    "context_handle": handle_bob,
                    "client_id": client_id,
                    "developer_profile_id": "bob",
                },
            )

        # Bob runs a turn: Bob does NOT see Alice's preference
        res_bob = turn(engine, handle_bob, response_mode="diagnostic")
        assert res_bob["developer_profile_id"] == "bob"
        bob_prefs = [
            p["meaning"].get("response_detail")
            for p in res_bob.get("personal_context", {}).get("preferences", [])
        ]
        assert "detailed" not in bob_prefs

        # Alice runs a turn: Alice DOES see her preference
        res_alice_2 = turn(engine, handle_alice, response_mode="diagnostic")
        alice_prefs = [
            p["meaning"].get("response_detail")
            for p in res_alice_2.get("personal_context", {}).get("preferences", [])
        ]
        assert "detailed" in alice_prefs

    # Process 2: Full restart of ControllerEngine
    with ControllerEngine(repo, bin_path, enable_learning=True) as engine2:
        ack_alice_restart = engine2.scopes.open(client_id, developer_profile_id="alice")
        handle_alice_restart = ack_alice_restart["context_handle"]

        res_alice_restarted = turn(
            engine2, handle_alice_restart, response_mode="diagnostic"
        )
        restarted_prefs = [
            p["meaning"].get("response_detail")
            for p in res_alice_restarted.get("personal_context", {}).get(
                "preferences", []
            )
        ]
        assert "detailed" in restarted_prefs

        ack_bob_restart = engine2.scopes.open(client_id, developer_profile_id="bob")
        handle_bob_restart = ack_bob_restart["context_handle"]
        res_bob_restarted = turn(
            engine2, handle_bob_restart, response_mode="diagnostic"
        )
        bob_restarted_prefs = [
            p["meaning"].get("response_detail")
            for p in res_bob_restarted.get("personal_context", {}).get(
                "preferences", []
            )
        ]
        assert "detailed" not in bob_restarted_prefs


def test_interrupted_profile_recovery_pre_replacement_cancels(repo: Path):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    state = get_profiles_state(repo)
    pre_bytes = (
        repo / ".agents" / "working" / "developer-profiles-v1.json"
    ).read_bytes()
    pre_hash = hashlib.sha256(pre_bytes).hexdigest()
    preimage_b64 = base64.b64encode(pre_bytes).decode("ascii")

    post_state = copy.deepcopy(state)
    post_state["revision"] += 1
    post_state["profiles"]["alice"] = {
        "profile_id": "alice",
        "display_name": "Alice Developer",
        "role": "developer",
        "style_preferences": developer_profile._default_style_preferences(),
        "created_at": "2026-10-24T15:00:00Z",
        "updated_at": "2026-10-24T15:00:00Z",
    }
    post_bytes = developer_profile._encoded(post_state)
    post_hash = hashlib.sha256(post_bytes).hexdigest()

    receipt_id = (
        f"receipt-dev-profile-{post_state['revision']:04d}-"
        f"{post_hash[:12]}-aaaaaaaaaaaa"
    )
    pending_receipt = {
        "owner": developer_profile.OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "receipt_id": receipt_id,
        "operation": "create_profile",
        "revision": post_state["revision"],
        "pre_hash": pre_hash,
        "post_hash": post_hash,
        "preimage_base64": preimage_b64,
        "state": "pending",
    }
    pending_path = repo / ".agents" / "working" / "developer-profiles-pending.json"
    pending_path.write_bytes(
        json.dumps(pending_receipt, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    )

    # State file is at pre_hash (pre-replacement interruption)
    assert (
        repo / ".agents" / "working" / "developer-profiles-v1.json"
    ).read_bytes() == pre_bytes

    outcome = recover_profiles(repo)
    assert outcome["success"] is True
    assert outcome["state"] == "cancelled"
    assert not pending_path.exists()
    cancelled_receipt = json.loads(
        (repo / ".agents" / "working" / "receipts" / f"{receipt_id}.json").read_text(
            encoding="utf-8"
        )
    )
    assert cancelled_receipt["state"] == "cancelled"
    current = get_profiles_state(repo)
    assert "alice" not in current["profiles"]


def test_interrupted_profile_recovery_post_replacement_applies(repo: Path):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    state = get_profiles_state(repo)
    pre_bytes = (
        repo / ".agents" / "working" / "developer-profiles-v1.json"
    ).read_bytes()
    pre_hash = hashlib.sha256(pre_bytes).hexdigest()
    preimage_b64 = base64.b64encode(pre_bytes).decode("ascii")

    post_state = copy.deepcopy(state)
    post_state["revision"] += 1
    post_state["profiles"]["alice"] = {
        "profile_id": "alice",
        "display_name": "Alice Developer",
        "role": "developer",
        "style_preferences": developer_profile._default_style_preferences(),
        "created_at": "2026-10-24T15:00:00Z",
        "updated_at": "2026-10-24T15:00:00Z",
    }
    post_bytes = developer_profile._encoded(post_state)
    post_hash = hashlib.sha256(post_bytes).hexdigest()

    receipt_id = (
        f"receipt-dev-profile-{post_state['revision']:04d}-"
        f"{post_hash[:12]}-aaaaaaaaaaaa"
    )
    pending_receipt = {
        "owner": developer_profile.OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "receipt_id": receipt_id,
        "operation": "create_profile",
        "revision": post_state["revision"],
        "pre_hash": pre_hash,
        "post_hash": post_hash,
        "preimage_base64": preimage_b64,
        "state": "pending",
    }
    pending_path = repo / ".agents" / "working" / "developer-profiles-pending.json"
    pending_path.write_bytes(
        json.dumps(pending_receipt, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    )

    # State file IS replaced with post_bytes before crash
    (repo / ".agents" / "working" / "developer-profiles-v1.json").write_bytes(
        post_bytes
    )

    outcome = recover_profiles(repo)
    assert outcome["success"] is True
    assert outcome["state"] == "applied"
    assert not pending_path.exists()
    applied_receipt = json.loads(
        (repo / ".agents" / "working" / "receipts" / f"{receipt_id}.json").read_text(
            encoding="utf-8"
        )
    )
    assert applied_receipt["state"] == "applied"
    current = get_profiles_state(repo)
    assert "alice" in current["profiles"]


def test_interrupted_profile_recovery_refuses_drifted_state(repo: Path):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    state = get_profiles_state(repo)
    pre_bytes = (
        repo / ".agents" / "working" / "developer-profiles-v1.json"
    ).read_bytes()
    pre_hash = hashlib.sha256(pre_bytes).hexdigest()
    preimage_b64 = base64.b64encode(pre_bytes).decode("ascii")

    post_state = copy.deepcopy(state)
    post_state["revision"] += 1
    post_state["profiles"]["alice"] = {
        "profile_id": "alice",
        "display_name": "Alice Developer",
        "role": "developer",
        "style_preferences": developer_profile._default_style_preferences(),
        "created_at": "2026-10-24T15:00:00Z",
        "updated_at": "2026-10-24T15:00:00Z",
    }
    post_bytes = developer_profile._encoded(post_state)
    post_hash = hashlib.sha256(post_bytes).hexdigest()

    receipt_id = (
        f"receipt-dev-profile-{post_state['revision']:04d}-"
        f"{post_hash[:12]}-aaaaaaaaaaaa"
    )
    pending_receipt = {
        "owner": developer_profile.OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "receipt_id": receipt_id,
        "operation": "create_profile",
        "revision": post_state["revision"],
        "pre_hash": pre_hash,
        "post_hash": post_hash,
        "preimage_base64": preimage_b64,
        "state": "pending",
    }
    pending_path = repo / ".agents" / "working" / "developer-profiles-pending.json"
    pending_path.write_bytes(
        json.dumps(pending_receipt, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    )

    # State file was modified externally to a drifted state
    (repo / ".agents" / "working" / "developer-profiles-v1.json").write_bytes(
        b'{"drifted": true}\n'
    )

    with pytest.raises(DeveloperProfileError, match="state drift"):
        recover_profiles(repo)


def test_interrupted_profile_recovery_refuses_invalid_state(repo: Path):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    pending_receipt = {
        "owner": developer_profile.OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "receipt_id": "receipt-developer-profiles-0002-abcdef123456",
        "operation": "create_profile",
        "revision": 2,
        "pre_hash": "a" * 64,
        "post_hash": "b" * 64,
        "preimage_base64": base64.b64encode(b"{}").decode("ascii"),
        "state": "applied",  # NOT pending
    }
    pending_path = repo / ".agents" / "working" / "developer-profiles-pending.json"
    pending_path.write_bytes(
        json.dumps(pending_receipt, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    )

    with pytest.raises(DeveloperProfileError, match="must have pending state"):
        recover_profiles(repo)


def test_profile_learning_dir_refuses_symlinks_in_path(repo: Path, tmp_path: Path):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    external = tmp_path / "external_store"
    external.mkdir(parents=True)

    # Case 1: profile directory itself is a symlink
    profiles_dir = (
        repo / ".agents" / "experimental-controller" / "learning" / "profiles"
    )
    profiles_dir.mkdir(parents=True, exist_ok=True)
    symlink_target = profiles_dir / "alice"
    symlink_target.symlink_to(external)

    with pytest.raises(DeveloperProfileError, match="symlink"):
        profile_learning_dir(repo, "alice")

    with pytest.raises(DeveloperProfileError, match="symlink"):
        create_profile(repo, "alice", "Alice", now=NOW)

    symlink_target.unlink()

    # Case 2: base profiles dir is a symlink
    import shutil

    shutil.rmtree(profiles_dir)
    profiles_dir.symlink_to(external)

    with pytest.raises(DeveloperProfileError, match="symlink"):
        profile_learning_dir(repo, "bob")


def test_legacy_registry_migration_preserves_profiles_and_bytes(repo: Path):
    legacy_file = repo / ".agents" / "working" / "developer-profiles.json"
    legacy_file.parent.mkdir(parents=True, exist_ok=True)
    legacy_data = {
        "schema_version": 1,
        "repo_scope": str(repo),
        "active_profile_id": "alice",
        "profiles": {
            "alice": {
                "profile_id": "alice",
                "display_name": "Alice Legacy",
                "role": "lead_developer",
                "style_preferences": {"conciseness": "high"},
                "created_at": "2026-10-20T10:00:00Z",
                "updated_at": "2026-10-20T10:00:00Z",
            }
        },
        "max_profiles": 5,
        "enterprise_mode": False,
        "revision": 3,
        "updated_at": "2026-10-20T10:00:00Z",
    }
    legacy_bytes = json.dumps(legacy_data, indent=2).encode("utf-8") + b"\n"
    legacy_file.write_bytes(legacy_bytes)

    state = get_profiles_state(repo)
    assert state["owner"] == developer_profile.OWNER
    assert state["active_profile_id"] == "alice"
    assert "alice" in state["profiles"]
    assert state["profiles"]["alice"]["display_name"] == "Alice Legacy"

    # New canonical v1 file exists
    v1_file = repo / ".agents" / "working" / "developer-profiles-v1.json"
    assert v1_file.exists()

    # Original legacy file bytes are untouched
    assert legacy_file.read_bytes() == legacy_bytes


def _write_legacy_profiles(repo: Path) -> tuple[Path, bytes]:
    legacy_file = repo / developer_profile.LEGACY_STATE
    legacy_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "repo_scope": str(repo),
        "active_profile_id": "alice",
        "profiles": {
            "alice": {
                "profile_id": "alice",
                "display_name": "Alice Legacy",
                "role": "lead",
                "style_preferences": {"coding_style": "compact", "custom": "kept"},
                "created_at": "2026-10-20T10:00:00Z",
                "updated_at": "2026-10-20T10:00:00Z",
            }
        },
        "max_profiles": 5,
        "enterprise_mode": False,
        "revision": 3,
        "updated_at": "2026-10-20T10:00:00Z",
    }
    original = json.dumps(payload, indent=2).encode() + b"\n"
    legacy_file.write_bytes(original)
    return legacy_file, original


@pytest.mark.parametrize(
    "operation", ["bootstrap", "create", "update", "delete", "reverse"]
)
def test_legacy_public_mutator_paths_complete_without_nested_lock_deadlock(
    repo: Path, operation: str
):
    _write_legacy_profiles(repo)
    script = r"""
import sys
from pathlib import Path
from anisguard.core import developer_profile as dp
repo = Path(sys.argv[1])
op = sys.argv[2]
if op == "bootstrap":
    dp.bootstrap_default_profile(repo)
elif op == "create":
    dp.create_profile(repo, "bob", "Bob")
elif op == "update":
    dp.update_profile(repo, "alice", display_name="Alice Updated")
elif op == "delete":
    dp.create_profile(repo, "bob", "Bob")
    dp.delete_profile(repo, "bob")
elif op == "reverse":
    result = dp.get_profiles_state(repo)
    receipts = list((repo / ".agents/working/receipts").glob("*.json"))
    migration = next(p for p in receipts if 'migrate_legacy_profiles' in p.read_text())
    dp.reverse_profile(repo, migration.stem)
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(repo), operation],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize("damage", ["foreign_scope", "unknown_key", "bad_type"])
def test_legacy_migration_refuses_foreign_or_malformed_input(repo: Path, damage: str):
    legacy_file, _ = _write_legacy_profiles(repo)
    payload = json.loads(legacy_file.read_bytes())
    if damage == "foreign_scope":
        payload["repo_scope"] = str(repo.parent)
    elif damage == "unknown_key":
        payload["unrecognized"] = True
    else:
        payload["enterprise_mode"] = "false"
    legacy_file.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(DeveloperProfileError):
        get_profiles_state(repo)
    assert not (repo / developer_profile.STATE).exists()


def test_migration_receipt_binds_legacy_bytes_and_reverse_keeps_identity_visible(
    repo: Path,
):
    legacy_file, original = _write_legacy_profiles(repo)
    get_profiles_state(repo, now=NOW)
    receipt_path = next(
        p
        for p in (repo / ".agents/working/receipts").glob("*.json")
        if json.loads(p.read_bytes())["operation"] == "migrate_legacy_profiles"
    )
    receipt = json.loads(receipt_path.read_bytes())
    assert receipt["source_hash"] == hashlib.sha256(original).hexdigest()
    assert base64.b64decode(receipt["source_preimage_base64"]) == original
    reverse_profile(repo, receipt["receipt_id"], now=NOW)
    visible = get_profiles_state(repo)
    assert visible["active_profile_id"] == "alice"
    assert visible["profiles"]["alice"]["display_name"] == "Alice Legacy"
    assert visible["profiles"]["alice"]["style_preferences"]["custom"] == "kept"
    assert legacy_file.read_bytes() == original


def test_legacy_source_drift_after_migration_blocks_reversal(repo: Path):
    legacy_file, original = _write_legacy_profiles(repo)
    legacy_file.write_bytes(original + b" ")
    # The changed but still valid source is what migration must receipt.
    migrated = get_profiles_state(repo, now=NOW)
    captured = legacy_file.read_bytes()
    migration = next(
        json.loads(p.read_bytes())
        for p in (repo / ".agents/working/receipts").glob("*.json")
        if json.loads(p.read_bytes())["operation"] == "migrate_legacy_profiles"
    )
    assert migration["source_hash"] == hashlib.sha256(captured).hexdigest()
    legacy_file.write_bytes(original)
    with pytest.raises(DeveloperProfileError, match="source drift"):
        reverse_profile(repo, migration["receipt_id"], now=NOW)
    assert migrated["profiles"]["alice"]["display_name"] == "Alice Legacy"


def test_legacy_source_change_between_read_and_commit_is_refused(
    repo: Path, monkeypatch: pytest.MonkeyPatch
):
    legacy_file, original = _write_legacy_profiles(repo)
    convert = developer_profile._legacy_profile_state

    def change_after_conversion(raw, scope, now):
        result = convert(raw, scope, now)
        legacy_file.write_bytes(original + b" ")
        return result

    monkeypatch.setattr(
        developer_profile, "_legacy_profile_state", change_after_conversion
    )
    with pytest.raises(DeveloperProfileError, match="source drifted before migration"):
        get_profiles_state(repo, now=NOW)
    assert not (repo / developer_profile.STATE).exists()
    assert not (repo / developer_profile.PENDING).exists()


def test_receipt_alias_filename_is_rejected(repo: Path):
    result = developer_profile.bootstrap_default_profile(repo, now=NOW)
    receipt_id = result["receipt"]["receipt_id"]
    alias = receipt_id[:-12] + "0" * 12
    alias_path = repo / ".agents/working/receipts" / f"{alias}.json"
    alias_path.write_bytes((repo / result["receipt_path"]).read_bytes())
    with pytest.raises(DeveloperProfileError, match="filename identity"):
        reverse_profile(repo, alias, now=NOW)


def test_legacy_source_drift_after_state_replace_keeps_recovery_pending(
    repo: Path, monkeypatch: pytest.MonkeyPatch
):
    legacy_file, original = _write_legacy_profiles(repo)
    atomic = developer_profile._atomic
    changed = False

    def mutate_after_registry_write(*args, **kwargs):
        nonlocal changed
        atomic(*args, **kwargs)
        if args[1] == developer_profile.STATE and not changed:
            changed = True
            legacy_file.write_bytes(original + b" ")

    monkeypatch.setattr(developer_profile, "_atomic", mutate_after_registry_write)
    with pytest.raises(DeveloperProfileError, match="source drifted during migration"):
        get_profiles_state(repo, now=NOW)
    assert (repo / developer_profile.PENDING).exists()
    with pytest.raises(DeveloperProfileError, match="source drifted during recovery"):
        recover_profiles(repo)


def test_cancelled_retry_gets_distinct_receipt_identity(repo: Path, monkeypatch):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    atomic = developer_profile._atomic
    failed = False

    def interrupt_before_state(*args, **kwargs):
        nonlocal failed
        if args[1] == developer_profile.STATE and not failed:
            failed = True
            raise OSError("simulated stop before replacement")
        return atomic(*args, **kwargs)

    monkeypatch.setattr(developer_profile, "_atomic", interrupt_before_state)
    with pytest.raises(OSError):
        create_profile(repo, "alice", "Alice", now=NOW)
    pending = json.loads((repo / developer_profile.PENDING).read_bytes())
    cancelled_id = pending["receipt_id"]
    monkeypatch.setattr(developer_profile, "_atomic", atomic)
    cancelled = recover_profiles(repo)
    assert cancelled["state"] == "cancelled"
    saved_cancelled = json.loads(
        (repo / ".agents/working/receipts" / f"{cancelled_id}.json").read_bytes()
    )
    assert saved_cancelled["state"] == "cancelled"

    retry = create_profile(repo, "alice", "Alice", now=NOW)
    assert retry["success"] is True
    assert retry["receipt"]["receipt_id"] != cancelled_id


def test_interrupted_legacy_migration_can_retry_with_new_receipt_id(
    repo: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_legacy_profiles(repo)
    atomic = developer_profile._atomic
    interrupted = False

    def interrupt_before_registry_replace(*args, **kwargs):
        nonlocal interrupted
        if args[1] == developer_profile.STATE and not interrupted:
            interrupted = True
            raise OSError("simulated stop before migration replacement")
        return atomic(*args, **kwargs)

    monkeypatch.setattr(developer_profile, "_atomic", interrupt_before_registry_replace)
    with pytest.raises(OSError):
        get_profiles_state(repo, now=NOW)
    pending = json.loads((repo / developer_profile.PENDING).read_bytes())
    cancelled_id = pending["receipt_id"]
    monkeypatch.setattr(developer_profile, "_atomic", atomic)
    assert recover_profiles(repo)["state"] == "cancelled"

    migrated = get_profiles_state(repo, now=NOW)
    receipts = [
        json.loads(path.read_bytes())
        for path in (repo / ".agents/working/receipts").glob("*.json")
    ]
    applied = next(
        receipt
        for receipt in receipts
        if receipt["operation"] == "migrate_legacy_profiles"
        and receipt["state"] == "applied"
    )
    assert applied["receipt_id"] != cancelled_id
    assert migrated["active_profile_id"] == "alice"


def test_profile_registry_enforces_128k_size_limit(repo: Path):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    state = get_profiles_state(repo)
    state["enterprise_mode"] = True
    # Exceed 128 KiB with valid profiles
    for i in range(250):
        pid = f"dev-{i}"
        state["profiles"][pid] = {
            "profile_id": pid,
            "display_name": f"Developer Number {i:04d}",
            "role": "software_engineer_specialist",
            "style_preferences": {
                "pref_one": "a" * 200,
                "pref_two": "b" * 200,
            },
            "created_at": "2026-10-24T15:00:00Z",
            "updated_at": "2026-10-24T15:00:00Z",
        }
    state["revision"] += 1
    with pytest.raises(DeveloperProfileError, match="exceeds maximum size"):
        developer_profile._write_state_with_receipt(repo, state, "giant_test", now=NOW)
    pending = repo / ".agents" / "working" / "developer-profiles-pending.json"
    assert not pending.exists()


def test_profile_registry_type_validation(repo: Path):
    developer_profile.bootstrap_default_profile(repo, now=NOW)
    with pytest.raises(
        DeveloperProfileError, match="enterprise_mode must be a boolean"
    ):
        create_profile(repo, "alice", "Alice", enterprise_mode="false")  # type: ignore

    with pytest.raises(
        DeveloperProfileError, match="enterprise_mode must be a boolean"
    ):
        create_profile(repo, "alice", "Alice", enterprise_mode=1)  # type: ignore


def test_bootstrap_initial_profile_reversal_succeeds(repo: Path):
    res = developer_profile.bootstrap_default_profile(repo, now=NOW)
    assert res["success"] is True
    receipt_id = res["receipt"]["receipt_id"]
    rev_res = reverse_profile(repo, receipt_id, now=NOW)
    assert rev_res["success"] is True
    assert rev_res["revision"] == 2
