"""Exact managed file approval and recoverable source restoration, without a model."""

import base64
import copy
import json
import os
from pathlib import Path

import pytest

import liaison
from anisguard.liaison import liaison_host as host
from anisguard.platform import deployment_transaction
from tests.test_liaison_host import FakeCodex, execution
from tests.test_liaison_host import agenda as host_agenda

agenda = host_agenda


class FileTransport(FakeCodex):
    def start_turn(self, params, on_event):
        result = super().start_turn(params, on_event)
        self.changes = []
        for name in self.change_paths:
            original = (self.repo / name).read_text()
            self.changes.append(
                {
                    "path": str(self.repo / name),
                    "kind": {"type": "update"},
                    "diff": f"@@ -1 +1 @@\n-{original}+approved fixture change\n",
                }
            )
        on_event(
            {
                "method": "item/started",
                "params": {
                    "threadId": "thread-a",
                    "turnId": "turn-a",
                    "item": {
                        "type": "fileChange",
                        "id": "file-item",
                        "changes": self.changes,
                    },
                },
            }
        )
        on_event(
            {
                "id": 77,
                "method": host.FILE_APPROVAL,
                "params": {
                    "threadId": "thread-a",
                    "turnId": "turn-a",
                    "itemId": "file-item",
                },
            }
        )
        return result

    def send(self, packet):
        self.calls.append(("approval-response", copy.deepcopy(packet)))
        if packet["result"]["decision"] == "accept":
            for change in self.changes:
                Path(change["path"]).write_text("approved fixture change\n")
            self.events.insert(
                0,
                {
                    "method": "item/completed",
                    "params": {
                        "threadId": "thread-a",
                        "turnId": "turn-a",
                        "item": {
                            "id": "file-item",
                            "type": "fileChange",
                            "status": "completed",
                            "changes": self.changes,
                        },
                    },
                },
            )


def run_change(agenda, callback=None):
    repo, envelope, _ = agenda
    fake = FileTransport(repo)
    fake.change_paths = envelope["allowed_paths"]

    def decide():
        approval = execution(repo)["approval"]
        assert approval["validation"]["overall_status"] == "unknown"
        host.respond_approval(
            repo, envelope["request_id"], approval["request_sha256"], "accept"
        )
        if callback:
            callback(repo, approval)

    preview = host.preview_start(repo, envelope)
    saved = host.start(
        repo,
        envelope,
        preview["preview_id"],
        _transport_factory=lambda *args: fake,
        _approval_wait=decide,
    )["records"][0]
    return repo, saved, fake


@pytest.fixture
def approved_change(agenda):
    repo, saved, fake = run_change(agenda)
    assert saved["state"] == "completed"
    receipts = list((repo / host.APPROVAL_RECOVERY_RELATIVE).glob("*.json"))
    assert len(receipts) == 1
    receipt = json.loads(receipts[0].read_text())
    assert (
        receipt["validation_sha256"] == saved["approval"]["validation"]["report_sha256"]
    )
    assert (
        base64.b64decode(receipt["files"]["proof.txt"]["bytes_b64"])
        == b"inert source evidence\n"
    )
    return repo, saved, receipts[0]


def test_candidate_report_blocks_invalid_python_before_owner_accept(tmp_path):
    source = tmp_path / "example.py"
    source.write_text("value = 1\n")
    record = {
        "thread_id": "thread-a",
        "turn_id": "turn-a",
        "envelope": {"allowed_paths": ["example.py"]},
    }
    packet = {
        "id": 1,
        "method": host.FILE_APPROVAL,
        "params": {
            "threadId": "thread-a",
            "turnId": "turn-a",
            "itemId": "file-a",
        },
    }
    files = {
        "file-a": [
            {
                "path": str(source),
                "kind": {"type": "update"},
                "diff": "@@ -1 +1 @@\n-value = 1\n+def broken(\n",
            }
        ]
    }
    approval = host._approval_details(tmp_path, record, packet, files)
    assert approval["allowed_decisions"] == ["decline"]
    assert approval["validation"]["overall_status"] == "fail"
    assert any(
        check["id"] == "syntax.python:example.py" and check["status"] == "fail"
        for check in approval["validation"]["checks"]
    )
    assert source.read_text() == "value = 1\n"


