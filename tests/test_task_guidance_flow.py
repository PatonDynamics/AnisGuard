"""Actual native/host/capture proof of saved and same-conversation task choices."""

# Imported pytest fixtures are injected by name.
# ruff: noqa: F811
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from anisguard.controller.context_controller_engine import ControllerEngine
from anisguard.core import task_focus
from context_controller_contract import ControllerError
from context_controller_host import TOOLS, respond, run_current_turn
from tests.test_context_controller_engine import configurable_binary  # noqa: F401
from tests.test_t708_continuation_flow import _copy_canonical_task_sources


def call(engine, name, arguments):
    response = respond(
        engine,
        {
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert "error" not in response, response.get("error")
    return json.loads(response["result"]["content"][0]["text"])


def turn(
    engine,
    handle=None,
    *,
    override=None,
    text="ok lets continue",
    response_mode="compact",
):
    args = {
        "repo_scope": str(engine.repo),
        "response_mode": response_mode,
        "request": {
            "text": text,
            "project_purpose": (
                "User-controlled useful task context without forced workflow."
            ),
        },
    }
    if handle:
        args["context_handle"] = handle
    if override:
        args["turn_override"] = override
    return call(engine, "controller_run_turn", args)


def diagnostic_turn(engine, handle=None, **kwargs):
    """Request expanded assertions explicitly; ordinary helper calls stay compact."""
    return turn(engine, handle, response_mode="diagnostic", **kwargs)


def control(engine, handle, mode):
    return call(
        engine,
        "controller_task_guidance",
        {
            "repo_scope": str(engine.repo),
            "client_id": "codex:workspace-shield",
            "context_handle": handle,
            "mode": mode,
        },
    )


def capture_matches(repo, result):
    stored = json.loads(
        (
            repo
            / ".agents/experimental-controller/learning/episodes"
            / (result["episode_id"] + ".json")
        ).read_text()
    )
    assert stored["prediction"]["packet"] == result["packet"]
    assert stored["reviewed"] is False


def test_first_ordinary_turn_binds_supplied_developer_profile(
    configurable_binary, tmp_path
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace-first-profiled-turn")
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        engine.dispatch(
            {
                "op": "developer_profile",
                "action": "create",
                "profile_id": "alice",
                "display_name": "Alice",
            }
        )
        tool = next(tool for tool in TOOLS if tool["name"] == "controller_run_turn")
        assert "developer_profile_id" in tool["inputSchema"]["properties"]
        result = run_current_turn(
            engine,
            {
                "repo_scope": str(repo),
                "developer_profile_id": "alice",
                "response_mode": "diagnostic",
                "request": {
                    "text": "Inspect the current task and preserve its behavior",
                    "project_purpose": "Keep the first ordinary request profile-scoped",
                },
            },
        )
        assert result["developer_profile_id"] == "alice"
        assert result["learning_capture"]["captured"] is True
        private = engine.learning_for("alice")
        assert private.episode(result["episode_id"])["developer_profile_id"] == "alice"
        assert list((engine.learning.store / "episodes").glob("*.json")) == []


@pytest.mark.parametrize("large_preimage", [False, True])
@pytest.mark.parametrize(
    ("fail_relative", "expected_state"),
    [
        (task_focus.STATE, "cancelled"),
        (".agents/working/receipts/receipt-task-focus-", "applied"),
    ],
)
def test_restart_focus_recovery_is_previewed_and_receipted_on_public_route(
    configurable_binary,
    tmp_path,
    monkeypatch,
    fail_relative,
    expected_state,
    large_preimage,
):
    repo = _copy_canonical_task_sources(
        tmp_path / f"workspace-focus-recovery-{expected_state}"
    )
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        engine.dispatch(
            {
                "op": "developer_profile",
                "action": "create",
                "profile_id": "alice",
                "display_name": "Alice",
            }
        )
    if large_preimage:
        ledger_path = repo / "capability_ledger.json"
        ledger = json.loads(ledger_path.read_text())
        next(task for task in ledger["tasks"] if task["id"] == "T716")["acceptance"] = (
            "Preserve this accepted condition. " * 420
        )
        ledger_path.write_text(json.dumps(ledger))
        for index in range(7):
            task_focus.request_interruption(
                repo,
                "T716",
                f"Nested accepted diversion {index}",
                conversation_id="old-ephemeral-handle",
                client_id="codex:workspace-shield",
                profile_id="alice",
            )
        assert (
            96 * 1024 < (repo / task_focus.STATE).stat().st_size < task_focus.MAX_BYTES
        )
    original_atomic = task_focus._atomic

    def interrupt_write(path, relative, content, **kwargs):
        if relative == fail_relative or (
            fail_relative.endswith("-") and relative.startswith(fail_relative)
        ):
            raise OSError("simulated process interruption")
        return original_atomic(path, relative, content, **kwargs)

    monkeypatch.setattr(task_focus, "_atomic", interrupt_write)
    with pytest.raises(OSError, match="simulated process interruption"):
        task_focus.request_interruption(
            repo,
            "T716",
            "Recover a committed or pending task change",
            conversation_id="old-ephemeral-handle",
            client_id="codex:workspace-shield",
            profile_id="alice",
        )
    monkeypatch.setattr(task_focus, "_atomic", original_atomic)
    pending_path = repo / task_focus.PENDING
    pending_before = pending_path.read_bytes()
    pending = json.loads(pending_before)
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        opened = call(
            engine,
            "controller_open",
            {
                "repo_scope": str(repo),
                "client_id": "codex:workspace-shield",
                "developer_profile_id": "alice",
            },
        )
        common = {
            "repo_scope": str(repo),
            "context_handle": opened["context_handle"],
            "action": "preview_recovery",
        }
        preview = call(engine, "controller_task_focus", common)
        assert preview["state"] == "previewed"
        assert "preimage_base64" not in preview
        assert "child_focus" not in preview
        ack = {
            **common,
            "action": "acknowledge_recovery",
            "preview_id": preview["preview_id"],
            "acknowledgement": preview["ack_sha256"],
            "receipt_id": preview["receipt_id"],
            "expected_revision": preview["expected_revision"],
        }
        result = call(engine, "controller_task_focus", ack)
        assert result["state"] == expected_state
        assert result["recovery_receipt_path"].endswith(f"{preview['preview_id']}.json")
        audit = json.loads((repo / result["recovery_receipt_path"]).read_text())
        assert audit["pending_sha256"] == hashlib.sha256(pending_before).hexdigest()
        assert audit["old_conversation_id"] == "old-ephemeral-handle"
        assert audit["new_conversation_id"] == opened["context_handle"]
        assert "preimage_base64" not in audit
        normal_receipt = (
            repo / ".agents/working/receipts" / f"{pending['receipt_id']}.json"
        )
        if large_preimage:
            assert normal_receipt.stat().st_size > task_focus.MAX_BYTES
        else:
            assert json.loads(normal_receipt.read_text())["preimage_base64"] is None
        duplicate = call(engine, "controller_task_focus", ack)
        assert duplicate["state"] == expected_state
        assert duplicate["recovery_receipt_path"] == result["recovery_receipt_path"]


def test_restart_focus_recovery_refuses_profile_mismatch_and_pending_drift(
    configurable_binary, tmp_path, monkeypatch
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace-focus-recovery-drift")
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        for profile_id in ("alice", "bob"):
            engine.dispatch(
                {
                    "op": "developer_profile",
                    "action": "create",
                    "profile_id": profile_id,
                    "display_name": profile_id.title(),
                }
            )
    original_atomic = task_focus._atomic

    def interrupt_state(path, relative, content, **kwargs):
        if relative == task_focus.STATE:
            raise OSError("simulated process interruption")
        return original_atomic(path, relative, content, **kwargs)

    monkeypatch.setattr(task_focus, "_atomic", interrupt_state)
    with pytest.raises(OSError):
        task_focus.request_interruption(
            repo,
            "T716",
            "Keep this pending focus scoped to Alice",
            conversation_id="old-handle",
            client_id="codex:workspace-shield",
            profile_id="alice",
        )
    monkeypatch.setattr(task_focus, "_atomic", original_atomic)
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        bob = call(
            engine,
            "controller_open",
            {
                "repo_scope": str(repo),
                "client_id": "codex:workspace-shield",
                "developer_profile_id": "bob",
            },
        )
        with pytest.raises(ControllerError, match="client/profile mismatch"):
            call(
                engine,
                "controller_task_focus",
                {
                    "repo_scope": str(repo),
                    "context_handle": bob["context_handle"],
                    "action": "preview_recovery",
                },
            )
        alice = call(
            engine,
            "controller_open",
            {
                "repo_scope": str(repo),
                "client_id": "codex:workspace-shield",
                "developer_profile_id": "alice",
            },
        )
        base = {
            "repo_scope": str(repo),
            "context_handle": alice["context_handle"],
        }
        preview = call(
            engine,
            "controller_task_focus",
            {**base, "action": "preview_recovery"},
        )
        pending_path = repo / task_focus.PENDING
        pending_path.write_bytes(pending_path.read_bytes() + b" ")
        with pytest.raises(ControllerError, match="changed after preview"):
            call(
                engine,
                "controller_task_focus",
                {
                    **base,
                    "action": "acknowledge_recovery",
                    "preview_id": preview["preview_id"],
                    "acknowledgement": preview["ack_sha256"],
                    "receipt_id": preview["receipt_id"],
                    "expected_revision": preview["expected_revision"],
                },
            )


def test_restart_focus_recovery_refuses_old_client_mismatch_and_expiry(
    configurable_binary, tmp_path, monkeypatch
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace-focus-recovery-client")
    original_atomic = task_focus._atomic

    def interrupt_state(path, relative, content, **kwargs):
        if relative == task_focus.STATE:
            raise OSError("simulated process interruption")
        return original_atomic(path, relative, content, **kwargs)

    monkeypatch.setattr(task_focus, "_atomic", interrupt_state)
    with pytest.raises(OSError):
        task_focus.request_interruption(
            repo,
            "T716",
            "Keep recovery bound to its original client",
            conversation_id="old-handle",
            client_id="different-client",
        )
    monkeypatch.setattr(task_focus, "_atomic", original_atomic)
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        opened = call(
            engine,
            "controller_open",
            {"repo_scope": str(repo), "client_id": "codex:workspace-shield"},
        )
        with pytest.raises(ControllerError, match="client/profile mismatch"):
            call(
                engine,
                "controller_task_focus",
                {
                    "repo_scope": str(repo),
                    "context_handle": opened["context_handle"],
                    "action": "preview_recovery",
                },
            )

    repo = _copy_canonical_task_sources(tmp_path / "workspace-focus-recovery-expiry")
    monkeypatch.setattr(task_focus, "_atomic", interrupt_state)
    with pytest.raises(OSError):
        task_focus.request_interruption(
            repo,
            "T716",
            "Expire a stale restart recovery preview",
            conversation_id="old-handle",
            client_id="codex:workspace-shield",
        )
    monkeypatch.setattr(task_focus, "_atomic", original_atomic)
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        opened = call(
            engine,
            "controller_open",
            {"repo_scope": str(repo), "client_id": "codex:workspace-shield"},
        )
        base = {
            "repo_scope": str(repo),
            "context_handle": opened["context_handle"],
        }
        preview = call(
            engine,
            "controller_task_focus",
            {**base, "action": "preview_recovery"},
        )
        monkeypatch.setattr(task_focus.time, "time", lambda: preview["expires_at"] + 1)
        with pytest.raises(ControllerError, match="preview has expired"):
            call(
                engine,
                "controller_task_focus",
                {
                    **base,
                    "action": "acknowledge_recovery",
                    "preview_id": preview["preview_id"],
                    "acknowledgement": preview["ack_sha256"],
                    "receipt_id": preview["receipt_id"],
                    "expected_revision": preview["expected_revision"],
                },
            )
        assert (repo / task_focus.PENDING).is_file()


@pytest.mark.parametrize("failure_stage", ["audit", "preview_completion"])
def test_restart_focus_recovery_retries_after_restart_and_continues_live_focus(
    configurable_binary, tmp_path, monkeypatch, failure_stage
):
    repo = _copy_canonical_task_sources(
        tmp_path / f"workspace-focus-recovery-retry-{failure_stage}"
    )
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        engine.dispatch(
            {
                "op": "developer_profile",
                "action": "create",
                "profile_id": "alice",
                "display_name": "Alice",
            }
        )
    original_atomic = task_focus._atomic

    def interrupt_commit(path, relative, content, **kwargs):
        if relative.startswith(".agents/working/receipts/receipt-task-focus-"):
            raise OSError("simulated postcommit interruption")
        return original_atomic(path, relative, content, **kwargs)

    monkeypatch.setattr(task_focus, "_atomic", interrupt_commit)
    with pytest.raises(OSError, match="postcommit interruption"):
        task_focus.request_interruption(
            repo,
            "T716",
            "Resume the canonical task after recovery",
            conversation_id="old-ephemeral-handle",
            client_id="codex:workspace-shield",
            profile_id="alice",
        )
    monkeypatch.setattr(task_focus, "_atomic", original_atomic)

    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        first = call(
            engine,
            "controller_open",
            {
                "repo_scope": str(repo),
                "client_id": "codex:workspace-shield",
                "developer_profile_id": "alice",
            },
        )
        first_preview = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "context_handle": first["context_handle"],
                "action": "preview_recovery",
            },
        )
        fail_path = (
            f".agents/working/receipts/{first_preview['preview_id']}.json"
            if failure_stage == "audit"
            else f"{task_focus.RECOVERY_PREVIEWS}/{first_preview['preview_id']}.json"
        )

        def interrupt_completion(path, relative, content, **kwargs):
            if relative == fail_path:
                raise OSError(f"simulated {failure_stage} publication failure")
            return original_atomic(path, relative, content, **kwargs)

        monkeypatch.setattr(task_focus, "_atomic", interrupt_completion)
        first_ack = {
            "repo_scope": str(repo),
            "context_handle": first["context_handle"],
            "action": "acknowledge_recovery",
            "preview_id": first_preview["preview_id"],
            "acknowledgement": first_preview["ack_sha256"],
            "receipt_id": first_preview["receipt_id"],
            "expected_revision": first_preview["expected_revision"],
        }
        with pytest.raises(OSError, match="publication failure"):
            call(engine, "controller_task_focus", first_ack)
        monkeypatch.setattr(task_focus, "_atomic", original_atomic)
        assert (repo / task_focus.PENDING).is_file()
        assert (
            hashlib.sha256((repo / task_focus.STATE).read_bytes()).hexdigest()
            == (first_preview["target_state_sha256"])
        )

    # A process restart discards the old handle. The still-pending journal
    # permits a new preview for an exact same-client/profile handle.
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        second = call(
            engine,
            "controller_open",
            {
                "repo_scope": str(repo),
                "client_id": "codex:workspace-shield",
                "developer_profile_id": "alice",
            },
        )
        preview = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "context_handle": second["context_handle"],
                "action": "preview_recovery",
            },
        )
        assert preview["old_conversation_id"] == first["context_handle"]
        result = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "context_handle": second["context_handle"],
                "action": "acknowledge_recovery",
                "preview_id": preview["preview_id"],
                "acknowledgement": preview["ack_sha256"],
                "receipt_id": preview["receipt_id"],
                "expected_revision": preview["expected_revision"],
            },
        )
        assert result["state"] == "applied"
        assert not (repo / task_focus.PENDING).exists()
        focus = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "context_handle": second["context_handle"],
                "action": "inspect",
            },
        )["state"]
        active = focus["active_focus"]
        assert active["parent_task_id"] == "T716"
        assert active["lifecycle_state"] == "stop_requested"
        current_revision = focus["revision"]
        common = {
            "repo_scope": str(repo),
            "context_handle": second["context_handle"],
            "interruption_id": active["interruption_id"],
        }
        boundary = call(
            engine,
            "controller_task_focus",
            {
                **common,
                "action": "reach_safe_boundary",
                "expected_revision": current_revision,
            },
        )
        reconciled = call(
            engine,
            "controller_task_focus",
            {
                **common,
                "action": "reconcile_operations",
                "expected_revision": boundary["state"]["revision"],
                "in_flight_receipts": [],
            },
        )
        resumed = call(
            engine,
            "controller_task_focus",
            {
                **common,
                "action": "resume_parent",
                "owner_instruction": "resume T716",
                "expected_revision": reconciled["state"]["revision"],
            },
        )
        assert resumed["state"]["active_focus"] is None


