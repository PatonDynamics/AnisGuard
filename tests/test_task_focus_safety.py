"""Preservation and return-policy regressions for local focus state."""

from __future__ import annotations

import hashlib
import json
import os

import pytest

from anisguard.core import task_focus as focus


@pytest.fixture
def canonical_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "capability_ledger.json").write_text(
        json.dumps(
            {
                "completion_programme": {"current_task": "T708"},
                "tasks": [
                    {
                        "id": "T708",
                        "title": "Useful context",
                        "acceptance": "Preserve the actual full acceptance.",
                        "execution": {"next_action": "Verify ordinary owner use."},
                    }
                ],
            }
        )
    )
    return repo


@pytest.mark.parametrize("linked", [".agents", ".agents/working"])
def test_linked_directory_cannot_receive_focus_writes(canonical_repo, tmp_path, linked):
    external = tmp_path / "external"
    external.mkdir()
    destination = canonical_repo / linked
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.symlink_to(external, target_is_directory=True)
    with pytest.raises(focus.TaskFocusError):
        focus.request_interruption(canonical_repo, "T708", "Fix startup")
    assert list(external.iterdir()) == []


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_linked_lock_never_truncates_its_target(canonical_repo, tmp_path, kind):
    victim = tmp_path / "victim"
    victim.write_bytes(b"preserve external bytes")
    working = canonical_repo / ".agents/working"
    working.mkdir(parents=True)
    lock = working / "task-focus.lock"
    if kind == "symlink":
        lock.symlink_to(victim)
    else:
        os.link(victim, lock)
    with pytest.raises(focus.TaskFocusError):
        focus.request_interruption(canonical_repo, "T708", "Fix startup")
    assert victim.read_bytes() == b"preserve external bytes"


def test_existing_temporary_link_is_never_followed(canonical_repo, tmp_path):
    victim = tmp_path / "victim"
    victim.write_bytes(b"preserve temporary target")
    working = canonical_repo / ".agents/working"
    working.mkdir(parents=True)
    (working / "task-focus-v1.tmp").symlink_to(victim)
    focus.request_interruption(canonical_repo, "T708", "Fix startup")
    assert victim.read_bytes() == b"preserve temporary target"


def test_snapshot_uses_canonical_fields_without_placeholder(canonical_repo):
    result = focus.request_interruption(canonical_repo, "T708", "Fix startup")
    snapshot = result["state"]["active_focus"]["acceptance_snapshot"]
    assert snapshot["acceptance"] == "Preserve the actual full acceptance."
    assert snapshot["last_verified_action"] == "Verify ordinary owner use."
    with pytest.raises(focus.TaskFocusError):
        focus.request_interruption(canonical_repo, "T707", "Wrong parent")


def test_snapshot_hash_binds_the_bytes_that_were_parsed(canonical_repo, monkeypatch):
    read = focus._read
    original = (canonical_repo / "capability_ledger.json").read_bytes()
    calls = []

    def changed_after_first(repo, relative, **kwargs):
        if relative == "capability_ledger.json":
            calls.append(relative)
            return original if len(calls) == 1 else original + b"\n"
        return read(repo, relative, **kwargs)

    monkeypatch.setattr(focus, "_read", changed_after_first)
    created = focus.request_interruption(canonical_repo, "T708", "Fix startup")
    snapshot = created["state"]["active_focus"]["acceptance_snapshot"]
    assert (
        snapshot["source_hashes"]["capability_ledger.json"]
        == hashlib.sha256(original).hexdigest()
    )
    assert len(calls) == 1


@pytest.mark.parametrize("payload", [[], {"schema_version": 1}, "invalid json"])
def test_corrupt_existing_state_is_refused_not_replaced(canonical_repo, payload):
    path = canonical_repo / ".agents/working/task-focus-v1.json"
    path.parent.mkdir(parents=True)
    content = payload if isinstance(payload, str) else json.dumps(payload)
    path.write_text(content)
    with pytest.raises(focus.TaskFocusError):
        focus.get_focus_state(canonical_repo)
    assert path.read_text() == content