def test_validation_digest_cannot_be_changed_after_display(approved_change):
    repo, saved, _ = approved_change
    approval = copy.deepcopy(saved["approval"])
    # Return to the displayed preimage so this tests the report binding itself.
    (repo / "proof.txt").write_text("inert source evidence\n")
    approval["validation"]["overall_status"] = "pass"
    with pytest.raises(host.HostError, match="validation"):
        host._verify_file_validation(repo, approval)


def test_source_drift_after_owner_decision_never_forwards_accept(agenda):
    repo, saved, fake = run_change(
        agenda, lambda repo, _: (repo / "proof.txt").write_text("owner's later work\n")
    )
    assert saved["state"] != "completed"
    assert (repo / "proof.txt").read_text() == "owner's later work\n"
    assert not [item for item in fake.calls if item[0] == "approval-response"]


def test_actual_source_reverse_is_preview_bound_and_idempotent(approved_change):
    repo, saved, receipt = approved_change
    preview = host.preview_file_reverse(repo, receipt.stem)
    assert not preview["already_restored"]
    with pytest.raises(host.HostError, match="drifted"):
        host.reverse_files(repo, receipt.stem, "0" * 64)
    result = host.reverse_files(repo, receipt.stem, preview["preview_id"])
    assert (repo / "proof.txt").read_bytes() == b"inert source evidence\n"
    reverse = json.loads((repo / result["reversal_receipt"]).read_text())
    assert reverse["status"] == "applied"
    assert (
        base64.b64decode(reverse["files"]["proof.txt"]["before_bytes_b64"])
        == b"approved fixture change\n"
    )
    assert host.reverse_files(repo, receipt.stem, preview["preview_id"])[
        "already_restored"
    ]
    # Restoring files does not rewrite the board or retrospectively certify the answer.
    with pytest.raises(host.HostError, match="source is absent or drifted"):
        host.result_for_review(repo, saved["request_id"])
    (repo / "proof.txt").write_text("owner work after restoration\n")
    with pytest.raises(host.HostError, match="later file changes"):
        host.reverse_files(repo, receipt.stem, preview["preview_id"])


def test_same_task_new_claim_prevents_recovery(approved_change, monkeypatch):
    repo, saved, receipt = approved_change
    preview = host.preview_file_reverse(repo, receipt.stem)
    original_state = liaison._state
    task_id = saved["envelope"]["task_id"]

    def reclaimed(scope):
        state, raw = original_state(scope)
        state = copy.deepcopy(state)
        state["tasks"][task_id]["claim"]["actor"] = "other-worker"
        return state, raw

    monkeypatch.setattr(liaison, "_state", reclaimed)
    with pytest.raises(liaison.LiaisonError, match="overlap"):
        host.preview_file_reverse(repo, receipt.stem)
    with pytest.raises(liaison.LiaisonError, match="overlap"):
        host.reverse_files(repo, receipt.stem, preview["preview_id"])
    assert (repo / "proof.txt").read_bytes() == b"approved fixture change\n"


@pytest.mark.parametrize("drift", ["content", "mode", "hardlink", "symlink", "missing"])
def test_source_reverse_preserves_later_or_unsafe_files(approved_change, drift):
    repo, _, receipt = approved_change
    preview = host.preview_file_reverse(repo, receipt.stem)
    source = repo / "proof.txt"
    if drift == "content":
        source.write_bytes(b"later work\n")
    elif drift == "mode":
        source.chmod(0o700)
    elif drift == "hardlink":
        os.link(source, repo / "second-link")
    elif drift == "symlink":
        source.rename(repo / "retained-proof.txt")
        source.symlink_to(repo / "retained-proof.txt")
    else:
        source.rename(repo / "retained-proof.txt")
    with pytest.raises((liaison.LiaisonError, OSError)):
        host.reverse_files(repo, receipt.stem, preview["preview_id"])
    assert not list(receipt.parent.glob("*.reverse-*.json"))
    if drift == "content":
        assert source.read_bytes() == b"later work\n"


