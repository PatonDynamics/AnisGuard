import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_manager():
    """Load the repository module after adding the source root."""
    sys.path.insert(0, str(ROOT))
    from anisguard.platform import antigravity_hooks

    return antigravity_hooks


manager = _load_manager()

SPEC = importlib.util.spec_from_file_location(
    "antigravity_hook_guard", ROOT / "scripts" / "antigravity_hook_guard.py"
)
guard = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(guard)

WORKFLOW_SPEC = importlib.util.spec_from_file_location(
    "antigravity_workflow_guard_v2",
    ROOT / "scripts" / "antigravity_workflow_guard_v2.py",
)
workflow_guard = importlib.util.module_from_spec(WORKFLOW_SPEC)
assert WORKFLOW_SPEC.loader is not None
WORKFLOW_SPEC.loader.exec_module(workflow_guard)


def _runtime(tmp_path: Path) -> Path:
    scripts = tmp_path / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "antigravity_hook_guard.py").write_text("# handler\n", encoding="utf-8")
    (scripts / "antigravity_hook_guard.ps1").write_text("# handler\n", encoding="utf-8")
    (scripts / "antigravity_workflow_guard_v2.py").write_text(
        "# workflow handler v2\n", encoding="utf-8"
    )
    (scripts / "antigravity_workflow_guard_v2.ps1").write_text(
        "# workflow handler v2\n", encoding="utf-8"
    )
    return tmp_path


def _pre(name: str, args: dict) -> dict:
    return {"toolCall": {"name": name, "args": args}}