def test_safe_boundary_and_explicit_return_cannot_be_bypassed(canonical_repo):
    created = focus.request_interruption(canonical_repo, "T708", "Fix startup")
    identifier = created["state"]["active_focus"]["interruption_id"]
    with pytest.raises(focus.TaskFocusError):
        focus.reconcile_operations(canonical_repo, identifier)
    with pytest.raises(focus.TaskFocusError):
        focus.resume_parent(
            canonical_repo, identifier, force=True, owner_instruction="Cancel the task"
        )
    focus.reach_safe_boundary(canonical_repo, identifier)
    focus.reconcile_operations(canonical_repo, identifier)
    assert focus.evaluate_return(canonical_repo, identifier)["eligible"] is False
    assert (
        focus.evaluate_return(
            canonical_repo, identifier, owner_instruction="Resume the parent task"
        )["eligible"]
        is True
    )


def test_conversation_scope_is_enforced_on_inspect_and_mutation(canonical_repo):
    created = focus.request_interruption(
        canonical_repo,
        "T708",
        "Fix startup",
        conversation_id="conversation-a",
        client_id="client-a",
    )
    identifier = created["state"]["active_focus"]["interruption_id"]
    view = focus.inspect_focus(
        canonical_repo, conversation_id="conversation-b", client_id="client-a"
    )
    assert view["has_active_focus"] is False
    with pytest.raises(focus.TaskFocusError):
        focus.reach_safe_boundary(
            canonical_repo,
            identifier,
            conversation_id="conversation-b",
            client_id="client-a",
        )


def test_explanation_does_not_create_a_diversion(canonical_repo):
    result = focus.request_interruption(
        canonical_repo, "T708", "Explain this error", focus_kind="explain"
    )
    assert result["changed"] is False
    assert not (canonical_repo / ".agents/working/task-focus-v1.json").exists()


def test_explanation_does_not_disclose_another_conversation(canonical_repo):
    focus.request_interruption(
        canonical_repo,
        "T708",
        "Private startup diversion",
        conversation_id="conversation-a",
        client_id="client-a",
    )
    result = focus.request_interruption(
        canonical_repo,
        "T708",
        "Explain this error",
        focus_kind="explain",
        conversation_id="conversation-b",
        client_id="client-a",
    )
    assert result["changed"] is False
    assert result["state"]["has_active_focus"] is False
    assert "Private startup diversion" not in json.dumps(result)
    assert "acceptance_snapshot" not in json.dumps(result)


def test_last_publication_check_refuses_new_same_revision_bytes(
    canonical_repo, monkeypatch
):
    focus.request_interruption(canonical_repo, "T708", "Original diversion")
    path = canonical_repo / focus.STATE
    external = json.loads(path.read_text())
    external["active_focus"]["child_focus"] = "Owner changed this externally"
    external_bytes = json.dumps(external).encode()
    fsync = os.fsync

    def drift_after_temporary_state_flush(fd):
        fsync(fd)
        # The final state check must compare bytes, rather than merely reject
        # file aliases. Inject after the temporary postimage has been flushed.
        name = os.readlink(f"/proc/self/fd/{fd}")
        if ".task-focus-v1.json.pending-" in name:
            path.write_bytes(external_bytes)

    monkeypatch.setattr(os, "fsync", drift_after_temporary_state_flush)
    with pytest.raises(focus.TaskFocusError, match="drift"):
        focus.request_interruption(canonical_repo, "T708", "New diversion")
    assert path.read_bytes() == external_bytes
    assert (canonical_repo / focus.PENDING).is_file()


