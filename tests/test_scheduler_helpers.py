"""Actual Bash helper entry points with an inert scheduler in a private runtime.

The PATH launcher substitutes only the copied runtime's transport. No systemctl,
crontab, daemon, installed profile or real owner schedule is invoked.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from anisguard.platform import scheduler_transaction as scheduler

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 6, 10, 0, tzinfo=timezone.utc)


def canonical(value):
    return (
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def refresh(record):
    record["payload_hash"] = digest(
        {k: v for k, v in record.items() if k != "payload_hash"}
    )
    return record


class Harness:
    def __init__(self, tmp_path):
        self.runtime = tmp_path / "runtime"
        self.root = tmp_path / "projects"
        self.home = tmp_path / "home"
        self.repo = self.root / "selected"
        self.bin = tmp_path / "bin"
        self.state = tmp_path / "fake-state.json"
        for path in (self.runtime, self.repo, self.home, self.bin):
            path.mkdir(parents=True)
        (self.repo / ".git").mkdir()
        names = set(scheduler.SOURCE_NAMES) | {
            "Remove-Shield.sh",
            "anisguard/platform/hook_harnesses.py",
        }
        from anisguard.paths import resolve_runtime_script

        for name in names:
            source = resolve_runtime_script(ROOT, name)
            if source.is_file() and name != "gem-core":
                target = self.runtime / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        for source in ROOT.glob("*_contract.json"):
            shutil.copy2(source, self.runtime / source.name)
        source = (ROOT / "tests/test_scheduler_transaction.py").read_text()
        tree = ast.parse(source)
        transport = next(
            n
            for n in tree.body
            if isinstance(n, ast.ClassDef) and n.name == "FakeTransport"
        )
        launcher = (
            f"#!{sys.executable}\n"
            + r"""import json, os, subprocess, sys
from datetime import datetime
from pathlib import Path
runtime=Path(sys.argv[3]);sys.path.insert(0,str(runtime))
from anisguard.platform import scheduler_transaction as scheduler
"""
            + ast.get_source_segment(source, transport)
            + r"""
state_path=Path(os.environ['ANISGUARD_HELPER_TEST_STATE'])
home=Path(os.environ['ANISGUARD_HELPER_TEST_HOME'])
transport=FakeTransport(home)
state=json.loads(state_path.read_text()) if state_path.exists() else {}
for key,value in state.items():
    if hasattr(transport,key) and key not in ('home','calls','hook'):
        setattr(transport,key,value)
scheduler.LinuxTransport=lambda:transport
original_now=scheduler._now
def fake_now(now=None):
    if now is None:
        now=datetime.fromisoformat(os.environ['ANISGUARD_HELPER_TEST_NOW'])
    return original_now(now)
scheduler._now=fake_now
source=sys.argv[2];sys.argv=[sys.argv[0],*sys.argv[3:]]
if os.environ.get('ANISGUARD_HELPER_TEST_FILE_FAILURE'):
    seam='''
_original_atomic=atomic
_target_writes=0
def atomic(path,payload,mode=0o600,expected=None):
    global _target_writes
    if expected is not None and path.name in ('AGENTS.md','mcp_config.json'):
        _target_writes+=1
        if _target_writes==2:raise OSError('injected second-file write interruption')
    return _original_atomic(path,payload,mode,expected)
'''
    source=source.replace('try:\n    main()',seam+'\ntry:\n    main()')
try:exec(compile(source,'<actual-helper>','exec'),{'__name__':'__main__'})
finally:
    after={k:v for k,v in vars(transport).items() if k not in ('home','hook','calls')}
    after['calls']=state.get('calls',[])+transport.calls
    state_path.write_text(json.dumps(after))