def test_guard_allows_reads_forces_review_and_denies_foreign_writes(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert guard.pre_tool_use(
        _pre("view_file", {"AbsolutePath": str(repo / "a")}), str(repo)
    ) == {"decision": "allow"}
    assert (
        guard.pre_tool_use(
            _pre("write_to_file", {"TargetFile": str(repo / "a")}), str(repo)
        )["decision"]
        == "force_ask"
    )
    assert (
        guard.pre_tool_use(
            _pre("write_to_file", {"TargetFile": str(tmp_path / "outside")}), str(repo)
        )["decision"]
        == "deny"
    )
    assert (
        guard.pre_tool_use(
            _pre("run_command", {"CommandLine": "npm test", "Cwd": str(repo)}),
            str(repo),
        )["decision"]
        == "force_ask"
    )
    assert (
        guard.pre_tool_use(
            _pre("run_command", {"CommandLine": "rm -rf /", "Cwd": str(repo)}),
            str(repo),
        )["decision"]
        == "deny"
    )


def test_guard_loop_cap_is_explicit_and_zero_indexed():
    assert guard.post_invocation({"invocationNum": 10}, 12) == {}
    assert (
        guard.post_invocation({"invocationNum": 11}, 12)["terminationBehavior"]
        == "terminate"
    )
    assert guard.post_invocation({"invocationNum": 999}, 0) == {}


def test_v2_workflow_checkpoint_is_periodic_ephemeral_and_nonterminating(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert workflow_guard.pre_tool_use(
        _pre("write_to_file", {"TargetFile": str(repo / "a")}), str(repo)
    ) == guard.pre_tool_use(
        _pre("write_to_file", {"TargetFile": str(repo / "a")}), str(repo)
    )
    assert workflow_guard.post_invocation({"invocationNum": 10}, 12) == {}
    checkpoint = workflow_guard.post_invocation({"invocationNum": 11}, 12)
    assert "terminationBehavior" not in checkpoint
    assert checkpoint["injectSteps"][0]["ephemeralMessage"].startswith(
        "AnisGuard workflow checkpoint:"
    )
    assert workflow_guard.post_invocation({"invocationNum": 23}, 12) == checkpoint
    assert workflow_guard.post_invocation({"invocationNum": 999}, 0) == {}


def test_preview_apply_and_reverse_preserve_existing_hooks(tmp_path):
    repo = tmp_path / "repo"
    target = repo / ".agents" / "hooks.json"
    target.parent.mkdir(parents=True)
    original = b'{"user-linter":{"enabled":true}}\n'
    target.write_bytes(original)
    receipts = tmp_path / "receipts"
    runtime = _runtime(tmp_path / "runtime")

    plan = manager.preview(repo, runtime, receipts, loop_cap=12)
    assert plan["available"] is True
    assert plan["action"] == "add_managed_entry"
    assert plan["preserved_hook_names"] == ["user-linter"]
    assert target.read_bytes() == original
    assert (
        plan["managed_definition"]["PreToolUse"][0]["matcher"]
        == manager.MUTATING_MATCHER
    )
    assert plan["managed_definition"]["PostInvocation"][0]["timeout"] == 5
    commands = json.dumps(plan["managed_definition"])
    assert "antigravity_workflow_guard_v2.py" in commands
    assert "-CheckpointInterval 12" in commands
    assert "MaxInvocations" not in commands
    assert plan["checkpoint_interval"] == 12
    assert len(plan["handler_sha256"]) == 2

    applied = manager.apply(
        repo,
        runtime,
        receipts,
        plan["pre_hash"],
        plan["post_hash"],
        loop_cap=12,
    )
    assert applied["applied"] is True
    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["user-linter"] == {"enabled": True}
    assert manager.MANAGED_HOOK in document
    receipt = json.loads(
        (receipts / applied["receipt_id"] / "receipt.json").read_text(encoding="utf-8")
    )
    assert receipt["state"] == "applied"
    assert receipt["pre_hash"] == plan["pre_hash"]
    assert receipt["post_hash"] == plan["post_hash"]
    assert receipt["checkpoint_interval"] == 12
    assert len(receipt["handler_sha256"]) == 2

    target_before_inspect = target.read_bytes()
    receipt_path = receipts / applied["receipt_id"] / "receipt.json"
    receipt_before_inspect = receipt_path.read_bytes()
    status = manager.inspect_status(repo, runtime, receipts, checkpoint_interval=12)
    assert status["state"] == "current_receipted_definition"
    assert status["matches_saved_preference"] is True
    assert status["receipt_bound"] is True
    assert status["handlers_match_receipt"] is True
    assert status["read_only_probe"] is True
    assert target.read_bytes() == target_before_inspect
    assert receipt_path.read_bytes() == receipt_before_inspect

    reverse_plan = manager.preview_reverse(repo, receipts)
    assert reverse_plan["available"] and reverse_plan["change_required"]
    reversed_result = manager.reverse(repo, receipts, reverse_plan["receipt_id"])
    assert reversed_result["reversed"] is True
    assert target.read_bytes() == original
    assert (
        receipts / reversed_result["reverse_receipt_id"] / "displaced-current.json"
    ).is_file()


def test_created_hooks_file_is_preserved_in_reverse_receipt_then_removed(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    receipts = tmp_path / "receipts"
    runtime = _runtime(tmp_path / "runtime")
    plan = manager.preview(repo, runtime, receipts)
    manager.apply(repo, runtime, receipts, plan["pre_hash"], plan["post_hash"])
    target = repo / ".agents" / "hooks.json"
    assert target.is_file()
    reverse_plan = manager.preview_reverse(repo, receipts)
    reversed_result = manager.reverse(repo, receipts, reverse_plan["receipt_id"])
    assert not target.exists()
    assert (
        receipts / reversed_result["reverse_receipt_id"] / "removed-target.json"
    ).is_file()


def test_collision_drift_and_stale_preview_fail_closed(tmp_path):
    repo = tmp_path / "repo"
    target = repo / ".agents" / "hooks.json"
    target.parent.mkdir(parents=True)
    target.write_text(
        json.dumps({manager.MANAGED_HOOK: {"enabled": False}}), encoding="utf-8"
    )
    receipts = tmp_path / "receipts"
    runtime = _runtime(tmp_path / "runtime")
    collision = manager.preview(repo, runtime, receipts)
    assert collision["available"] is False and collision["collision"] is True

    target.write_text("{}\n", encoding="utf-8")
    plan = manager.preview(repo, runtime, receipts)
    target.write_text('{"user-change":true}\n', encoding="utf-8")
    stale = manager.apply(repo, runtime, receipts, plan["pre_hash"], plan["post_hash"])
    assert stale["available"] is False
    assert "preview" in stale["reason"]


def test_reverse_refuses_post_apply_drift(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    receipts = tmp_path / "receipts"
    runtime = _runtime(tmp_path / "runtime")
    plan = manager.preview(repo, runtime, receipts)
    manager.apply(repo, runtime, receipts, plan["pre_hash"], plan["post_hash"])
    target = repo / ".agents" / "hooks.json"
    document = json.loads(target.read_text(encoding="utf-8"))
    document["user-after-apply"] = {"enabled": True}
    target.write_text(json.dumps(document), encoding="utf-8")
    reverse_plan = manager.preview_reverse(repo, receipts)
    assert reverse_plan["available"] is False
    assert reverse_plan["drift"] is True


def test_pending_apply_is_recovered_from_verified_post_hash(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    receipts = tmp_path / "receipts"
    runtime = _runtime(tmp_path / "runtime")
    plan = manager.preview(repo, runtime, receipts)
    applied = manager.apply(
        repo, runtime, receipts, plan["pre_hash"], plan["post_hash"]
    )
    receipt_path = receipts / applied["receipt_id"] / "receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["state"] = "pending"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")

    recovered = manager.preview(repo, runtime, receipts)
    assert recovered["available"] is True
    assert recovered["action"] == "already_configured"
    finalized = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert finalized["state"] == "applied"
    assert "recovered_at" in finalized


def test_already_configured_refuses_versioned_handler_dependency_drift(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    receipts = tmp_path / "receipts"
    runtime = _runtime(tmp_path / "runtime")
    plan = manager.preview(repo, runtime, receipts, checkpoint_interval=12)
    manager.apply(
        repo,
        runtime,
        receipts,
        plan["pre_hash"],
        plan["post_hash"],
        checkpoint_interval=12,
    )
    (runtime / "scripts" / "antigravity_hook_guard.py").write_text(
        "# dependency drift\n", encoding="utf-8"
    )
    drift = manager.preview(repo, runtime, receipts, checkpoint_interval=12)
    assert drift["available"] is False
    assert drift["handler_drift"] is True


def test_symlink_target_requires_manual_review(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".agents").symlink_to(outside, target_is_directory=True)
    plan = manager.preview(repo, _runtime(tmp_path / "runtime"), tmp_path / "receipts")
    assert plan["available"] is False
    assert "symlink" in plan["reason"]


@pytest.mark.parametrize("checkpoint_interval", [-1, 129])
def test_checkpoint_interval_bounds(checkpoint_interval, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    plan = manager.preview(
        repo,
        _runtime(tmp_path / "runtime"),
        tmp_path / "receipts",
        checkpoint_interval=checkpoint_interval,
    )
    assert plan["available"] is False
    assert "0 to 128" in plan["reason"]


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell Core unavailable")
def test_powershell_guard_fails_closed_and_enforces_scope(tmp_path):
    repo = tmp_path / "repo"
    outside = tmp_path / "outside"
    repo.mkdir()
    outside.mkdir()
    (repo / "link-out").symlink_to(outside, target_is_directory=True)
    guard_script = ROOT / "scripts" / "antigravity_hook_guard.ps1"

    def invoke(event, payload, *extra):
        completed = subprocess.run(
            [
                "pwsh",
                "-NoProfile",
                "-File",
                str(guard_script),
                "-Event",
                event,
                "-Repo",
                str(repo),
                *extra,
            ],
            input=json.dumps(payload),
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(completed.stdout)

    assert invoke("PreToolUse", [])["decision"] == "force_ask"
    assert (
        invoke("PreToolUse", _pre("write_to_file", {"TargetFile": str(outside / "x")}))[
            "decision"
        ]
        == "deny"
    )
    assert (
        invoke(
            "PreToolUse",
            _pre("write_to_file", {"TargetFile": str(repo / "link-out" / "x")}),
        )["decision"]
        == "deny"
    )
    assert (
        invoke("PostInvocation", {"invocationNum": 11}, "-MaxInvocations", "12")[
            "terminationBehavior"
        ]
        == "terminate"
    )


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell Core unavailable")
def test_powershell_manager_preserves_and_reverses_existing_hooks(tmp_path):
    repo = tmp_path / "repo"
    target = repo / ".agents" / "hooks.json"
    target.parent.mkdir(parents=True)
    original = b'{"user-hook":{"enabled":true}}\n'
    target.write_bytes(original)
    receipts = tmp_path / "receipts"
    manager_script = ROOT / "scripts" / "antigravity_hook_manager.ps1"

    def invoke(operation, *extra):
        command = [
            "pwsh",
            "-NoProfile",
            "-File",
            str(manager_script),
            "-Operation",
            operation,
            "-Repo",
            str(repo),
            "-RuntimeRoot",
            str(ROOT),
            "-ReceiptRoot",
            str(receipts),
            "-LoopCap",
            "12",
            *extra,
        ]
        completed = subprocess.run(command, check=True, capture_output=True, text=True)
        return json.loads(completed.stdout)

    plan = invoke("preview")
    assert plan["available"] and plan["action"] == "add_managed_entry", plan
    assert target.read_bytes() == original
    applied = invoke(
        "apply",
        "-ExpectedPreHash",
        plan["pre_hash"],
        "-ExpectedPostHash",
        plan["post_hash"],
    )
    assert applied["applied"] is True

    receipt_path = receipts / applied["receipt_id"] / "receipt.json"
    target_before_inspect = target.read_bytes()
    receipt_before_inspect = receipt_path.read_bytes()
    inspected = invoke("inspect")
    assert inspected["state"] == "current_receipted_definition"
    assert inspected["receipt_bound"] is True
    assert inspected["handlers_match_receipt"] is True
    assert inspected["read_only_probe"] is True
    assert target.read_bytes() == target_before_inspect
    assert receipt_path.read_bytes() == receipt_before_inspect

    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["state"] = "pending"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    recovered = invoke("preview")
    assert recovered["available"] is True
    assert recovered["action"] == "already_configured"
    assert json.loads(receipt_path.read_text(encoding="utf-8"))["state"] == "applied"

    reverse_plan = invoke("preview-reverse")
    reversed_result = invoke("reverse", "-ReceiptId", reverse_plan["receipt_id"])
    assert reversed_result["reversed"] is True
    assert target.read_bytes() == original