def test_failed_publish_retains_recoverable_pending_preimage(
    canonical_repo, monkeypatch
):
    replace = os.replace

    def fail_state(source, destination, **kwargs):
        if str(destination).endswith("task-focus-v1.json"):
            raise OSError("injected state publication failure")
        return replace(source, destination, **kwargs)

    monkeypatch.setattr(os, "replace", fail_state)
    with pytest.raises((focus.TaskFocusError, OSError)):
        focus.request_interruption(canonical_repo, "T708", "Fix startup")
    pending = canonical_repo / ".agents/working/task-focus-pending.json"
    assert pending.is_file()
    saved = json.loads(pending.read_text())
    assert saved["pre_hash"] is None
    assert saved["preimage_base64"] is None
    monkeypatch.setattr(os, "replace", replace)
    assert focus.recover_focus(canonical_repo)["state"] == "cancelled"
    assert focus.get_focus_state(canonical_repo)["revision"] == 0


@pytest.mark.parametrize(
    "instruction",
    [
        "Do not resume the parent task",
        "Never continue",
        'The log says "resume"; leave this paused',
    ],
)
def test_negative_or_quoted_confirmation_never_resumes(canonical_repo, instruction):
    created = focus.request_interruption(canonical_repo, "T708", "Fix startup")
    identifier = created["state"]["active_focus"]["interruption_id"]
    focus.reach_safe_boundary(canonical_repo, identifier)
    focus.reconcile_operations(canonical_repo, identifier)
    assert not focus.evaluate_return(
        canonical_repo, identifier, owner_instruction=instruction
    )["eligible"]


def test_explicit_return_to_another_task_is_refused(canonical_repo):
    created = focus.request_interruption(canonical_repo, "T708", "Fix startup")
    identifier = created["state"]["active_focus"]["interruption_id"]
    focus.reach_safe_boundary(canonical_repo, identifier)
    focus.reconcile_operations(canonical_repo, identifier)
    result = focus.evaluate_return(
        canonical_repo, identifier, owner_instruction="Resume T999"
    )
    assert result["eligible"] is False
    assert result["reason"] == "owner_return_target_mismatch"


def test_cancel_cannot_restore_unreconciled_or_unconfirmed_parent(canonical_repo):
    focus.request_interruption(canonical_repo, "T708", "First diversion")
    child = focus.request_interruption(canonical_repo, "T708", "Second diversion")
    identifier = child["state"]["active_focus"]["interruption_id"]
    with pytest.raises(focus.TaskFocusError, match="reconcil"):
        focus.cancel_focus(canonical_repo, identifier)
    focus.reach_safe_boundary(canonical_repo, identifier)
    focus.reconcile_operations(canonical_repo, identifier)
    with pytest.raises(focus.TaskFocusError, match="confirmation"):
        focus.cancel_focus(canonical_repo, identifier)
    assert (
        focus.get_focus_state(canonical_repo)["active_focus"]["interruption_id"]
        == identifier
    )


def test_same_revision_external_edit_is_not_overwritten(canonical_repo, monkeypatch):
    focus.request_interruption(canonical_repo, "T708", "Original diversion")
    path = canonical_repo / ".agents/working/task-focus-v1.json"
    snapshot = focus._get_parent_task_snapshot

    def externally_changed(*args, **kwargs):
        result = snapshot(*args, **kwargs)
        value = json.loads(path.read_text())
        value["active_focus"]["child_focus"] = "External edit"
        path.write_text(json.dumps(value))
        return result

    monkeypatch.setattr(focus, "_get_parent_task_snapshot", externally_changed)
    with pytest.raises(focus.TaskFocusError, match="bytes changed"):
        focus.request_interruption(canonical_repo, "T708", "New diversion")
    assert (
        json.loads(path.read_text())["active_focus"]["child_focus"] == "External edit"
    )


