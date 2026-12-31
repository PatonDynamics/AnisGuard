"""Direct unit tests for compaction_pipeline.py save-first handoff and locking."""

from __future__ import annotations

from pathlib import Path

import pytest

from anisguard.core import compaction_pipeline


def test_digest_is_deterministic_across_key_order():
    first = compaction_pipeline._digest({"b": 2, "a": 1})
    second = compaction_pipeline._digest({"a": 1, "b": 2})
    assert first == second
    assert len(first) == 64


def test_verified_handoff_rechecks_native_record_fields(tmp_path):
    guard = compaction_pipeline.guard
    relative = ".agents/memory/episodic_memory.md"
    memory = tmp_path / relative
    memory.parent.mkdir(parents=True)
    record = {
        "kind": "handoff",
        "summary": "[handoff:0123456789abcdefabcd] Do not enter while the gate is closed.",
        "evidence": "qualification-note.md",
        "confidence": "verified",
        "next_step": "Check the gate.",
    }
    body = (
        "# Episodic Memory\n\n### Episode fixture\n"
        "- Source: mcp:record_memory_checkpoint\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-11-19T00:00:00Z\n"
        + "".join(f"- {label}: {record[key]}\n" for key, label in guard.FIELDS.items())
    )
    memory.write_text(body, encoding="utf-8")
    assert guard.read_verified_manifest_files(tmp_path, [record]) == [f"{relative}:3"]
    memory.write_text(
        body.replace("Check the gate.", "Use the gate."), encoding="utf-8"
    )
    with pytest.raises(guard.GuardError, match="fields have drifted"):
        guard.read_verified_manifest_files(tmp_path, [record])


def test_repository_rejects_relative_or_unprepared_paths(tmp_path: Path):
    with pytest.raises(compaction_pipeline.PipelineError):
        compaction_pipeline._repository(Path("relative/repo"))
    with pytest.raises((compaction_pipeline.PipelineError, FileNotFoundError)):
        compaction_pipeline._repository(tmp_path)


def test_run_save_first_blocks_invalid_inputs_without_compaction(tmp_path: Path):
    result = compaction_pipeline.run_save_first(
        tmp_path,
        {"hook_event_name": "WrongEvent", "cwd": str(tmp_path)},
        {},
        lambda *args, **kwargs: {},
    )
    assert result["status"] == "blocked"
    assert result["memory_verified"] is False
    assert result["compaction_requested"] is False
    assert result["automatic_replay_allowed"] is False


def test_pipeline_lock_serializes_and_validates_owner_identity(tmp_path: Path):
    working = tmp_path / ".agents" / "working"
    working.mkdir(parents=True)
    with compaction_pipeline._pipeline_lock(tmp_path):
        with pytest.raises(
            compaction_pipeline.PipelineError,
            match="another save-first pipeline is active",
        ):
            with compaction_pipeline._pipeline_lock(tmp_path):
                pass


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / compaction_pipeline.guard.FRONTIER_PATH).write_text(
        '{"next_action":"verify pipeline"}\n',
        encoding="utf-8",
    )
    compaction_pipeline.guard._write_managed_state(
        repo,
        compaction_pipeline.OWNER_PATH,
        {
            "schema_version": 1,
            "kind": "anisguard_owner_event",
            "repo_scope": str(repo),
            "latest_owner_request_sha256": "a" * 64,
        },
    )
    return repo


def _valid_journal_entry(
    repo: Path,
    *,
    request_id: str = "compact-" + "1" * 24,
    status: str = "verified",
    turn_id: str = "turn-1",
) -> dict[str, object]:
    event_key = compaction_pipeline._digest(
        {
            "repo_scope": str(repo),
            "session_id": "sess-1",
            "turn_id": turn_id,
        }
    )
    entry: dict[str, object] = {
        "request_id": request_id,
        "event_key": event_key,
        "session_id": "sess-1",
        "turn_id": turn_id,
        "trigger": "manual",
        "status": status,
        "checkpoint_sha256": "b" * 64,
        "owner_request_sha256": "a" * 64,
        "draft_sha256": "c" * 64,
    }
    if status != "pending":
        entry["checkpoint_locator"] = ".agents/memory/episodic_memory.md:10"
    return entry


def _mock_save_first(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_prepare(repo, owner_event, draft, trigger, policy_path):
        event = {
            "repo_scope": str(repo),
            "session_id": owner_event["session_id"],
            "turn_id": owner_event["turn_id"],
            "trigger": trigger,
        }
        checkpoint = {
            "kind": "episodic",
            "summary": "verified stage 4 milestone",
            "confidence": "verified",
            "evidence": "pytest",
        }
        return event, {"repo_scope": str(repo)}, checkpoint, b"{}", "d" * 64

    monkeypatch.setattr(compaction_pipeline, "_prepare", fake_prepare)
    monkeypatch.setattr(
        compaction_pipeline.guard,
        "save_and_verify",
        lambda *_args, **_kwargs: ".agents/memory/episodic_memory.md:12",
    )
    monkeypatch.setattr(
        compaction_pipeline,
        "_revalidate",
        lambda *_args, **_kwargs: None,
    )


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        (
            lambda entry: entry.update(request_id="bad-request-id"),
            "invalid request",
        ),
        (
            lambda entry: entry.update(status="bogus"),
            "invalid request",
        ),
        (
            lambda entry: entry.update(checkpoint_sha256="not-a-digest"),
            "invalid binding",
        ),
        (
            lambda entry: entry.pop("checkpoint_locator", None),
            "invalid checkpoint locator",
        ),
    ],
)
def test_journal_rejects_corrupted_entries(tmp_path: Path, mutator, message: str):
    repo = _init_repo(tmp_path)
    entry = _valid_journal_entry(repo)
    request_id = str(entry["request_id"])
    mutator(entry)
    compaction_pipeline.guard._write_managed_state(
        repo,
        compaction_pipeline.JOURNAL_PATH,
        {
            "schema_version": 1,
            "kind": compaction_pipeline.JOURNAL_KIND,
            "repo_scope": str(repo),
            "requests": {request_id: entry},
        },
    )
    with pytest.raises(compaction_pipeline.PipelineError, match=message):
        compaction_pipeline._journal(repo)