@pytest.mark.parametrize(
    "field,value", [("sha256", "0" * 64), ("bytes_b64", "not base64!"), ("uid", -1)]
)
def test_source_reverse_refuses_corrupt_recovery_payload(approved_change, field, value):
    repo, _, receipt = approved_change
    data = json.loads(receipt.read_text())
    data["files"]["proof.txt"][field] = value
    receipt.write_text(json.dumps(data))
    with pytest.raises((liaison.LiaisonError, ValueError)):
        host.preview_file_reverse(repo, receipt.stem)
    assert (repo / "proof.txt").read_bytes() == b"approved fixture change\n"


def test_source_reverse_rechecks_at_atomic_boundary_and_retains_failure(
    approved_change, monkeypatch
):
    repo, _, receipt = approved_change
    preview = host.preview_file_reverse(repo, receipt.stem)
    atomic = deployment_transaction.atomic

    def race(path, content, mode=0o600, **kwargs):
        if Path(path) == repo / "proof.txt":
            Path(path).write_bytes(b"concurrent owner edit\n")
        return atomic(path, content, mode, **kwargs)

    monkeypatch.setattr(deployment_transaction, "atomic", race)
    with pytest.raises(host.HostError, match="later file changes"):
        host.reverse_files(repo, receipt.stem, preview["preview_id"])
    assert (repo / "proof.txt").read_bytes() == b"concurrent owner edit\n"
    attempts = list(receipt.parent.glob("*.reverse-*.json"))
    assert len(attempts) == 1
    assert json.loads(attempts[0].read_text())["status"] == "failed"
    assert receipt.exists()