def test_postcommit_recovery_and_receipt_led_reverse(canonical_repo, monkeypatch):
    atomic = focus._atomic

    def fail_receipt(repo, relative, content, **kwargs):
        if relative.startswith(".agents/working/receipts/"):
            raise OSError("receipt publication interrupted")
        return atomic(repo, relative, content, **kwargs)

    monkeypatch.setattr(focus, "_atomic", fail_receipt)
    with pytest.raises(OSError, match="receipt publication"):
        focus.request_interruption(canonical_repo, "T708", "Fix startup")
    pending = canonical_repo / ".agents/working/task-focus-pending.json"
    receipt_id = json.loads(pending.read_text())["receipt_id"]
    with pytest.raises(focus.TaskFocusError, match="Pending"):
        focus.get_focus_state(canonical_repo)
    monkeypatch.setattr(focus, "_atomic", atomic)
    assert focus.recover_focus(canonical_repo)["state"] == "applied"
    assert focus.recover_focus(canonical_repo)["state"] == "not_required"
    assert focus.get_focus_state(canonical_repo)["revision"] == 1
    reversed_state = focus.reverse_focus(canonical_repo, receipt_id)
    assert reversed_state["state"]["active_focus"] is None
    assert reversed_state["revision"] == 2
    with pytest.raises(focus.TaskFocusError, match="after drift"):
        focus.reverse_focus(canonical_repo, receipt_id)


def test_malformed_pending_receipt_is_preserved_for_review(canonical_repo):
    path = canonical_repo / ".agents/working/task-focus-pending.json"
    path.parent.mkdir(parents=True)
    malformed = {
        "owner": focus.OWNER,
        "repo_scope": str(canonical_repo),
        "receipt_id": "fake",
        "pre_hash": None,
        "post_hash": "bad",
    }
    path.write_text(json.dumps(malformed))
    original = path.read_bytes()
    with pytest.raises(focus.TaskFocusError):
        focus.recover_focus(canonical_repo)
    assert path.read_bytes() == original


def test_focus_recovery_enforces_identity_scope(canonical_repo, monkeypatch):
    atomic = focus._atomic

    def fail_receipt(repo, relative, content, **kwargs):
        if relative.startswith(".agents/working/receipts/"):
            raise OSError("receipt publication interrupted")
        return atomic(repo, relative, content, **kwargs)

    monkeypatch.setattr(focus, "_atomic", fail_receipt)
    with pytest.raises(OSError, match="receipt publication"):
        focus.request_interruption(
            canonical_repo,
            "T708",
            "Scoped interruption",
            conversation_id="conv-123",
            client_id="codex:workspace-shield",
            profile_id="alice",
        )
    monkeypatch.setattr(focus, "_atomic", atomic)

    # 1. Recovery with mismatched conversation_id is refused
    with pytest.raises(focus.TaskFocusError, match="scope mismatch"):
        focus.recover_focus(
            canonical_repo,
            conversation_id="conv-different",
            client_id="codex:workspace-shield",
            profile_id="alice",
        )

    # 2. Recovery with mismatched client_id is refused
    with pytest.raises(focus.TaskFocusError, match="scope mismatch"):
        focus.recover_focus(
            canonical_repo,
            conversation_id="conv-123",
            client_id="other:client",
            profile_id="alice",
        )

    # 3. Recovery with mismatched profile_id is refused
    with pytest.raises(focus.TaskFocusError, match="scope mismatch"):
        focus.recover_focus(
            canonical_repo,
            conversation_id="conv-123",
            client_id="codex:workspace-shield",
            profile_id="bob",
        )

    # 4. Recovery with no identities supplied is refused because receipt is scoped
    with pytest.raises(focus.TaskFocusError, match="scope mismatch"):
        focus.recover_focus(canonical_repo)

    # 5. Recovery with matching identities succeeds
    rec = focus.recover_focus(
        canonical_repo,
        conversation_id="conv-123",
        client_id="codex:workspace-shield",
        profile_id="alice",
    )
    assert rec["success"] is True
    assert rec["state"] == "applied"
