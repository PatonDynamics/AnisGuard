"""Behavioral save-first gates; no hooks, provider calls or canonical memory writes."""

import hashlib
import importlib.util
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NATIVE_FIXTURE_BINARY = Path(
    os.environ.get("ANISGUARD_NATIVE_MCP_BINARY", ROOT / "gem-core")
)
_SPEC = importlib.util.spec_from_file_location(
    "compaction_guard_under_test", ROOT / "scripts/compaction_guard.py"
)
assert _SPEC and _SPEC.loader
guard = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(guard)


def text_result(text, **flags):
    return {"content": [{"type": "text", "text": text}], **flags}


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


@pytest.mark.parametrize(
    "invalid",
    [b"x" * 8193, b"\xff"],
    ids=["oversized-8193", "invalid-utf8"],
)
def test_handoff_source_rejects_genesis_the_controller_cannot_read(tmp_path, invalid):
    genesis = tmp_path / guard.GENESIS_PATH
    genesis.parent.mkdir(parents=True)
    content = "A valid UTF-8 foundation — nursery.\n".encode()
    genesis.write_bytes(content)
    assert guard._source_hash(tmp_path, genesis) == hashlib.sha256(content).hexdigest()
    boundary = b"x" * 8192
    genesis.write_bytes(boundary)
    assert guard._source_hash(tmp_path, genesis) == hashlib.sha256(boundary).hexdigest()
    genesis.write_bytes(invalid)
    with pytest.raises(guard.GuardError, match="Genesis is unavailable"):
        guard._source_hash(tmp_path, genesis)