def test_file_reverse_cli_exposes_exact_preview_without_provider_call(
    approved_change, capsys
):
    repo, _, receipt = approved_change
    assert (
        host.main(
            [
                "file-reverse-preview",
                "--repo",
                str(repo),
                "--file-receipt",
                receipt.stem,
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["files"][0]["path"] == "proof.txt"
    assert result["preview_id"]
    assert (repo / "proof.txt").read_bytes() == b"approved fixture change\n"


@pytest.mark.parametrize(
    "tamper", ["consistent_preimage", "validation_hash", "request_type"]
)
def test_recovery_receipt_cannot_replace_the_bound_original(approved_change, tamper):
    repo, _, receipt = approved_change
    data = json.loads(receipt.read_text())
    if tamper == "consistent_preimage":
        substituted = b"substitute original that was never approved\n"
        entry = data["files"]["proof.txt"]
        entry["bytes_b64"] = base64.b64encode(substituted).decode("ascii")
        entry["sha256"] = liaison._sha(substituted)
    elif tamper == "validation_hash":
        data["validation_sha256"] = "0" * 64
    else:
        data["request_id"] = []
    receipt.write_text(json.dumps(data))
    with pytest.raises(host.HostError):
        host.preview_file_reverse(repo, receipt.stem)
    assert (repo / "proof.txt").read_bytes() == b"approved fixture change\n"


def test_terminal_record_with_unverified_child_exit_cannot_restore_source(
    approved_change,
):
    repo, saved, receipt = approved_change
    host._change(repo, saved["request_id"], owned_process_pid=os.getpid())
    with pytest.raises(host.HostError, match="verified host exit"):
        host.preview_file_reverse(repo, receipt.stem)
    assert (repo / "proof.txt").read_bytes() == b"approved fixture change\n"


def test_other_unresolved_source_request_prevents_recovery(
    approved_change, monkeypatch
):
    repo, saved, receipt = approved_change
    inspect_records = host._inspect_records
    other = {**saved, "request_id": "other-request", "state": "running"}

    def inspect_scope(repo, request_id):
        records = inspect_records(repo, request_id)
        return records + [other] if request_id is None else records

    monkeypatch.setattr(host, "_inspect_records", inspect_scope)
    with pytest.raises(host.HostError, match="Another unresolved host"):
        host.preview_file_reverse(repo, receipt.stem)
    assert (repo / "proof.txt").read_bytes() == b"approved fixture change\n"


def test_partial_two_file_reverse_can_resume_from_a_fresh_preview(agenda, monkeypatch):
    from tests.test_liaison_host import update

    repo, envelope, _ = agenda
    update(repo, "release_claim", actor="worker", client="codex", task_id="task-a")
    (repo / "second.txt").write_text("second original\n")
    update(
        repo,
        "submit_task",
        task_id="task-b",
        title="Two file proof",
        brief="Inert source approval",
        success_condition="Review both files",
        declared_files=["proof.txt", "second.txt"],
        depends_on=[],
    )
    claim = update(
        repo,
        "claim_task",
        actor="worker",
        client="codex",
        task_id="task-b",
        lease_seconds=600,
        files=["proof.txt", "second.txt"],
    )
    binding = host.task_binding(repo, "session-a", "task-b")
    envelope = {
        **envelope,
        "task_id": "task-b",
        "allowed_paths": ["proof.txt", "second.txt"],
        **{
            key: binding[key]
            for key in (
                "brief_hash",
                "acceptance_hash",
                "task_fingerprint",
                "claim_fingerprint",
            )
        },
    }
    repo, saved, _ = run_change((repo, envelope, claim))
    assert saved["state"] == "completed"
    receipt = next((repo / host.APPROVAL_RECOVERY_RELATIVE).glob("*.json"))
    preview = host.preview_file_reverse(repo, receipt.stem)
    atomic = deployment_transaction.atomic

    def stop_second(path, content, mode=0o600, **kwargs):
        if Path(path) == repo / "second.txt":
            raise OSError("fixture storage interruption")
        return atomic(path, content, mode, **kwargs)

    monkeypatch.setattr(deployment_transaction, "atomic", stop_second)
    with pytest.raises(OSError, match="fixture storage interruption"):
        host.reverse_files(repo, receipt.stem, preview["preview_id"])
    assert (repo / "proof.txt").read_bytes() == b"inert source evidence\n"
    assert (repo / "second.txt").read_bytes() == b"approved fixture change\n"
    first_attempt = next(receipt.parent.glob("*.reverse-*.json"))
    assert json.loads(first_attempt.read_text())["status"] == "failed"
    monkeypatch.setattr(deployment_transaction, "atomic", atomic)
    resumed = host.preview_file_reverse(repo, receipt.stem)
    assert resumed["preview_id"] != preview["preview_id"]
    result = host.reverse_files(repo, receipt.stem, resumed["preview_id"])
    assert (repo / "proof.txt").read_bytes() == b"inert source evidence\n"
    assert (repo / "second.txt").read_bytes() == b"second original\n"
    assert (
        json.loads((repo / result["reversal_receipt"]).read_text())["status"]
        == "applied"
    )
    assert json.loads(first_attempt.read_text())["status"] == "failed"
    assert receipt.exists()


def test_legacy_preimage_receipts_are_preserved_without_invented_binding(
    approved_change,
):
    repo, _, receipt = approved_change
    data = json.loads(receipt.read_text())
    for key in ["generated_by", "schema_version", "validation_sha256"]:
        data.pop(key)
    legacy = json.dumps(data).encode()
    receipt.write_bytes(legacy)
    with pytest.raises(host.HostError, match="Unsupported or unowned"):
        host.preview_file_reverse(repo, receipt.stem)
    assert receipt.read_bytes() == legacy
    assert (repo / "proof.txt").read_bytes() == b"approved fixture change\n"