"""
        )
        launcher_path = self.bin / "python3"
        launcher_path.write_text(launcher)
        launcher_path.chmod(0o700)
        self.environment = dict(
            os.environ,
            PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
            HOME=str(self.home),
            ANISGUARD_HELPER_TEST_STATE=str(self.state),
            ANISGUARD_HELPER_TEST_HOME=str(self.home),
            ANISGUARD_HELPER_TEST_NOW=NOW.isoformat(),
        )
        self.environment.pop("ANISGUARD_STATE_DIR", None)
        self.before = (
            b"Owner prose\n<!-- ANISGUARD:BEGIN -->\nmanaged instruction\n"
            b"<!-- ANISGUARD:END -->\nKeep this.\n"
        )
        (self.repo / "AGENTS.md").write_bytes(self.before)
        (self.repo / ".agents/memory").mkdir(parents=True)
        (self.repo / ".agents/memory/core_memory.md").write_text("preserved memory")
        self.other = {"command": "literal $(never executes)", "args": ["keep"]}
        (self.repo / ".agents/mcp_config.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "other": self.other,
                        "anisguard-memory": {
                            "command": str(self.runtime / "gem-core"),
                            "args": ["mcp"],
                            "cwd": str(self.repo),
                            "env": {"ANISGUARD_REPO_ROOT": str(self.repo)},
                        },
                    }
                }
            )
        )

    def run(self, helper, *args, request=None, raw=None, ok=True):
        command = ["/bin/bash", str(self.runtime / helper)]
        if request is not None or raw is not None:
            command.append("--review-stdin")
            input_data = raw if raw is not None else canonical(request)
        else:
            input_data = None
        result = subprocess.run(
            [*command, *map(str, args)],
            input=input_data,
            capture_output=True,
            env=self.environment,
            timeout=20,
        )
        assert result.returncode == (0 if ok else 1), result.stderr.decode(
            errors="replace"
        ) + result.stdout.decode(errors="replace")
        text = result.stdout.decode("utf-8")
        if input_data is not None:
            packet = json.loads(text)
            assert packet["packet_kind"] == "anisguard_deactivation_review"
            assert packet["schema_version"] == 1
            assert packet["success"] is ok
            return packet
        lines = [
            line
            for line in text.splitlines()
            if line.startswith("[SCHEDULER_RESULT] ")
            or line.startswith("[DEACTIVATION_RESULT] ")
        ]
        assert len(lines) == 1
        return json.loads(lines[0].split(" ", 1)[1])

    def enable(self, *args, ok=True):
        return self.run(
            "Enable-AutoShield.sh",
            "-t",
            self.root,
            "--user-root",
            self.home,
            *args,
            ok=ok,
        )

    def machine(self, action, **fields):
        ok = fields.pop("ok", True)
        return self.run(
            "Remove-Shield.sh",
            request={
                "action": action,
                "target": str(self.root),
                "user_root": str(self.home),
                **fields,
            },
            ok=ok,
        )

    def review_file(self, number=1):
        return self.home / ".anisguard/scheduler-reviews-v1" / (f"{number:032x}.json")

    def fake(self, **fields):
        state = json.loads(self.state.read_text()) if self.state.exists() else {}
        state.update(fields)
        self.state.write_text(json.dumps(state))

    def calls(self):
        return json.loads(self.state.read_text())["calls"]

    def mutations(self):
        return [
            argv
            for argv, _ in self.calls()
            if argv[0] == "systemctl"
            and argv[2] in ("enable", "disable", "start", "stop", "daemon-reload")
            or argv[0] == "crontab"
            and argv[1] in ("-", "-r")
        ]

    def install(self):
        path = self.review_file()
        reviewed = self.enable("--plan-file", path)
        return self.enable("--plan-file", path, "--apply", reviewed["preview_id"])

    def issue(self):
        return self.machine("preview", repos=[str(self.repo)])

    def apply(self, issued, **fields):
        return self.machine(
            "apply",
            plan=issued["private_plan"],
            expected_id=issued["public"]["preview_id"],
            **fields,
        )


@pytest.fixture
def h(tmp_path):
    return Harness(tmp_path)


def test_enable_preview_is_read_only_and_not_applied(h):
    result = h.enable()
    assert result["preview"] and not result["scheduler_applied"]
    assert result["plan_retained"] is False
    assert not (h.home / ".anisguard").exists()
    assert not h.mutations()
    assert h.enable()["preview_id"] == result["preview_id"]


def test_default_off_absent_is_pure_no_change(h):
    result = h.enable("-d", "--plan-file", h.review_file())
    assert result["no_change"] and not result["scheduler_applied"]
    assert result["registered"] is False
    assert not (h.home / ".anisguard").exists()
    assert not h.mutations()


def test_retained_enable_roundtrip_and_private_collision_refusal(h):
    path = h.review_file()
    review = h.enable("--plan-file", path)
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    before = path.read_bytes()
    assert not review["scheduler_applied"]
    h.enable("--plan-file", path, ok=False)
    assert path.read_bytes() == before
    result = h.enable("--plan-file", path, "--apply", review["preview_id"])
    assert result["scheduler_applied"] and result["state"] == "applied"
    assert h.enable("--inspect")["registered"] is True
    reverse_path = h.review_file(2)
    reverse = h.enable("--reverse", result["receipt_dir"], "--plan-file", reverse_path)
    restored = h.enable(
        "--reverse",
        result["receipt_dir"],
        "--plan-file",
        reverse_path,
        "--apply",
        reverse["preview_id"],
    )
    assert restored["reversed"]
    assert h.enable("--inspect")["registered"] is False
    assert (
        json.loads(h.state.read_text())["cron"]
        == "MAILTO=owner\n15 * * * * owner-command # preserve\n"
    )


def test_scheduler_reverse_passes_original_ack_and_refuses_new_cron(h):
    installed = h.install()
    path = h.review_file(2)
    reviewed = h.enable("--reverse", installed["receipt_dir"], "--plan-file", path)
    h.fake(cron="foreign changed state\n")
    before = len(h.mutations())
    h.enable("--plan-file", path, "--apply", reviewed["preview_id"], ok=False)
    assert len(h.mutations()) == before


@pytest.mark.parametrize(
    "drift", ["source", "config", "expiry", "scope", "hash", "state"]
)
def test_enable_original_review_refuses_drift(h, drift):
    path = h.review_file()
    review = h.enable("--plan-file", path)
    if drift == "source":
        with (h.runtime / "Remove-Shield.sh").open("a") as stream:
            stream.write("\n# source changed\n")
    elif drift == "config":
        (h.home / ".anisguard/config.json").write_text('{"slider-context":37}')
    elif drift == "expiry":
        h.environment["ANISGUARD_HELPER_TEST_NOW"] = (
            NOW + timedelta(seconds=600)
        ).isoformat()
    elif drift in ("scope", "hash"):
        value = json.loads(path.read_text())
        if drift == "scope":
            value["root"] = str(h.repo)
        else:
            value["payload_hash"] = "0" * 64
        marker = '{"generated_by":"anisguard-cli-review-v1",\n'
        value.pop("generated_by")
        path.write_bytes(marker.encode() + canonical(value)[1:])
    else:
        h.fake(cron="changed by external caller\n")
    h.enable("--plan-file", path, "--apply", review["preview_id"], ok=False)
    assert not h.mutations()


def test_disable_ignores_malformed_preferences_and_retains_original_cache(h):
    installed = h.install()
    (h.home / ".anisguard/config.json").write_text("broken preference JSON")
    path = h.review_file(2)
    review = h.enable("-d", "--plan-file", path)
    disabled = h.enable("-d", "--plan-file", path, "--apply", review["preview_id"])
    assert disabled["scheduler_applied"]
    assert h.enable("--inspect")["registered"] is False
    assert Path(installed["receipt_dir"]).exists()


def test_machine_preview_redacts_private_cron_and_writes_nothing(h):
    issued = h.issue()
    assert issued["private_plan"]["scheduler_plan"]["before"]["cron"]
    assert "owner-command" not in json.dumps(issued["public"])
    assert issued["public"]["side_effects"] == "none"
    assert not (h.home / ".anisguard").exists()
    assert not (h.root / ".anisguard-deactivation-recovery").exists()
    assert (h.repo / "AGENTS.md").read_bytes() == h.before
    assert not h.mutations()


def test_machine_apply_files_and_file_only_reverse_preserves_other_data(h):
    issued = h.issue()
    assert (
        h.machine(
            "preflight",
            plan=issued["private_plan"],
            expected_id=issued["public"]["preview_id"],
        )["public"]["side_effects"]
        == "none_preflight_only"
    )
    applied = h.apply(issued)
    assert applied["private_plan"] is None
    result = applied["public"]
    assert result["files_applied"] and not result["scheduler_applied"]
    assert (h.repo / "AGENTS.md").read_bytes() == b"Owner prose\nKeep this.\n"
    assert json.loads((h.repo / ".agents/mcp_config.json").read_text()) == {
        "mcpServers": {"other": h.other}
    }
    assert (h.repo / ".agents/memory/core_memory.md").read_text() == "preserved memory"
    undo = h.machine("reverse-preview", receipt_dir=result["receipt_dir"])
    restored = h.machine(
        "reverse-apply",
        plan=undo["private_plan"],
        expected_id=undo["public"]["preview_id"],
    )["public"]
    assert restored["reversed"] and restored["scheduler_applied"] is False
    assert restored["schedule_restoration"].startswith("not included")
    assert (h.repo / "AGENTS.md").read_bytes() == h.before
    assert not h.mutations()


def test_machine_owned_schedule_link_and_separate_restoration(h):
    installed = h.install()
    issued = h.issue()
    result = h.apply(issued)["public"]
    assert result["scheduler_applied"]
    assert result["schedulerUndo"]["separate_review_required"]
    receipt = json.loads((Path(result["receipt_dir"]) / "receipt.json").read_text())
    assert receipt["scheduler_followup"]["state"] == "applied"
    assert (
        receipt["scheduler_followup"]["receipt_dir"] == result["scheduler_receipt_dir"]
    )
    undo = h.machine("reverse-preview", receipt_dir=result["receipt_dir"])
    count = len(h.mutations())
    h.machine(
        "reverse-apply",
        plan=undo["private_plan"],
        expected_id=undo["public"]["preview_id"],
    )
    assert len(h.mutations()) == count
    assert h.enable("--inspect")["registered"] is False
    assert Path(installed["receipt_dir"]).exists()


@pytest.mark.parametrize(
    "drift",
    [
        "file",
        "mode",
        "source",
        "state",
        "expiry",
        "scope",
        "payload",
        "inner",
        "kind",
        "extra",
    ],
)
def test_machine_preflight_refuses_before_any_file_or_schedule_writes(h, drift):
    issued = h.issue()
    record = copy.deepcopy(issued["private_plan"])
    if drift == "file":
        (h.repo / "AGENTS.md").write_bytes(b"owner edited")
    elif drift == "mode":
        target = h.repo / "AGENTS.md"
        target.chmod((target.stat().st_mode & 0o777) ^ 0o040)
    elif drift == "source":
        with (h.runtime / "Enable-AutoShield.sh").open("a") as stream:
            stream.write("\n# changed source\n")
    elif drift == "state":
        h.fake(cron="foreign addition\n")
    elif drift == "expiry":
        h.environment["ANISGUARD_HELPER_TEST_NOW"] = (
            NOW + timedelta(seconds=600)
        ).isoformat()
    elif drift == "scope":
        record["user_root"] = str(h.root)
    elif drift == "payload":
        record["payload_hash"] = "0" * 64
    elif drift == "inner":
        record["scheduler_plan"]["root"] = str(h.repo)
        refresh(record)
    elif drift == "kind":
        record["kind"] = "file_reverse"
    else:
        record["arbitrary_code"] = "not accepted"
    before = (h.repo / "AGENTS.md").read_bytes()
    h.machine(
        "apply", plan=record, expected_id=issued["public"]["preview_id"], ok=False
    )
    assert (h.repo / "AGENTS.md").read_bytes() == before
    assert not (h.root / ".anisguard-deactivation-recovery").exists()
    assert not h.mutations()


def test_receipted_scheduler_failure_keeps_file_undo_separate(h):
    h.install()
    issued = h.issue()
    h.fake(failure="stop")
    failed = h.apply(issued, ok=False)["public"]
    assert failed["files_may_have_changed"]
    assert failed["scheduler_failure"]["receipt_dir"]
    receipt_dir = Path(failed["receipt_dir"])
    receipt = json.loads((receipt_dir / "receipt.json").read_text())
    assert receipt["state"] == "applied"
    assert receipt["scheduler_followup"]["state"] == "failed"
    h.fake(failure=None)
    reviewed = h.machine("reverse-preview", receipt_dir=str(receipt_dir))
    count = len(h.mutations())
    restored = h.machine(
        "reverse-apply",
        plan=reviewed["private_plan"],
        expected_id=reviewed["public"]["preview_id"],
    )["public"]
    assert restored["schedulerUndo"]["state"] == "failed"
    assert len(h.mutations()) == count
    assert (h.repo / "AGENTS.md").read_bytes() == h.before


@pytest.mark.parametrize("state", ["pending", "unknown"])
def test_file_undo_blocks_pending_or_unknown_scheduler_links(h, state):
    h.install()
    result = h.apply(h.issue())["public"]
    path = Path(result["receipt_dir"]) / "receipt.json"
    receipt = json.loads(path.read_text())
    receipt["scheduler_followup"]["state"] = state
    path.write_bytes(canonical(receipt))
    before = (h.repo / "AGENTS.md").read_bytes()
    h.machine("reverse-preview", receipt_dir=result["receipt_dir"], ok=False)
    assert (h.repo / "AGENTS.md").read_bytes() == before


def test_file_reverse_original_state_and_receipt_drift_refusal(h):
    result = h.apply(h.issue())["public"]
    review = h.machine("reverse-preview", receipt_dir=result["receipt_dir"])
    (h.repo / "AGENTS.md").write_bytes(b"new owner edit")
    h.machine(
        "reverse-apply",
        plan=review["private_plan"],
        expected_id=review["public"]["preview_id"],
        ok=False,
    )
    assert (h.repo / "AGENTS.md").read_bytes() == b"new owner edit"


@pytest.mark.parametrize(
    "raw",
    [
        b'{"action":"preview","action":"apply"}',
        b'{"action":NaN}',
        b"[" * 97 + b"0" + b"]" * 97,
        b"{}" + b" " * (512 * 1024),
        b"\xff",
        b"[]",
    ],
    ids=["duplicate", "nonfinite", "deep", "oversized", "invalid_utf8", "array"],
)
def test_machine_strict_json_refusal_is_single_packet(h, raw):
    packet = h.run("Remove-Shield.sh", raw=raw, ok=False)
    assert packet["private_plan"] is None
    assert not (h.home / ".anisguard").exists()
    assert not h.mutations()


@pytest.mark.parametrize(
    "mutation",
    [
        "unknown_field",
        "foreign_repo",
        "symlink",
        "unknown_binding",
        "protected",
        "duplicate_repo",
    ],
)
def test_preview_rejects_unknown_scope_and_preserves_files(h, mutation):
    fields = {"repos": [str(h.repo)]}
    if mutation == "unknown_field":
        fields["transport"] = "arbitrary"
    elif mutation == "foreign_repo":
        fields["repos"] = [str(h.home)]
    elif mutation == "symlink":
        (h.repo / "AGENTS.md").unlink()
        (h.repo / "AGENTS.md").symlink_to(h.repo / ".agents/memory/core_memory.md")
    elif mutation == "unknown_binding":
        path = h.repo / ".agents/mcp_config.json"
        value = json.loads(path.read_text())
        value["mcpServers"]["anisguard-memory"]["command"] = "foreign"
        path.write_bytes(canonical(value))
    elif mutation == "protected":
        (h.repo / "AGENTS.md").chmod(0o444)
    else:
        fields["repos"] *= 2
    before = (h.repo / "AGENTS.md").read_bytes()
    h.machine("preview", **fields, ok=False)
    assert (h.repo / "AGENTS.md").read_bytes() == before
    assert not h.mutations()


def test_cli_deactivation_requires_retained_original_review(h):
    path = h.review_file()
    preview = h.run(
        "Remove-Shield.sh",
        "-t",
        h.root,
        "--user-root",
        h.home,
        "-d",
        "--plan-file",
        path,
    )
    assert "private_plan" not in preview and "owner-command" not in json.dumps(preview)
    assert path.exists()
    h.run(
        "Remove-Shield.sh",
        "-t",
        h.root,
        "--user-root",
        h.home,
        "-n",
        "-p",
        preview["preview_id"],
        ok=False,
    )
    result = h.run(
        "Remove-Shield.sh",
        "-t",
        h.root,
        "--user-root",
        h.home,
        "-n",
        "-p",
        preview["preview_id"],
        "--plan-file",
        path,
    )
    assert result["files_applied"]


def test_literal_shell_text_in_paths_and_json_never_executes(h, tmp_path):
    sentinel = tmp_path / "MUST_NOT_EXIST"
    hostile = (
        h.root
        / f"project $(touch {sentinel.name}); `touch {sentinel.name}` % unicode-🙂"
    )
    hostile.mkdir()
    (hostile / ".git").mkdir()
    (hostile / "AGENTS.md").write_bytes(h.before)
    result = h.machine("preview", repos=[str(hostile)])
    assert result["public"]["repos"] == [str(hostile)]
    assert not sentinel.exists()
    assert not (ROOT / sentinel.name).exists()


def test_absent_deactivation_apply_is_pure_no_change(h):
    (h.repo / "AGENTS.md").write_text("Owner only")
    (h.repo / ".agents/mcp_config.json").write_bytes(
        canonical({"mcpServers": {"other": h.other}})
    )
    result = h.apply(h.issue())["public"]
    assert result["no_change"]
    assert not (h.root / ".anisguard-deactivation-recovery").exists()
    assert not (h.home / ".anisguard").exists()
    assert not h.mutations()


def test_separate_file_target_and_owned_parent_schedule_are_disclosed(h):
    h.install()
    issued = h.run(
        "Remove-Shield.sh",
        request={
            "action": "preview",
            "target": str(h.repo),
            "user_root": str(h.home),
            "repos": [str(h.repo)],
        },
    )
    record = issued["private_plan"]
    assert record["root"] == str(h.repo)
    assert record["scheduler_plan"]["root"] == str(h.root)
    assert issued["public"]["scheduler"]["root"] == str(h.root)
    applied = h.run(
        "Remove-Shield.sh",
        request={
            "action": "apply",
            "target": str(h.repo),
            "user_root": str(h.home),
            "plan": record,
            "expected_id": record["preview_id"],
        },
    )["public"]
    assert (
        Path(applied["receipt_dir"]).parent
        == h.repo / ".anisguard-deactivation-recovery"
    )
    assert applied["schedulerUndo"]["root"] == str(h.root)
    review = h.run(
        "Remove-Shield.sh",
        request={
            "action": "reverse-preview",
            "target": str(h.repo),
            "user_root": str(h.home),
            "receipt_dir": applied["receipt_dir"],
        },
    )
    count = len(h.mutations())
    h.run(
        "Remove-Shield.sh",
        request={
            "action": "reverse-apply",
            "target": str(h.repo),
            "user_root": str(h.home),
            "plan": review["private_plan"],
            "expected_id": review["public"]["preview_id"],
        },
    )
    assert len(h.mutations()) == count


def test_owned_scope_requires_hash_bound_manifest_not_guessed_tags(h):
    installed = h.install()
    run = json.loads((Path(installed["receipt_dir"]) / "receipt.json").read_text())[
        "run_id"
    ]
    (h.home / ".anisguard/scheduler-v1/runs" / run / "manifest.json").unlink()
    h.machine("preview", repos=[str(h.repo)], ok=False)
    assert (h.repo / "AGENTS.md").read_bytes() == h.before


@pytest.mark.parametrize("value", [1, "true", None, [], {}])
def test_machine_stray_audit_requires_strict_boolean(h, value):
    h.machine("preview", repos=[str(h.repo)], sweep_strays=value, ok=False)


def test_stray_audit_is_bounded_report_only_and_retained(h):
    artifact = h.repo / "skills.json"
    artifact.write_text("user artifact preserved")
    issued = h.machine("preview", repos=[str(h.repo)], sweep_strays=True)
    assert issued["private_plan"]["sweep_strays"] is True
    assert str(artifact) in issued["public"]["stray_audit"]["artifacts"]
    assert issued["public"]["stray_audit"]["deleted"] is False
    h.apply(issued)
    assert artifact.read_text() == "user artifact preserved"


def test_existing_cooperative_lock_is_preserved_and_blocks_file_writes(h):
    issued = h.issue()
    base = h.root / ".anisguard-deactivation-recovery"
    base.mkdir(mode=0o700)
    lock = base / "lock"
    lock.write_text("unknown existing transaction")
    h.apply(issued, ok=False)
    assert lock.read_text() == "unknown existing transaction"
    assert (h.repo / "AGENTS.md").read_bytes() == h.before
    assert not h.mutations()


def test_interrupted_second_file_write_keeps_exact_preimages_and_recovers(h):
    issued = h.issue()
    h.environment["ANISGUARD_HELPER_TEST_FILE_FAILURE"] = "1"
    failed = h.apply(issued, ok=False)["public"]
    h.environment.pop("ANISGUARD_HELPER_TEST_FILE_FAILURE")
    directory = Path(failed["receipt_dir"])
    receipt = json.loads((directory / "receipt.json").read_text())
    assert receipt["state"] == "failed"
    assert (h.repo / "AGENTS.md").read_bytes() == b"Owner prose\nKeep this.\n"
    assert (
        "anisguard-memory"
        in json.loads((h.repo / ".agents/mcp_config.json").read_text())["mcpServers"]
    )
    assert (directory / "0.before").read_bytes() == h.before
    reviewed = h.machine("reverse-preview", receipt_dir=str(directory))
    h.machine(
        "reverse-apply",
        plan=reviewed["private_plan"],
        expected_id=reviewed["public"]["preview_id"],
    )
    assert (h.repo / "AGENTS.md").read_bytes() == h.before
    assert not h.mutations()


def test_private_review_store_refuses_symlink_escape_and_unknown_bytes(h):
    path = h.review_file()
    path.parent.mkdir(parents=True, mode=0o700)
    path.symlink_to(h.repo / "AGENTS.md")
    h.enable("--plan-file", path, ok=False)
    assert (h.repo / "AGENTS.md").read_bytes() == h.before
    path.unlink()
    path.write_text("unknown private state")
    path.chmod(0o600)
    h.enable("--plan-file", path, "--apply", "0" * 64, ok=False)
    assert path.read_text() == "unknown private state"


def test_unknown_recovery_receipt_fails_closed_without_touching_files(h):
    directory = h.root / ".anisguard-deactivation-recovery" / ("a" * 32)
    directory.mkdir(parents=True)
    path = directory / "receipt.json"
    path.write_text('{"schema":1,"operation":"deactivate"}')
    h.machine("reverse-preview", receipt_dir=str(directory), ok=False)
    assert path.read_text() == '{"schema":1,"operation":"deactivate"}'
    assert (h.repo / "AGENTS.md").read_bytes() == h.before


def test_owned_remove_disable_ignores_broken_saved_preferences(h):
    h.install()
    (h.home / ".anisguard/config.json").write_text("invalid saved preferences")
    result = h.apply(h.issue())["public"]
    assert result["scheduler_applied"]
    assert h.enable("--inspect")["registered"] is False


def test_cli_stray_audit_preserves_reported_artifacts(h):
    artifact = h.repo / "skills.json"
    artifact.write_text("preserved artifact")
    result = h.run("Remove-Shield.sh", "-t", h.root, "--user-root", h.home, "-d", "-s")
    assert result["sweep_strays"] is True
    assert str(artifact) in result["stray_audit"]["artifacts"]
    assert artifact.read_text() == "preserved artifact"
    assert not h.mutations()


@pytest.mark.parametrize("phase", ("preview", "preflight"))
@pytest.mark.parametrize("collision", ("linked", "file", "writable", "capacity"))
def test_recovery_location_is_validated_before_review_or_writes(h, phase, collision):
    issued = h.issue() if phase == "preflight" else None
    base = h.root / ".anisguard-deactivation-recovery"
    if collision == "linked":
        outside = h.home / "owner-recovery"
        outside.mkdir()
        base.symlink_to(outside, target_is_directory=True)
    elif collision == "file":
        base.write_bytes(b"preserved user-owned file")
    else:
        base.mkdir(mode=0o700)
        if collision == "writable":
            base.chmod(0o777)
        else:
            for i in range(256):
                (base / f"preserved-{i}").write_bytes(b"receipt retained")
    before = {p: p.read_bytes() for p in h.root.rglob("*") if p.is_file()}
    mode = base.lstat().st_mode
    if issued is None:
        result = h.machine("preview", repos=[str(h.repo)], ok=False)
    else:
        result = h.machine(
            "preflight",
            plan=issued["private_plan"],
            expected_id=issued["public"]["preview_id"],
            ok=False,
        )
    assert not result["success"]
    assert {p: p.read_bytes() for p in before} == before
    assert base.lstat().st_mode == mode
    assert h.mutations() == []
    assert not (base / "lock").exists()


def test_recovery_preflight_does_not_create_missing_directory(h):
    issued = h.issue()
    result = h.machine(
        "preflight",
        plan=issued["private_plan"],
        expected_id=issued["public"]["preview_id"],
    )
    assert (
        result["success"] and result["public"]["side_effects"] == "none_preflight_only"
    )
    assert not (h.root / ".anisguard-deactivation-recovery").exists()
    assert h.mutations() == []


def test_existing_recovery_directory_requires_the_invoking_owner(h):
    # Execute the actual embedded validator with another caller UID. Creating
    # another user's directory is neither required nor authorized by this test.
    source = (
        (ROOT / "scripts" / "linux" / "Remove-Shield.sh")
        .read_text()
        .split("<<'PY_DRIVER' || true\n", 1)[1]
        .split("\nPY_DRIVER\n", 1)[0]
    )
    tree = ast.parse(source)
    function = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "recovery_base"
    )
    base = h.root / ".anisguard-deactivation-recovery"
    base.mkdir(mode=0o700)
    namespace = {
        "safe": lambda path, root: path,
        "RECOVERY": base.name,
        "os": type(
            "OtherCaller", (), {"getuid": staticmethod(lambda: os.getuid() + 1)}
        ),
    }
    exec(
        compile(
            ast.Module(body=[function], type_ignores=[]),
            "<actual-recovery-validator>",
            "exec",
        ),
        namespace,
    )
    with pytest.raises(ValueError, match="ownership"):
        namespace["recovery_base"](h.root, create=False)
    assert list(base.iterdir()) == [] and base.stat().st_uid == os.getuid()