def test_focus_recovery_rebind_receipt_can_reverse_under_exact_hash(
    configurable_binary, tmp_path, monkeypatch
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace-focus-rebind-reverse")
    original_atomic = task_focus._atomic

    def interrupt_receipt(path, relative, content, **kwargs):
        if relative.startswith(".agents/working/receipts/receipt-task-focus-"):
            raise OSError("simulated postcommit interruption")
        return original_atomic(path, relative, content, **kwargs)

    monkeypatch.setattr(task_focus, "_atomic", interrupt_receipt)
    with pytest.raises(OSError):
        task_focus.request_interruption(
            repo,
            "T716",
            "Reverse only the exact recovery rebind",
            conversation_id="old-handle",
            client_id="codex:workspace-shield",
        )
    monkeypatch.setattr(task_focus, "_atomic", original_atomic)
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        opened = call(
            engine,
            "controller_open",
            {"repo_scope": str(repo), "client_id": "codex:workspace-shield"},
        )
        preview = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "context_handle": opened["context_handle"],
                "action": "preview_recovery",
            },
        )
        applied = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "context_handle": opened["context_handle"],
                "action": "acknowledge_recovery",
                "preview_id": preview["preview_id"],
                "acknowledgement": preview["ack_sha256"],
                "receipt_id": preview["receipt_id"],
                "expected_revision": preview["expected_revision"],
            },
        )
        reversed_result = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "context_handle": opened["context_handle"],
                "action": "reverse_focus",
                "receipt_id": preview["preview_id"],
                "expected_revision": applied["state_revision"],
            },
        )
        assert "state" not in reversed_result
        assert "preimage_base64" not in json.dumps(reversed_result)
        reversed_state = task_focus.get_focus_state(repo)
        assert reversed_state["active_focus"]["conversation_id"] == "old-handle"