@pytest.fixture
def prepared(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    frontier = repo / guard.FRONTIER_PATH
    frontier.parent.mkdir(parents=True)
    frontier.write_text('{"next_action":"verify controller"}\n')
    config_path = repo / guard.PROJECT_CONFIG
    config_path.parent.mkdir()
    config_path.write_text(
        "[mcp_servers.anisguard]\n"
        f'command = "{repo / "gem-core"}"\nargs = ["mcp"]\n'
        f'cwd = "{repo}"\nenv = {{ ANISGUARD_REPO_ROOT = "{repo}" }}\n'
    )
    (repo / "gem-core").write_text("inert fixture executable placeholder")
    state = {
        "schema_version": 1,
        "repo_scope": str(repo),
        "session_id": "thread-local",
        "turn_id": "turn-local",
        "latest_owner_request_sha256": "a" * 64,
        "objective": "Prepare save-first controller",
        "owner_corrections": ["Keep hooks uninstalled"],
        "next_step": "Review source-only guard qualification",
    }
    state_raw = json.dumps(state).encode()
    now = guard.time.time()
    handoff = {
        "schema_version": 1,
        "repo_scope": str(repo),
        "session_id": state["session_id"],
        "turn_id": state["turn_id"],
        "current_state_sha256": guard._sha(state_raw),
        "prepared_at": timestamp(now - 1),
        "expires_at": timestamp(now + 600),
        "source_hashes": {
            guard.FRONTIER_PATH: guard._sha(frontier.read_bytes()),
            guard.PROJECT_CONFIG: guard._sha(config_path.read_bytes()),
        },
        "checkpoint": {
            "kind": "handoff",
            "summary": (
                "Prepare save-first controller. Keep hooks uninstalled. "
                "Tests pass; actual client remains unqualified."
            ),
            "evidence": "tests/test_compaction_guard.py; source-only qualification",
            "confidence": "verified",
            "next_step": state["next_step"],
        },
        "selected_client_policy": guard._selected_client_policy(repo, config_path),
    }
    event = {
        "hook_event_name": "PreCompact",
        "trigger": "auto",
        "cwd": str(repo),
        "session_id": state["session_id"],
        "turn_id": state["turn_id"],
    }
    memory = repo / ".agents/memory"
    memory.mkdir()
    (memory / "episodic_memory.md").write_text("# Episodic Memory\n")
    owner_raw = json.dumps(
        {
            "schema_version": 1,
            "kind": "anisguard_owner_event",
            "repo_scope": str(repo),
            "session_id": state["session_id"],
            "turn_id": state["turn_id"],
            "latest_owner_request_sha256": state["latest_owner_request_sha256"],
            "observed_at": timestamp(now - 2),
        }
    ).encode()
    return repo, event, handoff, state_raw, now, owner_raw


def validated(prepared):
    return guard.validate_handoff(*prepared)


def record(checkpoint, *, archived=False, **changes):
    values = {**checkpoint, **changes}
    heading = "Archived episode" if archived else "Episode"
    lines = [f"### {heading} 2026-10-09T07:00:00Z"]
    lines += [f"- {label}: {values[key]}" for key, label in guard.FIELDS.items()]
    lines += [
        "- Source: mcp:record_memory_checkpoint",
        f"- Temporal-status: {'archived' if archived else 'active'}",
        "- Observed-at: 2026-10-09T07:00:00Z",
    ]
    return "\n".join(lines) + "\n"


class MemoryFixture:
    def __init__(self, repo, checkpoint, *, ack=None, archived=False, changes=None):
        self.repo = repo
        self.checkpoint = checkpoint
        self.calls = []
        self.ack = ack or "Repository checkpoint recorded at 2026-10-09T07:00:00Z; {}."
        self.status = {
            "server": {"bound_repository": str(repo)},
            "state": "healthy",
            "repository_tier_presence": {"episodic": True},
        }
        self.archived = archived
        self.changes = changes or {}
        self.readback = None

    def __call__(self, tool, arguments):
        self.calls.append((tool, arguments))
        assert arguments["repo_scope"] == str(self.repo)
        if tool == "get_memory_status":
            return text_result(json.dumps(self.status))
        if tool == "record_memory_checkpoint":
            tier = "archival" if self.archived else "episodic"
            (self.repo / f".agents/memory/{tier}_memory.md").write_text(
                record(self.checkpoint, archived=self.archived, **self.changes)
            )
            return text_result(self.ack)
        assert tool == "read_file_chunk"
        if self.readback is not None:
            return text_result(self.readback)
        path = self.repo / arguments["filepath"]
        start, end = arguments["start_line"], arguments["end_line"]
        rows = path.read_text().splitlines()[start - 1 : end]
        return text_result(
            f"### File chunk: `{path}` (lines {start}-{end})\n```\n"
            + "".join(f"{n} | {row}\n" for n, row in enumerate(rows, start))
            + "```"
        )


@pytest.mark.parametrize("trigger", ["auto", "manual"])
def test_current_handoff_saved_and_all_fields_retrieved(prepared, trigger):
    repo, event, handoff, state_raw, now, owner_raw = prepared
    event["trigger"] = trigger
    checkpoint = guard.validate_handoff(repo, event, handoff, state_raw, now, owner_raw)
    memory = MemoryFixture(repo, checkpoint)
    assert (
        guard.save_and_verify(repo, checkpoint, memory)
        == ".agents/memory/episodic_memory.md:1"
    )
    assert [tool for tool, _ in memory.calls] == [
        "get_memory_status",
        "record_memory_checkpoint",
        "read_file_chunk",
    ]


@pytest.mark.parametrize(
    "field,value",
    [
        ("repo_scope", "/foreign/repo"),
        ("session_id", "old-thread"),
        ("turn_id", "old-turn"),
        ("schema_version", 2),
    ],
)
def test_foreign_or_stale_handoff_denied_before_write(prepared, field, value):
    repo, event, handoff, state_raw, now, owner_raw = prepared
    handoff[field] = value
    with pytest.raises(guard.GuardError):
        guard.validate_handoff(repo, event, handoff, state_raw, now, owner_raw)


@pytest.mark.parametrize(
    "change", ["expired", "future", "excess_ttl", "state", "frontier", "request_digest"]
)
def test_freshness_and_owner_state_or_source_drift_denied(prepared, change):
    repo, event, handoff, state_raw, now, owner_raw = prepared
    if change == "expired":
        handoff["expires_at"] = timestamp(now - 0.001)
    elif change == "future":
        handoff["prepared_at"] = timestamp(now + 1)
    elif change == "excess_ttl":
        handoff["expires_at"] = timestamp(now + guard.MAX_HANDOFF_AGE_SECONDS + 1)
    elif change == "state":
        state_raw += b"\n"
    elif change == "frontier":
        (repo / guard.FRONTIER_PATH).write_text("changed")
    else:
        state = json.loads(state_raw)
        state["latest_owner_request_sha256"] = "invalid"
        state_raw = json.dumps(state).encode()
        handoff["current_state_sha256"] = guard._sha(state_raw)
    with pytest.raises(guard.GuardError):
        guard.validate_handoff(repo, event, handoff, state_raw, now, owner_raw)


@pytest.mark.parametrize(
    "field,value",
    [
        ("summary", "An older unrelated task completed"),
        ("summary", "Prepare save-first controller; hooks were installed"),
        ("next_step", "Resume stale task"),
        ("kind", "decision"),
        ("confidence", "certain"),
        ("evidence", ""),
    ],
)
def test_missing_objective_corrections_or_current_next_action_denied(
    prepared, field, value
):
    repo, event, handoff, state_raw, now, owner_raw = prepared
    handoff["checkpoint"][field] = value
    with pytest.raises(guard.GuardError):
        guard.validate_handoff(repo, event, handoff, state_raw, now, owner_raw)


@pytest.mark.parametrize("change", ["off", "foreign", "recovery"])
def test_memory_unavailable_or_wrong_native_binding_never_writes(prepared, change):
    repo = prepared[0]
    checkpoint = validated(prepared)
    memory = MemoryFixture(repo, checkpoint)
    if change == "off":
        memory.status["repository_tier_presence"]["episodic"] = False
    elif change == "foreign":
        memory.status["server"]["bound_repository"] = "/foreign/repo"
    else:
        memory.status["state"] = "recovery_required"
    with pytest.raises(guard.GuardError):
        guard.save_and_verify(repo, checkpoint, memory)
    assert len(memory.calls) == 1
    assert (
        repo / ".agents/memory/episodic_memory.md"
    ).read_text() == "# Episodic Memory\n"


@pytest.mark.parametrize(
    "ack",
    [
        "Error: repository memory is busy",
        "ok",
        "",
        "Checkpoint already exists; duplicate not written. Error: failure",
        "Checkpoint already exists; complete payload verified; "
        "duplicate not written. Error: failure",
    ],
)
def test_transport_success_is_insufficient_acknowledgement(prepared, ack):
    repo = prepared[0]
    checkpoint = validated(prepared)
    memory = MemoryFixture(repo, checkpoint)
    memory.ack = ack
    with pytest.raises(guard.GuardError):
        guard.save_and_verify(repo, checkpoint, memory)
    assert not any(tool == "read_file_chunk" for tool, _ in memory.calls)


@pytest.mark.parametrize(
    "ack",
    [
        "Checkpoint already exists; duplicate not written.",
        "Checkpoint already exists; complete payload verified; duplicate not written.",
    ],
)
@pytest.mark.parametrize("field", list(guard.FIELDS))
def test_duplicate_stale_field_denied_without_retry(prepared, field, ack):
    repo = prepared[0]
    checkpoint = validated(prepared)
    # A changed summary is absent; the other fields are found but fail comparison.
    memory = MemoryFixture(
        repo,
        checkpoint,
        ack=ack,
        changes={field: "old value"},
    )
    with pytest.raises(guard.GuardError):
        guard.save_and_verify(repo, checkpoint, memory)
    assert sum(tool == "record_memory_checkpoint" for tool, _ in memory.calls) == 1


@pytest.mark.parametrize(
    "ack",
    [
        "Checkpoint already exists; duplicate not written.",
        "Checkpoint already exists; complete payload verified; duplicate not written.",
    ],
)
def test_identical_archival_duplicate_is_verified_without_another_save(prepared, ack):
    repo = prepared[0]
    checkpoint = validated(prepared)
    memory = MemoryFixture(
        repo,
        checkpoint,
        ack=ack,
        archived=True,
    )
    assert (
        guard.save_and_verify(repo, checkpoint, memory)
        == ".agents/memory/archival_memory.md:1"
    )
    assert memory.calls[-1][1]["filepath"] == ".agents/memory/archival_memory.md"


@pytest.mark.parametrize("readback", ["query", "error", "truncated", "wrong_path"])
def test_query_echo_and_invalid_readback_never_authorize_compaction(prepared, readback):
    repo = prepared[0]
    checkpoint = validated(prepared)
    memory = MemoryFixture(repo, checkpoint)
    if readback == "query":
        memory.readback = "query: " + checkpoint["summary"]
    elif readback == "error":
        memory.readback = "Error: scoped read unavailable"
    else:
        memory.readback = (
            "### File chunk: `/foreign/repo/file` (lines 1-9)\n```\n"
            "… [byte budget reached]\n```"
        )
    with pytest.raises(guard.GuardError):
        guard.save_and_verify(repo, checkpoint, memory)


def test_changed_next_step_generates_distinct_native_dedup_summary(prepared):
    first = validated(prepared)
    repo, event, handoff, state_raw, now, owner_raw = prepared
    state = json.loads(state_raw)
    state["next_step"] = "Review new qualification evidence"
    handoff["checkpoint"]["next_step"] = state["next_step"]
    state_raw = json.dumps(state).encode()
    handoff["current_state_sha256"] = guard._sha(state_raw)
    second = guard.validate_handoff(repo, event, handoff, state_raw, now, owner_raw)
    assert first["summary"] != second["summary"]


def test_tool_error_flag_denies_even_valid_text():
    with pytest.raises(guard.GuardError):
        guard._tool_text(
            text_result(
                "Checkpoint already exists; duplicate not written.", isError=True
            )
        )


def run_cli(prepared, native):
    repo, event, handoff, state_raw, _, owner_raw = prepared
    (repo / "current.json").write_bytes(state_raw)
    owner_path = repo / ".agents/working/owner-event.json"
    owner_path.write_bytes(owner_raw)
    (owner_path.with_suffix(".json.receipt.json")).write_text(
        json.dumps(
            {
                "kind": "anisguard_owner_event_receipt",
                "repo_scope": str(repo),
                "state": "complete",
                "after_sha256": guard._sha(owner_raw),
            }
        )
    )
    (repo / "handoff.json").write_text(json.dumps(handoff))
    for filename, kind in (
        ("current.json", "anisguard_curated_compaction_state"),
        ("handoff.json", "anisguard_curated_handoff"),
    ):
        raw = (repo / filename).read_bytes()
        (repo / (filename + ".receipt.json")).write_text(
            json.dumps(
                {
                    "kind": kind + "_receipt",
                    "repo_scope": str(repo),
                    "state": "complete",
                    "after_sha256": guard._sha(raw),
                }
            )
        )
    authority_path = repo / "automation-authority.json"
    authority_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "anisguard_compaction_authority",
                "repo_scope": str(repo),
                "status": "active",
                "operations": [
                    "get_memory_status",
                    "record_memory_checkpoint",
                    "read_file_chunk",
                ],
                "native_sha256": guard._executable_sha(native),
                "controller_sha256": guard._executable_sha(Path(guard.__file__)),
                "selected_client_policy": handoff["selected_client_policy"],
                "owner_request_locator": "inert fixture authorization",
            }
        )
    )
    command = [
        sys.executable,
        str(ROOT / "scripts/compaction_guard.py"),
        "--repo",
        str(repo),
        "--handoff",
        "handoff.json",
        "--current-state",
        "current.json",
        "--owner-event",
        str(owner_path),
        "--native",
        str(native),
        "--native-sha256",
        hashlib.sha256(native.read_bytes()).hexdigest(),
        "--automation-authority",
        str(authority_path),
        "--authority-sha256",
        guard._sha(authority_path.read_bytes()),
    ]
    return subprocess.run(
        command, input=json.dumps(event), capture_output=True, text=True, timeout=15
    )