def test_write_journal_enforces_max_json_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    repo = _init_repo(tmp_path)
    monkeypatch.setattr(compaction_pipeline, "MAX_JOURNAL_BYTES", 32)
    with pytest.raises(
        compaction_pipeline.PipelineError,
        match="pipeline journal is full",
    ):
        compaction_pipeline._write_journal(
            repo,
            {
                "schema_version": 1,
                "kind": compaction_pipeline.JOURNAL_KIND,
                "repo_scope": str(repo),
                "requests": {"compact-" + "1" * 24: _valid_journal_entry(repo)},
            },
        )


def test_run_save_first_checkpoint_verified_without_compaction_callback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    repo = _init_repo(tmp_path)
    _mock_save_first(monkeypatch)
    owner_event = {
        "hook_event_name": "UserPromptSubmit",
        "cwd": str(repo),
        "session_id": "sess-1",
        "turn_id": "turn-verified",
        "prompt": "save milestone",
    }
    result = compaction_pipeline.run_save_first(
        repo,
        owner_event,
        {"summary": "verified stage 4"},
        lambda *args, **kwargs: {},
        request_compaction=None,
    )
    assert result["status"] == "checkpoint_verified"
    assert result["memory_verified"] is True
    assert result["compaction_requested"] is False
    assert result["checkpoint_locator"] == ".agents/memory/episodic_memory.md:12"


def test_run_save_first_compaction_requested_and_replay_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    repo = _init_repo(tmp_path)
    _mock_save_first(monkeypatch)
    owner_event = {
        "hook_event_name": "UserPromptSubmit",
        "cwd": str(repo),
        "session_id": "sess-1",
        "turn_id": "turn-req",
        "prompt": "compact now",
    }
    calls = []

    def accept_compaction(request: dict[str, object]) -> dict[str, object]:
        calls.append(request)
        return {**request, "accepted": True}

    first = compaction_pipeline.run_save_first(
        repo,
        owner_event,
        {"summary": "verified stage 4"},
        lambda *args, **kwargs: {},
        request_compaction=accept_compaction,
    )
    assert first["status"] == "compaction_requested"
    assert first["compaction_requested"] is True
    assert first["memory_verified"] is True
    assert first["automatic_replay_allowed"] is False
    assert len(calls) == 1

    replay = compaction_pipeline.run_save_first(
        repo,
        owner_event,
        {"summary": "retry should refuse"},
        lambda *args, **kwargs: {},
        request_compaction=accept_compaction,
    )
    assert replay["status"] == "replay_refused"
    assert replay["previous_status"] == "compaction_requested"
    assert replay["compaction_requested"] is False
    assert replay["verified_checkpoint_is_current"] is False
    assert replay["memory_verified"] is False
    assert len(calls) == 1


def test_run_save_first_compaction_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    repo = _init_repo(tmp_path)
    _mock_save_first(monkeypatch)
    owner_event = {
        "hook_event_name": "UserPromptSubmit",
        "cwd": str(repo),
        "session_id": "sess-1",
        "turn_id": "turn-rej",
        "prompt": "compact rejected",
    }
    result = compaction_pipeline.run_save_first(
        repo,
        owner_event,
        {"summary": "verified stage 4"},
        lambda *args, **kwargs: {},
        request_compaction=lambda req: {**req, "accepted": False},
    )
    assert result["status"] == "compaction_rejected"
    assert result["compaction_requested"] is False
    assert result["memory_verified"] is True


def test_run_save_first_dispatch_uncertain_on_error_and_unbound_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    repo = _init_repo(tmp_path)
    _mock_save_first(monkeypatch)

    def raise_dispatch(_req: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("host transport dropped")

    errored = compaction_pipeline.run_save_first(
        repo,
        {
            "hook_event_name": "UserPromptSubmit",
            "cwd": str(repo),
            "session_id": "sess-1",
            "turn_id": "turn-err",
            "prompt": "compact error",
        },
        {"summary": "verified stage 4"},
        lambda *args, **kwargs: {},
        request_compaction=raise_dispatch,
    )
    assert errored["status"] == "dispatch_uncertain"
    assert errored["memory_verified"] is True
    assert errored["compaction_requested"] is False
    assert errored["automatic_replay_allowed"] is False

    unbound = compaction_pipeline.run_save_first(
        repo,
        {
            "hook_event_name": "UserPromptSubmit",
            "cwd": str(repo),
            "session_id": "sess-1",
            "turn_id": "turn-unbound",
            "prompt": "compact unbound",
        },
        {"summary": "verified stage 4"},
        lambda *args, **kwargs: {},
        request_compaction=lambda req: {
            **req,
            "accepted": True,
            "request_id": "compact-" + "f" * 24,
        },
    )
    assert unbound["status"] == "dispatch_uncertain"
    assert unbound["memory_verified"] is True
    assert unbound["compaction_requested"] is False
    assert unbound["automatic_replay_allowed"] is False