def test_live_mode_changes_keep_the_same_conversation_and_preserve_source_work(
    configurable_binary, tmp_path, monkeypatch
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace")
    protected = {
        p: (repo / p).read_bytes()
        for p in ("capability_ledger.json", ".agents/working/working-set-v1.json")
    }
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        initial = diagnostic_turn(engine)
        handle = initial["context_handle"]
        assert initial["task_guidance"]["mode"] == "linear"
        assert "Suggested return point" in initial["packet"]
        capture_matches(repo, initial)
        control(engine, handle, "off")
        # Off must skip the actual canonical reader, not just hide its output.
        import working_set

        original = working_set.inspect_controller_task_context

        def no_lookup(*_args, **_kwargs):
            raise AssertionError("Off performed an automatic task lookup")

        monkeypatch.setattr(working_set, "inspect_controller_task_context", no_lookup)
        off = diagnostic_turn(engine, handle)
        assert off["context_handle"] == handle
        assert off["task_guidance"]["mode"] == "off"
        assert off["task_guidance"]["source"] == "conversation_override"
        assert off["task_guidance"]["automatic_task_lookup"] is False
        assert "repository_task_context" not in off
        assert "task_state" not in off["assessment"]["requirements"]
        assert "Task guidance is off" in off["packet"]
        assert not any(
            t.get("requirement") == "task_state" for t in off.get("trace", [])
        )
        capture_matches(repo, off)
        source = diagnostic_turn(
            engine,
            handle,
            text=(
                "Open context_controller_host.py and explain "
                "its current implementation."
            ),
        )
        assert source["task_guidance"]["mode"] == "off"
        assert (
            source["assessment"]["requirements"]["current_source"]["status"]
            == "excerpt"
        )
        assert "context_controller_host.py" in source["packet"]
        capture_matches(repo, source)
        monkeypatch.setattr(working_set, "inspect_controller_task_context", original)
        control(engine, handle, "context")
        reference = diagnostic_turn(engine, handle)
        assert reference["context_handle"] == handle
        assert reference["repository_task_context"]["status"] == "available"
        assert "reference only" in reference["packet"]
        assert "Suggested return point" not in reference["packet"]
        capture_matches(repo, reference)
        once = diagnostic_turn(engine, handle, override={"task_guidance": "linear"})
        assert once["task_guidance"]["mode"] == "linear"
        assert once["task_guidance"]["source"] == "turn_override"
        assert "Suggested return point" in once["packet"]
        assert (
            engine.scopes.freeze(handle, "codex:workspace-shield")[
                "effective_configuration"
            ]["task_guidance"]
            == "context"
        )
        control(engine, handle, "inherit")
        restored = diagnostic_turn(engine, handle)
        assert restored["task_guidance"]["mode"] == "linear"
        assert restored["task_guidance"]["source"] == "repository_default"
        assert all((repo / p).read_bytes() == data for p, data in protected.items())


def test_saved_default_is_seen_by_open_handles_unless_they_have_an_override(
    configurable_binary, tmp_path
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace")
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        first = diagnostic_turn(engine)
        second = diagnostic_turn(engine)
        control(engine, first["context_handle"], "context")
        # A different settings client writes the same guarded store.
        from anisguard.controller.context_controller_config import ConfigurationScopes

        writer = ConfigurationScopes(repo)
        preview = writer.preview_repository({"task_guidance": "off"})
        writer.apply_repository(preview, preview["preview_id"])
        inherited = diagnostic_turn(engine, second["context_handle"])
        overridden = diagnostic_turn(engine, first["context_handle"])
        assert inherited["task_guidance"]["mode"] == "off"
        assert overridden["task_guidance"]["mode"] == "context"
        capture_matches(repo, inherited)
        control(engine, first["context_handle"], "inherit")
        assert (
            diagnostic_turn(engine, first["context_handle"])["task_guidance"]["mode"]
            == "off"
        )


@pytest.mark.parametrize("mode", ["context", "linear"])
@pytest.mark.parametrize(
    "text",
    [
        "What is the current task and why was the code changed?",
        "What is the current task and how does context_controller_host.py work?",
    ],
)
def test_mixed_task_and_code_question_keeps_both_evidence_needs(
    configurable_binary, tmp_path, mode, text
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace")
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        ack = engine.scopes.open("codex:workspace-shield")
        handle = ack["context_handle"]
        engine.scopes.configure(
            handle, "codex:workspace-shield", {"task_guidance": mode}
        )
        result = diagnostic_turn(engine, handle, text=text)
        assert result["repository_task_context"]["status"] == "available"
        assert (
            result["assessment"]["requirements"]["task_state"]["status"]
            == "repository_view"
        )
        assert "current_source" in result["assessment"]["requirements"]
        status = result["assessment"]["requirements"]["current_source"]["status"]
        if ".py" in text:
            assert status == "excerpt"
        else:
            # The copied corpus has no change-rationale evidence. Retain the
            # explicit gap rather than answering the code question from a plan.
            assert status == "unavailable"
            assert any(
                g["requirement"] == "current_source"
                for g in result["assessment"]["gaps"]
            )
        capture_matches(repo, result)


def test_focus_delivery_is_scoped_bounded_and_refuses_unsafe_state(
    configurable_binary, tmp_path, monkeypatch
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace-focus")
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        initial = diagnostic_turn(engine)
        handle = initial["context_handle"]
        client_id = "codex:workspace-shield"
        from anisguard.core import task_focus

        child_label = "é" * 60 + ('"\\' * 20)
        task_focus.request_interruption(
            repo,
            "T716",
            child_label,
            conversation_id=handle,
            client_id=client_id,
        )
        control(engine, handle, "context")
        reference = diagnostic_turn(engine, handle)
        assert reference["assessment"]["focus_status"] == "active"
        assert "reference only" in reference["packet"]
        assert "Suggested return point" not in reference["packet"]
        footer_start = "\n<untrusted_delivery_status>\n"
        footer_end = "\n</untrusted_delivery_status>\n"
        _, marker, tail = reference["packet"].rpartition(footer_start)
        body, closing, _ = tail.partition(footer_end)
        assert marker == footer_start and closing == footer_end
        focus_footer = f"{marker}{body}{closing}"
        assert len(focus_footer.encode("utf-8")) <= 1024
        focus_status = json.loads(focus_footer.strip().splitlines()[1])
        assert focus_status["interruption"]["child_focus_truncated"] is True
        assert child_label not in reference["packet"]
        capture_matches(repo, reference)

        control(engine, handle, "linear")
        linear = diagnostic_turn(engine, handle)
        assert '"lifecycle_state":"stop_requested"' in linear["packet"]
        linear_budget = linear["effective_configuration_ack"][
            "effective_configuration"
        ]["max_bytes"]
        assert linear["packet_sections"][0]["name"] == "evidence"
        assert linear["packet_sections"][0]["utf8_bytes"] <= linear_budget
        minimum = diagnostic_turn(engine, handle, override={"max_bytes": 2048})
        assert minimum["packet_sections"][0]["name"] == "evidence"
        assert minimum["packet_sections"][0]["utf8_bytes"] <= 2048
        assert '"lifecycle_state":"stop_requested"' in minimum["packet"]
        capture_matches(repo, minimum)

        control(engine, handle, "off")
        monkeypatch.setattr(
            task_focus,
            "inspect_focus",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AssertionError("Off read task focus")
            ),
        )
        off = diagnostic_turn(engine, handle)
        assert off["task_guidance"]["mode"] == "off"
        assert child_label not in off["packet"]
        capture_matches(repo, off)
        monkeypatch.undo()

        # A valid repository-global record bound to another conversation is
        # deliberately invisible to this acknowledged conversation. Clear the
        # current diversion through its bound identity before seeding the other.
        active = task_focus.inspect_focus(
            repo, conversation_id=handle, client_id=client_id
        )["active_focus"]
        identity = {"conversation_id": handle, "client_id": client_id}
        task_focus.reach_safe_boundary(repo, active["interruption_id"], **identity)
        task_focus.reconcile_operations(repo, active["interruption_id"], **identity)
        task_focus.cancel_focus(
            repo,
            active["interruption_id"],
            conversation_id=handle,
            client_id=client_id,
        )
        task_focus.request_interruption(
            repo,
            "T716",
            "foreign diversion",
            conversation_id="another-conversation",
            client_id="codex:another-client",
        )
        control(engine, handle, "linear")
        mismatch = diagnostic_turn(engine, handle)
        assert mismatch["assessment"]["focus_status"] == (
            "focus_identity_unavailable_or_different"
        )
        assert mismatch["assessment"]["focus_unavailable"] is True
        assert any(
            gap["requirement"] == "focus_unavailable"
            for gap in mismatch["assessment"]["gaps"]
        )
        assert "foreign diversion" not in mismatch["packet"]

        foreign = task_focus.inspect_focus(
            repo,
            conversation_id="another-conversation",
            client_id="codex:another-client",
        )["active_focus"]
        foreign_identity = {
            "conversation_id": "another-conversation",
            "client_id": "codex:another-client",
        }
        task_focus.reach_safe_boundary(
            repo, foreign["interruption_id"], **foreign_identity
        )
        task_focus.reconcile_operations(
            repo, foreign["interruption_id"], **foreign_identity
        )
        task_focus.cancel_focus(
            repo,
            foreign["interruption_id"],
            conversation_id="another-conversation",
            client_id="codex:another-client",
        )
        task_focus.request_interruption(
            repo,
            "T716",
            "profile-bound diversion",
            conversation_id=handle,
            client_id=client_id,
            profile_id="human-profile-fixture",
        )
        acknowledgement = engine.scopes.freeze(handle, client_id)
        assert "profile_id" not in acknowledgement
        assert acknowledgement["profile"] == "repository_default"
        assert (
            task_focus.inspect_focus(
                repo,
                conversation_id=handle,
                client_id=client_id,
                profile_id="human-profile-fixture",
            )["has_active_focus"]
            is True
        )
        profile_bound = diagnostic_turn(engine, handle)
        assert profile_bound["assessment"]["focus_unavailable"] is True
        assert "profile-bound diversion" not in profile_bound["packet"]
        assert "without an automatic parent return" in profile_bound["packet"]

        focus_file = repo / ".agents/working/task-focus-v1.json"
        focus_file.write_text("{invalid", encoding="utf-8")
        corrupt = diagnostic_turn(engine, handle)
        assert corrupt["assessment"]["focus_status"] == "unavailable"
        assert corrupt["assessment"]["focus_unavailable"] is True
        assert any(
            gap["requirement"] == "focus_unavailable"
            for gap in corrupt["assessment"]["gaps"]
        )
        assert "without an automatic parent return" in corrupt["packet"]
        capture_matches(repo, corrupt)


def test_mcp_task_focus_and_developer_profile_route_lifecycle(
    configurable_binary, tmp_path
):
    repo = _copy_canonical_task_sources(tmp_path / "workspace-mcp-routes")
    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        # 1. tools/list advertises both tools
        tools_response = respond(
            engine,
            {
                "id": 100,
                "method": "tools/list",
                "params": {},
            },
        )
        assert "tools" in tools_response["result"]
        tool_names = {t["name"] for t in tools_response["result"]["tools"]}
        assert "controller_task_focus" in tool_names
        assert "controller_developer_profile" in tool_names

        # 2. controller_developer_profile operations
        # List initial profiles (should bootstrap default profile)
        prof_list = call(
            engine,
            "controller_developer_profile",
            {
                "repo_scope": str(repo),
                "action": "list",
            },
        )
        assert prof_list["success"] is True
        assert len(prof_list["profiles"]) == 1
        assert prof_list["profiles"][0]["profile_id"] == "default"
        assert prof_list["active_profile"]["profile_id"] == "default"

        # Create new profile
        created = call(
            engine,
            "controller_developer_profile",
            {
                "repo_scope": str(repo),
                "action": "create",
                "profile_id": "alice",
                "display_name": "Alice Developer",
                "style_preferences": {"conciseness": "high", "explain_rationale": True},
            },
        )
        assert created["success"] is True
        assert created["profile"]["profile_id"] == "alice"

        # Get profile
        got = call(
            engine,
            "controller_developer_profile",
            {
                "repo_scope": str(repo),
                "action": "get",
                "profile_id": "alice",
            },
        )
        assert got["success"] is True
        assert got["profile"]["display_name"] == "Alice Developer"

        # Set active profile
        set_act = call(
            engine,
            "controller_developer_profile",
            {
                "repo_scope": str(repo),
                "action": "set_active",
                "profile_id": "alice",
            },
        )
        assert set_act["success"] is True
        assert set_act["active_profile_id"] == "alice"

        # Update profile
        updated = call(
            engine,
            "controller_developer_profile",
            {
                "repo_scope": str(repo),
                "action": "update",
                "profile_id": "alice",
                "style_preferences": {"conciseness": "ultra"},
            },
        )
        assert updated["success"] is True
        assert updated["profile"]["style_preferences"]["conciseness"] == "ultra"

        # 3. controller_task_focus operations via MCP
        client_id = "codex:workspace-shield"

        # Open real conversation handle bound to Alice
        opened = call(
            engine,
            "controller_open",
            {
                "repo_scope": str(repo),
                "client_id": client_id,
                "developer_profile_id": "alice",
            },
        )
        handle = opened["context_handle"]
        assert opened["developer_profile_id"] == "alice"

        # Refuse invented/unopened handle
        with pytest.raises(
            (ControllerError, AssertionError),
            match="Unknown or expired conversation handle",
        ):
            call(
                engine,
                "controller_task_focus",
                {
                    "repo_scope": str(repo),
                    "action": "inspect",
                    "context_handle": "conversation-invented-handle",
                    "client_id": client_id,
                    "developer_profile_id": "alice",
                },
            )

        # Refuse mismatched profile identity
        with pytest.raises(
            (ControllerError, AssertionError),
            match="Supplied developer_profile_id does not match",
        ):
            call(
                engine,
                "controller_task_focus",
                {
                    "repo_scope": str(repo),
                    "action": "inspect",
                    "context_handle": handle,
                    "client_id": client_id,
                    "developer_profile_id": "bob",
                },
            )

        # Interrupted-transaction recovery via MCP
        recovered = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "action": "recover",
                "context_handle": handle,
                "client_id": client_id,
                "developer_profile_id": "alice",
            },
        )
        assert recovered["success"] is True
        assert recovered["state"] == "not_required"
        with pytest.raises(ControllerError, match="live handle"):
            call(
                engine,
                "controller_task_focus",
                {"repo_scope": str(repo), "action": "recover"},
            )

        # Inspect initial focus state
        initial_focus = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "action": "inspect",
                "context_handle": handle,
                "client_id": client_id,
                "developer_profile_id": "alice",
            },
        )
        assert initial_focus["success"] is True
        assert initial_focus["state"]["has_active_focus"] is False

        # Request interruption via MCP
        interrupt = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "action": "request_interruption",
                "context_handle": handle,
                "client_id": client_id,
                "developer_profile_id": "alice",
                "parent_task_id": "T716",
                "child_focus": "Fix urgent security hotfix",
            },
        )
        assert interrupt["success"] is True
        interruption_id = interrupt["state"]["active_focus"]["interruption_id"]
        assert interrupt["state"]["active_focus"]["lifecycle_state"] == "stop_requested"
        assert interrupt["state"]["active_focus"]["profile_id"] == "alice"

        # Exercise ordinary turn after focus creation: verifies focus delivery
        turn_after_focus = turn(
            engine,
            handle,
            override={"developer_profile_id": "alice"},
            response_mode="diagnostic",
        )
        assert turn_after_focus["assessment"]["focus_status"] == "active"
        assert (
            turn_after_focus["assessment"]["active_interruption"]["child_focus"]
            == "Fix urgent security hotfix"
        )
        assert "Fix urgent security hotfix" in turn_after_focus["packet"]

        # Reach safe boundary via MCP
        safe = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "action": "reach_safe_boundary",
                "context_handle": handle,
                "client_id": client_id,
                "developer_profile_id": "alice",
                "interruption_id": interruption_id,
            },
        )
        assert safe["success"] is True
        assert (
            safe["state"]["active_focus"]["lifecycle_state"] == "safe_boundary_reached"
        )

        # Reconcile operations via MCP
        reconcile = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "action": "reconcile_operations",
                "context_handle": handle,
                "client_id": client_id,
                "developer_profile_id": "alice",
                "interruption_id": interruption_id,
                "in_flight_receipts": [{"receipt_id": "rec-1", "status": "reconciled"}],
            },
        )
        assert reconcile["success"] is True
        assert (
            reconcile["state"]["active_focus"]["lifecycle_state"]
            == "operation_reconciled"
        )

        # Evaluate return via MCP
        eval_ret = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "action": "evaluate_return",
                "context_handle": handle,
                "client_id": client_id,
                "developer_profile_id": "alice",
                "interruption_id": interruption_id,
                "owner_instruction": "please resume T716",
            },
        )
        assert eval_ret["eligible"] is True
        assert eval_ret["parent_task_id"] == "T716"

        # Resume parent via MCP
        resumed = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "action": "resume_parent",
                "context_handle": handle,
                "client_id": client_id,
                "developer_profile_id": "alice",
                "interruption_id": interruption_id,
                "owner_instruction": "please resume T716",
            },
        )
        assert resumed["success"] is True
        assert resumed["state"]["active_focus"] is None

        # Bound reversal via MCP with derived identities
        receipt_path = resumed["receipt_path"]
        receipt_filename = Path(receipt_path).name.removesuffix(".json")
        reversed_res = call(
            engine,
            "controller_task_focus",
            {
                "repo_scope": str(repo),
                "action": "reverse_focus",
                "context_handle": handle,
                "client_id": client_id,
                "developer_profile_id": "alice",
                "receipt_id": receipt_filename,
            },
        )
        assert reversed_res["success"] is True