def test_actual_native_stdio_cli_saves_only_temporary_scoped_handoff(prepared):
    binary = NATIVE_FIXTURE_BINARY
    if not binary.is_file() or not os.access(binary, os.X_OK):
        pytest.skip("local native executable unavailable")
    repo = prepared[0]
    # A copied executable allows an exact reviewed binding inside the temp repo.
    native = repo / "gem-core"
    native.write_bytes(binary.read_bytes())
    native.chmod(0o700)
    result = run_cli(prepared, native)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["continue"] is True, result.stdout
    saved = (repo / ".agents/memory/episodic_memory.md").read_text()
    assert prepared[2]["checkpoint"]["next_step"] in saved
    assert not (repo / ".codex/hooks.json").exists()
    with guard.NativeMCP(repo, native) as connection:
        duplicate = connection.call(
            "record_memory_checkpoint",
            {
                "repo_scope": str(repo),
                **validated(prepared),
            },
        )
        assert guard._tool_text(duplicate) == (
            "Checkpoint already exists; complete payload verified; "
            "duplicate not written."
        )
    # The second run takes native's actual duplicate path and verifies the record.
    again = run_cli(prepared, native)
    assert json.loads(again.stdout)["continue"] is True, again.stdout
    assert (repo / ".agents/memory/episodic_memory.md").read_text() == saved
    # Rotate that same exact native record in the temp fixture; dedup uses both
    # tiers, so the third CLI run must verify archival evidence without re-saving.
    (repo / ".agents/memory/archival_memory.md").write_text(
        saved.replace("### Episode ", "### Archived episode ").replace(
            "Temporal-status: active", "Temporal-status: archived"
        )
    )
    (repo / ".agents/memory/episodic_memory.md").write_text("# Episodic Memory\n")
    with guard.NativeMCP(repo, native) as connection:
        duplicate = connection.call(
            "record_memory_checkpoint",
            {
                "repo_scope": str(repo),
                **validated(prepared),
            },
        )
        assert guard._tool_text(duplicate) == (
            "Checkpoint already exists; complete payload verified; "
            "duplicate not written."
        )
    archived = run_cli(prepared, native)
    assert json.loads(archived.stdout)["continue"] is True, archived.stdout
    assert "archival_memory.md" in json.loads(archived.stdout)["systemMessage"]
    assert (
        repo / ".agents/memory/episodic_memory.md"
    ).read_text() == "# Episodic Memory\n"