def test_handle_identity_enforcement_and_unprofiled_protection(
    configurable_binary, tmp_path
):
    from anisguard.core import developer_profile

    repo = _copy_canonical_task_sources(tmp_path / "workspace-identity-tests")
    developer_profile.create_profile(repo, "alice", "Alice", role="developer")
    developer_profile.create_profile(repo, "bob", "Bob", role="developer")

    with ControllerEngine(repo, configurable_binary, enable_learning=True) as engine:
        client_id = "codex:workspace-shield"

        # 1. Open handle bound to Alice
        opened_alice = call(
            engine,
            "controller_open",
            {
                "repo_scope": str(repo),
                "client_id": client_id,
                "developer_profile_id": "alice",
            },
        )
        handle_alice = opened_alice["context_handle"]

        # Attempt to run turn supplying Bob's profile ID on Alice's handle (rejected)
        with pytest.raises(
            ControllerError, match="Mismatched developer profile identity"
        ):
            turn(
                engine,
                handle_alice,
                override={"developer_profile_id": "bob"},
            )

        # Dispatch focus action supplying Bob's ID on Alice's handle (rejected)
        with pytest.raises(
            ControllerError, match="does not match active handle acknowledgement"
        ):
            call(
                engine,
                "controller_task_focus",
                {
                    "repo_scope": str(repo),
                    "action": "inspect",
                    "context_handle": handle_alice,
                    "client_id": client_id,
                    "developer_profile_id": "bob",
                },
            )

        # 2. Open unprofiled handle
        opened_unprof = call(
            engine,
            "controller_open",
            {
                "repo_scope": str(repo),
                "client_id": client_id,
            },
        )
        handle_unprof = opened_unprof["context_handle"]

        # Run turn supplying Alice's profile ID on unprofiled handle (rejected)
        with pytest.raises(
            ControllerError, match="not permitted on an unprofiled handle"
        ):
            turn(
                engine,
                handle_unprof,
                override={"developer_profile_id": "alice"},
            )

        # Dispatch focus action supplying Alice's ID on unprofiled handle (rejected)
        with pytest.raises(
            ControllerError, match="not permitted on an unprofiled handle"
        ):
            call(
                engine,
                "controller_task_focus",
                {
                    "repo_scope": str(repo),
                    "action": "inspect",
                    "context_handle": handle_unprof,
                    "client_id": client_id,
                    "developer_profile_id": "alice",
                },
            )