def test_cli_missing_arguments_returns_explicit_zero_exit_denial():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/compaction_guard.py")],
        input="{}",
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["continue"] is False


def test_duplicate_json_fields_rejected():
    with pytest.raises(guard.GuardError):
        guard._json(b'{"continue":true,"continue":false}')


def test_foreign_source_symlink_rejected(prepared, tmp_path):
    repo, event, handoff, state_raw, now, owner_raw = prepared
    foreign = tmp_path / "foreign.md"
    foreign.write_text("outside")
    (repo / "foreign.md").symlink_to(foreign)
    handoff["source_hashes"]["foreign.md"] = guard._sha(foreign.read_bytes())
    with pytest.raises(guard.GuardError):
        guard.validate_handoff(repo, event, handoff, state_raw, now, owner_raw)


def observe(prepared, prompt="Latest owner correction: leave hooks uninstalled"):
    repo, event, *_ = prepared
    submission = {**event, "hook_event_name": "UserPromptSubmit", "prompt": prompt}
    path = ".agents/working/owner-event.json"
    guard.observe_owner(repo, submission, path)
    return path


def draft_for(prepared):
    state = json.loads(prepared[3])
    return {
        "objective": state["objective"],
        "owner_corrections": state["owner_corrections"],
        "checkpoint": prepared[2]["checkpoint"],
    }


def test_owner_observer_saves_digest_only_with_receipt_and_prior_state(prepared):
    repo = prepared[0]
    path = observe(prepared, "first owner text")
    first = guard._verified_owner_event(repo, path)
    first_record = json.loads(first)
    assert first_record["latest_owner_request_sha256"] == guard._sha(
        b"first owner text"
    )
    assert "first owner text" not in first.decode()
    observe(prepared, "same-turn corrected owner text")
    second = guard._verified_owner_event(repo, path)
    assert json.loads(second)["turn_id"] == first_record["turn_id"]
    assert second != first
    previous = repo / (path + ".previous.json")
    assert previous.read_bytes() == first
    receipt = json.loads((repo / (path + ".receipt.json")).read_bytes())
    assert receipt["before_sha256"] == guard._sha(first)
    assert receipt["after_sha256"] == guard._sha(second)
    assert (repo / path).stat().st_mode & 0o777 == 0o600


def test_same_turn_owner_followup_invalidates_previously_prepared_handoff(prepared):
    repo, event, *_ = prepared
    path = observe(prepared, "owner request one")
    guard.prepare_handoff(
        repo,
        path,
        ".agents/working/current.json",
        ".agents/working/handoff.json",
        draft_for(prepared),
    )
    state_path = repo / ".agents/working/current.json"
    handoff_path = repo / ".agents/working/handoff.json"
    state = state_path.read_bytes()
    handoff = json.loads(handoff_path.read_bytes())
    guard.validate_handoff(
        repo,
        event,
        handoff,
        state,
        guard.time.time(),
        guard._verified_owner_event(repo, path),
    )
    observe(prepared, "same turn latest owner correction")
    # The independently observed digest changes; explicit curated facts stay
    # intact for the agent's next factual refresh, without trusting stale facts.
    assert state_path.read_bytes() == state
    with pytest.raises(guard.GuardError, match="latest observed owner prompt"):
        guard.validate_handoff(
            repo,
            event,
            handoff,
            state,
            guard.time.time(),
            guard._verified_owner_event(repo, path),
        )


def test_owner_observer_refuses_unowned_target(prepared):
    repo = prepared[0]
    path = repo / ".agents/working/owner-event.json"
    path.write_text('{"owner":"preserve"}')
    with pytest.raises(guard.GuardError, match="not guard-owned"):
        observe(prepared)
    assert path.read_text() == '{"owner":"preserve"}'


def test_owner_update_drift_leaves_pending_receipt_and_compaction_denied(
    prepared, monkeypatch
):
    repo = prepared[0]
    path = observe(prepared, "first owner request")
    atomic = guard._atomic_state

    def drift(target, payload):
        atomic(target, payload)
        if (
            target.name.endswith(".receipt.json")
            and json.loads(payload)["state"] == "pending"
        ):
            current_path = repo / path
            current = json.loads(current_path.read_bytes())
            current["drift"] = True
            current_path.write_text(json.dumps(current))

    monkeypatch.setattr(guard, "_atomic_state", drift)
    with pytest.raises(guard.GuardError, match="drifted before atomic apply"):
        observe(prepared, "second owner request")
    with pytest.raises(guard.GuardError, match="pending or has drifted"):
        guard._verified_owner_event(repo, path)


def test_native_deadline_denies_without_waiting_for_long_process(prepared):
    repo = prepared[0]
    fake = repo / "inert-native"
    fake.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n")
    fake.chmod(0o700)
    started = guard.time.monotonic()
    with pytest.raises(guard.GuardError, match="deadline exceeded"):
        with guard.NativeMCP(repo, fake, timeout=0.05):
            pytest.fail("unresponsive MCP unexpectedly initialized")
    assert guard.time.monotonic() - started < 2


def test_hardlinked_source_refused(prepared):
    repo, event, handoff, state_raw, now, owner_raw = prepared
    os.link(repo / guard.FRONTIER_PATH, repo / "linked-frontier.json")
    with pytest.raises(guard.GuardError, match="unlinked regular file"):
        guard.validate_handoff(repo, event, handoff, state_raw, now, owner_raw)


def test_cli_observe_and_prepare_are_usable_without_memory_write(prepared):
    repo, event, *_ = prepared
    base = [
        sys.executable,
        str(ROOT / "scripts/compaction_guard.py"),
        "--repo",
        str(repo),
        "--owner-event",
        ".agents/working/owner-event.json",
    ]
    submission = {
        **event,
        "hook_event_name": "UserPromptSubmit",
        "prompt": "latest owner request",
    }
    observed = subprocess.run(
        [*base, "--observe-owner"],
        input=json.dumps(submission),
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert observed.returncode == 0 and json.loads(observed.stdout) == {}
    prepared_result = subprocess.run(
        [
            *base,
            "--prepare",
            "--current-state",
            ".agents/working/current.json",
            "--handoff",
            ".agents/working/handoff.json",
        ],
        input=json.dumps(draft_for(prepared)),
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert json.loads(prepared_result.stdout)["status"] == "prepared", (
        prepared_result.stdout
    )
    assert (
        repo / ".agents/memory/episodic_memory.md"
    ).read_text() == "# Episodic Memory\n"


@pytest.mark.parametrize(
    "policy",
    [
        "enabled = false",
        'disabled_tools = ["record_memory_checkpoint"]',
        'enabled_tools = ["get_memory_status"]',
        'enabled_tools = "get_memory_status record_memory_checkpoint read_file_chunk"',
        'default_tools_approval_mode = "prompt"',
        'default_tools_approval_mode = "deny"',
        'default_tools_approval_mode = "unknown"',
    ],
)
def test_disabled_prompt_denied_unknown_or_malformed_effective_policy_refused(
    prepared, policy
):
    repo = prepared[0]
    config = repo / guard.PROJECT_CONFIG
    config.write_text(config.read_text() + policy + "\n")
    with pytest.raises(guard.GuardError):
        guard._selected_client_policy(repo, config)


def test_inherited_exact_policy_only_hashes_relevant_stanza_and_project_override(
    prepared, tmp_path
):
    repo = prepared[0]
    project = repo / guard.PROJECT_CONFIG
    inherited = tmp_path / "selected-codex-config.toml"
    stanza = project.read_text()
    inherited.write_text('model = "fixture-model"\n' + stanza)
    project.write_text("# Inherit the explicitly selected managed binding\n")
    first = guard._selected_client_policy(repo, inherited)
    inherited.write_text('model = "different-fixture-model"\n' + stanza)
    assert guard._selected_client_policy(repo, inherited) == first
    inherited.write_text(
        'model = "different-fixture-model"\n'
        + stanza
        + 'disabled_tools = ["record_memory_checkpoint"]\n'
    )
    with pytest.raises(guard.GuardError):
        guard._selected_client_policy(repo, inherited)
    inherited.write_text(stanza)
    project.write_text(stanza + "enabled = false\n")
    with pytest.raises(guard.GuardError):
        guard._selected_client_policy(repo, inherited)


@pytest.mark.parametrize("when", ["before", "during"])
def test_pending_observer_lock_always_refuses_old_receipt(prepared, monkeypatch, when):
    repo = prepared[0]
    path = observe(prepared)
    lock = repo / (path + ".lock")
    if when == "before":
        lock.touch()
    else:
        bounded = guard._read_bounded

        def appears(target, limit):
            result = bounded(target, limit)
            if target.name.endswith(".receipt.json"):
                lock.touch()
            return result

        monkeypatch.setattr(guard, "_read_bounded", appears)
    with pytest.raises(guard.GuardError, match="unfinished update"):
        guard._verified_owner_event(repo, path)
    assert lock.exists()


def test_directory_fsync_follows_each_atomic_state_replace(prepared, monkeypatch):
    synced = []
    real_fsync = guard.os.fsync

    def fsync(descriptor):
        synced.append(guard.stat.S_ISDIR(guard.os.fstat(descriptor).st_mode))
        real_fsync(descriptor)

    monkeypatch.setattr(guard.os, "fsync", fsync)
    observe(prepared)
    assert synced == [False, True, False, True, False, True]


def test_authority_mismatch_denies_before_native_invocation(prepared):
    repo = prepared[0]
    path = repo / "authority.json"
    path.write_text('{"kind":"unowned"}')
    with pytest.raises(guard.GuardError, match="authority has drifted"):
        guard._require_automation_authority(repo, str(path), "wrong", "native", {})


def test_memory_off_real_native_is_denied_without_enabling_it(prepared):
    binary = NATIVE_FIXTURE_BINARY
    if not binary.is_file() or not os.access(binary, os.X_OK):
        pytest.skip("local native executable unavailable")
    repo = prepared[0]
    native = repo / "gem-core"
    native.write_bytes(binary.read_bytes())
    native.chmod(0o700)
    episodic = repo / ".agents/memory/episodic_memory.md"
    episodic.unlink()
    result = run_cli(prepared, native)
    assert result.returncode == 0
    assert json.loads(result.stdout)["continue"] is False
    assert not episodic.exists()


def test_failed_curated_refresh_pending_receipt_refuses_old_action_without_lock(
    prepared, monkeypatch
):
    repo = prepared[0]
    owner_path = observe(prepared)
    current = ".agents/working/current.json"
    handoff = ".agents/working/handoff.json"
    guard.prepare_handoff(repo, owner_path, current, handoff, draft_for(prepared))
    old = (repo / current).read_bytes()
    atomic = guard._atomic_state

    def fail_after_pending(path, payload):
        atomic(path, payload)
        if path.name == "current.json.receipt.json":
            raise OSError("inert interrupted preparation")

    monkeypatch.setattr(guard, "_atomic_state", fail_after_pending)
    with pytest.raises(OSError):
        guard.prepare_handoff(repo, owner_path, current, handoff, draft_for(prepared))
    assert (repo / current).read_bytes() == old
    assert not (repo / (current + ".lock")).exists()
    with pytest.raises(guard.GuardError, match="pending or has drifted"):
        guard._verified_managed_state(
            repo, current, "anisguard_curated_compaction_state"
        )


@pytest.mark.parametrize("saved", [False, True])
def test_prompt_policy_only_allows_previously_saved_identical_handoff(prepared, saved):
    repo = prepared[0]
    checkpoint = validated(prepared)
    memory = MemoryFixture(repo, checkpoint)
    if saved:
        (repo / ".agents/memory/episodic_memory.md").write_text(record(checkpoint))
        assert guard.save_and_verify(repo, checkpoint, memory, allow_save=False)
        assert [tool for tool, _ in memory.calls] == [
            "get_memory_status",
            "read_file_chunk",
        ]
    else:
        with pytest.raises(
            guard.GuardError, match="normal host checkpoint approval path"
        ):
            guard.save_and_verify(repo, checkpoint, memory, allow_save=False)
        assert [tool for tool, _ in memory.calls] == ["get_memory_status"]


def test_effective_checkpoint_prompt_selects_verify_only_policy(prepared):
    repo = prepared[0]
    config = repo / guard.PROJECT_CONFIG
    config.write_text(
        config.read_text()
        + """
default_tools_approval_mode = "prompt"
[mcp_servers.anisguard.tools.get_memory_status]
approval_mode = "approve"
[mcp_servers.anisguard.tools.read_file_chunk]
approval_mode = "approve"
"""
    )
    policy = guard._selected_client_policy(repo, config)
    assert policy["checkpoint_write_allowed"] is False


@pytest.mark.parametrize("failure", ["missing", "nonzero"])
def test_exact_candidate_command_blocks_controller_startup_failures(tmp_path, failure):
    argv = shlex.split(
        guard.hook_command(
            tmp_path / "missing-controller.py",
            "unavailable",
            ["--repo", str(tmp_path)],
        )
    )
    controller = tmp_path / "controller.py"
    argv[3] = str(controller)
    if failure == "nonzero":
        controller.write_text("raise SystemExit(3)\n")
        argv[4] = guard._sha(controller.read_bytes())
    result = subprocess.run(argv, input=b"{}", capture_output=True, timeout=30)
    assert result.returncode == 0
    assert json.loads(result.stdout)["continue"] is False


def manifest_draft(prepared):
    objective = (
        "Complete the personal AnisGuard build using actual repository context, "
        "reviewed memory and graph evidence; retain the original acceptance "
        "requirements until every connected consumer is qualified."
    )
    corrections = [
        f"Correction {index}: preserve the complete condition for owner request {index}; "
        "save reviewed repository facts only when their exact source and scope are "
        "known, retain exceptions, and refuse compaction if readback fails."
        for index in range(1, 9)
    ]
    checkpoint = prepared[2]["checkpoint"]
    return {
        "objective": objective,
        "owner_corrections": corrections,
        "checkpoint_manifest": {
            "schema_version": 1,
            "records": [
                {**checkpoint, "summary": fact} for fact in [objective, *corrections]
            ],
        },
    }


def prepare_manifest(prepared):
    repo = prepared[0]
    owner_path = observe(prepared)
    draft = manifest_draft(prepared)
    result = guard.prepare_handoff(
        repo,
        owner_path,
        ".agents/working/current.json",
        ".agents/working/handoff.json",
        draft,
    )
    return draft, result["checkpoint_manifest_request"]


def test_complete_objective_and_eight_conditional_corrections_have_separate_records(
    prepared,
):
    draft, manifest = prepare_manifest(prepared)
    assert len(manifest["records"]) == 9
    assert [row["summary"][31:] for row in manifest["records"]] == [
        draft["objective"],
        *draft["owner_corrections"],
    ]
    assert all(len(row["summary"].encode()) <= 481 for row in manifest["records"])
    assert len({row["summary"][:31] for row in manifest["records"]}) == 9


@pytest.mark.parametrize(
    "change", ["missing", "reordered", "shortened", "extra", "oversize", "ambiguous"]
)
def test_manifest_rejects_incomplete_conditional_facts_and_unknown_schema(
    prepared, change
):
    draft = manifest_draft(prepared)
    rows = draft["checkpoint_manifest"]["records"]
    if change == "missing":
        rows.pop()
    elif change == "reordered":
        rows[1], rows[2] = rows[2], rows[1]
    elif change == "shortened":
        rows[-1]["summary"] = "Correction 8: preserve facts"
    elif change == "extra":
        draft["checkpoint_manifest"]["unreviewed"] = True
    elif change == "oversize":
        draft["objective"] = rows[0]["summary"] = "x" * 451
    else:
        draft["checkpoint"] = prepared[2]["checkpoint"]
    owner_path = observe(prepared)
    with pytest.raises(guard.GuardError):
        guard.prepare_handoff(
            prepared[0],
            owner_path,
            ".agents/working/current.json",
            ".agents/working/handoff.json",
            draft,
        )
    assert not (prepared[0] / ".agents/working/current.json").exists()


def test_native_full_manifest_roundtrip_rotation_duplicate_and_restart(prepared):
    import importlib.util

    pipeline_spec = importlib.util.spec_from_file_location(
        "candidate_pipeline", ROOT / "anisguard" / "core" / "compaction_pipeline.py"
    )
    pipeline = importlib.util.module_from_spec(pipeline_spec)
    pipeline_spec.loader.exec_module(pipeline)
    binary = NATIVE_FIXTURE_BINARY
    if not binary.is_file() or not os.access(binary, os.X_OK):
        pytest.skip("local native executable unavailable")
    repo = prepared[0]
    native = repo / "gem-core"
    native.write_bytes(binary.read_bytes())
    native.chmod(0o700)
    draft = manifest_draft(prepared)
    owner = {
        **prepared[1],
        "hook_event_name": "UserPromptSubmit",
        "prompt": "retain all owner facts",
    }
    calls = []
    with guard.NativeMCP(repo, native) as connection:

        def call(tool, arguments):
            calls.append(tool)
            response = connection.call(tool, arguments)
            if tool == "record_memory_checkpoint" and calls.count(tool) == 9:
                episodic = repo / ".agents/memory/episodic_memory.md"
                archival = repo / ".agents/memory/archival_memory.md"
                existing = (
                    archival.read_text() if archival.exists() else "# Archival Memory\n"
                )
                archival.write_text(
                    existing
                    + episodic.read_text()
                    .replace("### Episode ", "### Archived episode ")
                    .replace("Temporal-status: active", "Temporal-status: archived")
                )
                episodic.write_text("# Episodic Memory\n")
            return response

        result = pipeline.run_save_first(repo, owner, draft, call)
    assert result["status"] == "checkpoint_verified", result
    assert result["memory_verified"] is True
    assert result["compaction_requested"] is False
    assert len(result["checkpoint_records"]) == 9
    assert all(
        "archival_memory.md" in row["locator"] for row in result["checkpoint_records"]
    )
    journal_raw = (repo / pipeline.JOURNAL_PATH).read_bytes()
    # Replace transient preparation with a different valid later handoff. Recovery
    # must use the durable per-request journal rather than this latest pointer.
    later = {**owner, "turn_id": "later-turn", "prompt": "later independent request"}
    pipeline.guard.observe_owner(repo, later, pipeline.OWNER_PATH)
    later_draft = draft_for(prepared)
    pipeline.guard.prepare_handoff(
        repo,
        pipeline.OWNER_PATH,
        pipeline.STATE_PATH,
        pipeline.HANDOFF_PATH,
        later_draft,
    )
    with guard.NativeMCP(repo, native) as restarted:
        recovered = pipeline.recover_verified_handoff(
            repo, result["request_id"], restarted.call
        )
    assert recovered["status"] == "handoff_recovered", recovered
    assert recovered["objective"] == draft["objective"]
    assert recovered["owner_corrections"] == draft["owner_corrections"]
    assert (
        recovered["next_step"]
        == draft["checkpoint_manifest"]["records"][0]["next_step"]
    )
    assert recovered["current_owner_state_verified"] is False
    assert (repo / pipeline.JOURNAL_PATH).read_bytes() == journal_raw
    # Duplicates recover the exact saved records; they do not create another nine.
    before = (repo / ".agents/memory/archival_memory.md").read_bytes()
    with guard.NativeMCP(repo, native) as restarted:
        duplicate = pipeline.run_save_first(repo, owner, draft, restarted.call)
    assert duplicate["status"] == "checkpoint_verified", duplicate
    assert (repo / ".agents/memory/archival_memory.md").read_bytes() == before
    assert (
        repo / ".agents/memory/episodic_memory.md"
    ).read_text() == "# Episodic Memory\n"


class AppendingMemoryFixture(MemoryFixture):
    """Exercise real record discovery/readback while isolating native writes."""

    def __call__(self, tool, arguments):
        if tool != "record_memory_checkpoint":
            return super().__call__(tool, arguments)
        self.calls.append((tool, arguments))
        assert arguments["repo_scope"] == str(self.repo)
        path = self.repo / ".agents/memory/episodic_memory.md"
        path.write_text(path.read_text() + record(arguments))
        return text_result(self.ack)


def candidate_pipeline():
    spec = importlib.util.spec_from_file_location(
        "candidate_pipeline_failure",
        ROOT / "anisguard" / "core" / "compaction_pipeline.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("failure", ["save", "readback", "source", "policy", "owner"])
def test_full_manifest_partial_save_failed_readback_and_drift_never_dispatch(
    prepared, failure
):
    pipeline = candidate_pipeline()
    repo = prepared[0]
    draft = manifest_draft(prepared)
    owner = {
        **prepared[1],
        "hook_event_name": "UserPromptSubmit",
        "prompt": "retain all owner facts",
    }
    memory = AppendingMemoryFixture(repo, {})
    dispatched = []

    def call(tool, arguments):
        if (
            failure == "save"
            and tool == "record_memory_checkpoint"
            and sum(t == tool for t, _ in memory.calls) == 3
        ):
            return text_result("Error: inert save failure")
        result = memory(tool, arguments)
        if tool == "read_file_chunk" and sum(t == tool for t, _ in memory.calls) == 18:
            if failure == "readback":
                return text_result("echoed query without saved record")
            if failure == "source":
                (repo / guard.FRONTIER_PATH).write_text('{"changed":true}')
            elif failure == "policy":
                config = repo / guard.PROJECT_CONFIG
                config.write_text(config.read_text() + "enabled = false\n")
            elif failure == "owner":
                pipeline.guard.observe_owner(
                    repo, {**owner, "prompt": "latest correction"}, pipeline.OWNER_PATH
                )
        return result

    result = pipeline.run_save_first(
        repo, owner, draft, call, lambda request: dispatched.append(request)
    )
    assert result["status"] == "blocked", result
    assert result["memory_verified"] is False
    assert result["compaction_requested"] is False
    assert dispatched == []
    journal = pipeline._journal(repo)
    assert len(journal["requests"]) == 1
    entry = next(iter(journal["requests"].values()))
    assert entry["status"] == "pending"
    assert len(entry["checkpoint_manifest"]["records"]) == 9
    assert not entry.get("checkpoint_records")
    if failure == "save":
        assert (repo / ".agents/memory/episodic_memory.md").read_text().count(
            "### Episode "
        ) == 3


def test_manifest_source_hash_changes_bind_distinct_native_fact_markers(prepared):
    _, first = prepare_manifest(prepared)
    repo = prepared[0]
    (repo / guard.FRONTIER_PATH).write_text('{"next_action":"changed frontier"}\n')
    _, second = prepare_manifest(prepared)
    assert [r["summary"][31:] for r in first["records"]] == [
        r["summary"][31:] for r in second["records"]
    ]
    assert all(
        a["summary"] != b["summary"]
        for a, b in zip(first["records"], second["records"])
    )


def test_partial_manifest_retry_reuses_saved_records_without_dropping_facts(prepared):
    pipeline = candidate_pipeline()
    repo = prepared[0]
    draft = manifest_draft(prepared)
    owner = {
        **prepared[1],
        "hook_event_name": "UserPromptSubmit",
        "prompt": "retain all owner facts",
    }
    memory = AppendingMemoryFixture(repo, {})

    def fail_fourth(tool, arguments):
        if (
            tool == "record_memory_checkpoint"
            and sum(t == tool for t, _ in memory.calls) == 3
        ):
            return text_result("Error: inert save failure")
        return memory(tool, arguments)

    assert (
        pipeline.run_save_first(repo, owner, draft, fail_fourth)["status"] == "blocked"
    )
    resumed = pipeline.run_save_first(repo, owner, draft, memory)
    assert resumed["status"] == "checkpoint_verified", resumed
    assert len(resumed["checkpoint_records"]) == 9
    assert (repo / ".agents/memory/episodic_memory.md").read_text().count(
        "### Episode "
    ) == 9
    assert sum(t == "record_memory_checkpoint" for t, _ in memory.calls) == 9


def test_manifest_dispatch_binds_every_record_and_never_replays_uncertain_request(
    prepared,
):
    pipeline = candidate_pipeline()
    repo = prepared[0]
    draft = manifest_draft(prepared)
    owner = {
        **prepared[1],
        "hook_event_name": "UserPromptSubmit",
        "prompt": "retain all owner facts",
    }
    memory = AppendingMemoryFixture(repo, {})
    calls = []

    def mutate(request):
        calls.append(request)
        request["checkpoint_records"][0]["locator"] = (
            ".agents/memory/archival_memory.md:9999"
        )
        return {**request, "accepted": True}

    result = pipeline.run_save_first(repo, owner, draft, memory, mutate)
    assert result["status"] == "dispatch_uncertain", result
    assert (
        result["checkpoint_records"][0]["locator"]
        != calls[0]["checkpoint_records"][0]["locator"]
    )
    replay = pipeline.run_save_first(repo, owner, draft, memory, mutate)
    assert replay["status"] == "replay_refused"
    assert len(calls) == 1


def test_durable_manifest_missing_fact_refuses_restart_recovery(prepared):
    pipeline = candidate_pipeline()
    repo = prepared[0]
    draft = manifest_draft(prepared)
    owner = {
        **prepared[1],
        "hook_event_name": "UserPromptSubmit",
        "prompt": "retain all owner facts",
    }
    memory = AppendingMemoryFixture(repo, {})
    saved = pipeline.run_save_first(repo, owner, draft, memory)
    assert saved["status"] == "checkpoint_verified", saved
    episodic = repo / ".agents/memory/episodic_memory.md"
    text = episodic.read_text()
    last = text.rfind("### Episode ")
    episodic.write_text(text[:last])
    before = sum(t == "record_memory_checkpoint" for t, _ in memory.calls)
    recovered = pipeline.recover_verified_handoff(repo, saved["request_id"], memory)
    assert recovered["status"] == "blocked", recovered
    assert recovered["memory_verified"] is False
    assert sum(t == "record_memory_checkpoint" for t, _ in memory.calls) == before


def test_manifest_absolute_local_source_path_is_canonical_and_recoverable(prepared):
    pipeline = candidate_pipeline()
    repo = prepared[0]
    source = repo / "source.py"
    source.write_text("SOURCE = 'fixture source only'\n")
    draft = manifest_draft(prepared)
    draft["source_paths"] = [str(source)]
    owner = {
        **prepared[1],
        "hook_event_name": "UserPromptSubmit",
        "prompt": "retain all owner facts",
    }
    memory = AppendingMemoryFixture(repo, {})
    result = pipeline.run_save_first(repo, owner, draft, memory)
    assert result["status"] == "checkpoint_verified", result
    recovered = pipeline.recover_verified_handoff(repo, result["request_id"], memory)
    assert recovered["status"] == "handoff_recovered", recovered
    assert recovered["source_hashes"]["source.py"] == guard._sha(source.read_bytes())
    assert str(source) not in recovered["source_hashes"]


def test_multiple_maximum_size_manifest_sets_survive_journal_reload(prepared):
    pipeline = candidate_pipeline()
    repo = prepared[0]
    draft = manifest_draft(prepared)
    facts = [draft["objective"], *draft["owner_corrections"]]
    facts = [fact + " " + "x" * (299 - len(fact)) for fact in facts]
    draft["objective"], draft["owner_corrections"] = facts[0], facts[1:]
    for row, fact in zip(draft["checkpoint_manifest"]["records"], facts):
        row.update(
            summary=fact, evidence="source:" + "e" * 293, next_step="next:" + "n" * 195
        )
    memory = AppendingMemoryFixture(repo, {})
    results = []
    for index in range(2):
        owner = {
            **prepared[1],
            "hook_event_name": "UserPromptSubmit",
            "turn_id": f"turn-large-{index}",
            "prompt": f"retain all owner facts {index}",
        }
        result = pipeline.run_save_first(repo, owner, draft, memory)
        assert result["status"] == "checkpoint_verified", result
        results.append(result)
    assert (repo / pipeline.JOURNAL_PATH).stat().st_size > guard.MAX_JSON_BYTES
    assert len(pipeline._journal(repo)["requests"]) == 2
    for result in results:
        recovered = pipeline.recover_verified_handoff(
            repo, result["request_id"], memory
        )
        assert recovered["status"] == "handoff_recovered", recovered
        assert [recovered["objective"], *recovered["owner_corrections"]] == facts


def test_recovery_refreshes_primary_locator_when_records_rotate_later(prepared):
    pipeline = candidate_pipeline()
    repo = prepared[0]
    draft = manifest_draft(prepared)
    owner = {
        **prepared[1],
        "hook_event_name": "UserPromptSubmit",
        "prompt": "retain all owner facts",
    }
    memory = AppendingMemoryFixture(repo, {})
    result = pipeline.run_save_first(repo, owner, draft, memory)
    assert result["status"] == "checkpoint_verified", result
    assert "episodic_memory.md" in result["checkpoint_locator"]
    episodic = repo / ".agents/memory/episodic_memory.md"
    archival = repo / ".agents/memory/archival_memory.md"
    archival.write_text(
        episodic.read_text()
        .replace("### Episode ", "### Archived episode ")
        .replace("Temporal-status: active", "Temporal-status: archived")
    )
    episodic.write_text("# Episodic Memory\n")
    recovered = pipeline.recover_verified_handoff(repo, result["request_id"], memory)
    assert recovered["status"] == "handoff_recovered", recovered
    assert (
        recovered["checkpoint_locator"] == recovered["checkpoint_records"][0]["locator"]
    )
    assert "archival_memory.md" in recovered["checkpoint_locator"]
