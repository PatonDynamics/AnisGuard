"""Claude Code as a managed client: connect, undo, promote, and save on time."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from anisguard.core import live_pulse, token_budget
from anisguard.platform import hook_harnesses, runtime_registration
from anisguard.platform import runtime_resolver as resolver
from scripts import hook_capture
from scripts.prepare_context_runtime import prepare as seal
from tests.test_context_runtime_bundle import HOOK_ADAPTER, source_tree, unseal

LINUX = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="sealed hooks require Linux"
)
USER_SETTINGS = {
    "permissions": {"allow": ["Bash(npm test)"]},
    "hooks": {
        "Stop": [{"hooks": [{"type": "command", "command": "notify-send done"}]}],
        "PreToolUse": [{"matcher": "Bash", "hooks": []}],
    },
}


def portable_runtime(root: Path, *, capture: bool = True) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    binary = root / ("gem-core.exe" if os.name == "nt" else "gem-core")
    binary.write_text("native")
    binary.chmod(0o755)
    if capture:
        (root / "scripts").mkdir(exist_ok=True)
        (root / "scripts/hook_capture.py").write_text("")
    return resolver.resolve_runtime(root)


def connect(repo: Path, runtime: dict) -> dict:
    preview = resolver.preview(repo, "claude", runtime)
    assert preview["available"], preview
    return resolver.apply(repo, "claude", runtime, preview_id=preview["preview_id"])


def undo(repo: Path, receipt: str) -> None:
    plan = resolver.reverse(repo, "claude", receipt_dir=receipt)
    resolver.reverse(repo, "claude", receipt_dir=receipt, preview_id=plan["preview_id"])


def managed(settings: dict) -> dict[str, list[str]]:
    return {
        event: [
            hook["command"]
            for group in groups
            for hook in group["hooks"]
            if hook_harnesses.is_managed_claude_hook(hook)
        ]
        for event, groups in settings["hooks"].items()
    }


@LINUX
def test_connecting_keeps_owner_settings_and_undo_restores_exact_files(tmp_path):
    repo = tmp_path / "a repo & more"
    (repo / ".claude").mkdir(parents=True)
    settings = repo / resolver.CLAUDE_SETTINGS
    settings.write_text(json.dumps(USER_SETTINGS))
    (repo / ".mcp.json").write_text('{"mcpServers":{"other":{"command":"keep"}}}')
    before = {p: p.read_bytes() for p in (settings, repo / ".mcp.json")}
    runtime = portable_runtime(tmp_path / "runtime")

    first = connect(repo, runtime)
    connect(repo, runtime)  # Connecting again must not duplicate hooks.
    data = json.loads(settings.read_text())
    assert data["permissions"] == USER_SETTINGS["permissions"]
    assert data["hooks"]["PreToolUse"] == USER_SETTINGS["hooks"]["PreToolUse"]
    assert data["hooks"]["Stop"][0] == USER_SETTINGS["hooks"]["Stop"][0]
    commands = managed(data)
    assert {k: len(v) for k, v in commands.items() if v} == {
        "PostToolUse": 1,
        "PreCompact": 1,
        "Stop": 1,
    }
    assert shlex.split(commands["Stop"][0])[-4] == str(repo)
    servers = json.loads((repo / ".mcp.json").read_text())["mcpServers"]
    assert servers["other"] == {"command": "keep"}
    env = servers["anisguard-memory"]["env"]
    assert env["ANISGUARD_REPO_ROOT"] == str(repo)
    assert env["GEM_CORE_INDEX_PATH"].endswith("anisguard-claude-index.bin")

    latest = sorted((repo / resolver.RECOVERY).iterdir())
    undo(repo, str(next(p for p in latest if str(p) != first["receipt_dir"])))
    undo(repo, first["receipt_dir"])
    assert {p: p.read_bytes() for p in before} == before


@pytest.mark.parametrize(
    "entry",
    [
        {"command": "someone-elses-server"},
        {
            "command": "/x/gem-core",
            "args": ["mcp"],
            "env": {"ANISGUARD_REPO_ROOT": "/other"},
        },
    ],
)
def test_another_server_with_the_same_name_is_never_replaced(tmp_path, entry):
    target = tmp_path / ".mcp.json"
    target.write_text(json.dumps({"mcpServers": {"anisguard-memory": entry}}))
    before = target.read_bytes()
    result = resolver.preview(tmp_path, "claude", portable_runtime(tmp_path / "rt"))
    assert not result["available"] and "manual review" in result["reason"]
    assert target.read_bytes() == before


@LINUX
@pytest.mark.parametrize("hooks", [[], {"Stop": {}}])
def test_invalid_claude_hooks_are_refused(tmp_path, hooks):
    settings = tmp_path / resolver.CLAUDE_SETTINGS
    settings.parent.mkdir()
    settings.write_text(json.dumps({"hooks": hooks}))
    result = resolver.preview(tmp_path, "claude", portable_runtime(tmp_path / "rt"))
    assert not result["available"] and "hooks" in result["reason"]


def test_preview_names_what_the_runtime_can_install(tmp_path):
    runtime = portable_runtime(tmp_path / "bare", capture=False)
    preview = resolver.preview(tmp_path, "claude", runtime)
    assert preview["followups"]["claude_code_hooks"] == "memory_server_only"
    connect(tmp_path, runtime)
    assert not (tmp_path / resolver.CLAUDE_SETTINGS).exists()


@LINUX
def test_sealed_runtime_adds_startup_context_only_when_its_adapter_supports_it(
    tmp_path,
):
    repo, native, target = source_tree(tmp_path)
    (repo / "scripts").mkdir(exist_ok=True)
    (repo / "scripts/hook_capture.py").write_text("import helper\n")
    seal(repo, native, target)
    try:
        runtime = resolver.resolve_runtime(target)
        old = resolver.claude_hook_support(runtime)
        assert old in {"capture_and_compaction", "memory_server_only"}
    finally:
        unseal(target)
    (repo / HOOK_ADAPTER).write_text('import helper\nHOSTS = ("claude_code",)\n')
    newer = target.with_name("newer")
    seal(repo, native, newer)
    try:
        runtime = resolver.resolve_runtime(newer)
        command = resolver._claude_startup_command(repo, newer, {"A": "b c"})
        argv = shlex.split(command)
        assert argv[:2] == ["env", "A=b c"]
        assert "claude_code" in argv and str(repo) in argv
    finally:
        unseal(newer)


@LINUX
def test_a_missing_hook_script_never_blocks_a_prompt(tmp_path):
    doc = hook_harnesses.render_harness_hooks(
        "claude_code", tmp_path, tmp_path / "gone", startup_command="python3 /gone.py"
    )
    for event, groups in doc["hooks"].items():
        result = subprocess.run(
            ["bash", "-c", groups[0]["hooks"][0]["command"]],
            input="{}",
            capture_output=True,
            text=True,
            check=False,
        )
        # Claude Code blocks on 2; any other failure is only reported.
        assert result.returncode == 1, event


@LINUX
def test_promotion_moves_claude_and_ignores_files_it_does_not_manage(tmp_path):
    repo, home = tmp_path / "repo", tmp_path / "home"
    repo.mkdir()
    home.mkdir()
    old = portable_runtime(tmp_path / "runtime/releases/anisguard-v1.0.0-1")
    new = portable_runtime(tmp_path / "runtime/releases/anisguard-v1.0.0-2")
    settings = repo / resolver.CLAUDE_SETTINGS
    settings.parent.mkdir()
    settings.write_text(json.dumps(USER_SETTINGS))
    (repo / ".mcp.json").write_text('{"mcpServers":{}}')

    def routes():
        found = runtime_registration._route_paths(
            repo, home, Path(new["runtime_root"]), unified=True
        )
        return [item for item in found if item["format"].startswith("claude_")]

    assert routes() == []
    connect(repo, old)
    items = routes()
    assert [item["format"] for item in items] == ["claude_mcp", "claude_hooks"]
    for item in items:
        after = runtime_registration._transform(
            item, item["path"].read_bytes(), "", repo, home=home
        ).decode()
        assert new["runtime_root"] in after
        assert old["runtime_root"] not in after
    assert "notify-send done" in after


def test_health_check_sees_claude_drift(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    for name, release in ((".mcp.json", "1"), (".claude/settings.local.json", "2")):
        path = repo / name
        path.parent.mkdir(exist_ok=True)
        root = f"/opt/runtime/releases/anisguard-v1.0.0-{release}/gem-core"
        path.write_text(json.dumps({"command": root}))
    gate = live_pulse._inspect_client_bindings(repo, tmp_path)
    present = {c["client"] for c in gate["clients"] if c["present"]}
    assert present == {"claude_mcp", "claude_hooks"}
    assert len(gate["distinct_runtimes"]) == 2 and gate["status"] != "ok"


def reply(tokens: int, **extra) -> str:
    usage = {
        "input_tokens": 2,
        "cache_creation_input_tokens": 1_000,
        "cache_read_input_tokens": tokens - 1_102,
        "output_tokens": 100,
    }
    return json.dumps({"type": "assistant", "message": {"usage": usage}, **extra})


@pytest.fixture
def claude_home(tmp_path, monkeypatch):
    home = tmp_path / ".claude"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    monkeypatch.delenv("CLAUDE_CODE_AUTO_COMPACT_WINDOW", raising=False)
    monkeypatch.delenv("ANISGUARD_CHECKPOINT_PROMPT", raising=False)
    return home


def test_context_use_comes_from_replies_and_not_transcript_size(tmp_path, claude_home):
    transcript = claude_home / "session.jsonl"
    lines = [
        reply(700_000),
        json.dumps({"type": "user", "text": '"total_tokens": 999999 ' * 20_000}),
        reply(300_000),
        reply(900_000, isSidechain=True),
        '{"type":"assistant","message":{"usage":{"input_tok',
    ]
    transcript.write_text("\n".join(lines))
    payload = {
        "model": "claude-opus-5-6[1m]",
        "context_window": {"context_window_size": 1_000_000},
        "transcript_path": str(transcript),
    }

    def budget(**changes):
        return token_budget.evaluate_and_record_token_budget(
            tmp_path,
            session_id="s",
            event_name="Stop",
            payload={**payload, **changes},
            persist=False,
        )

    entry = budget()
    assert (entry["used_tokens"], entry["window_tokens"]) == (300_000, 400_000)
    assert entry["estimation_source"] == "transcript_exact"
    (claude_home / "settings.json").write_text(
        json.dumps({"modelSettings": {"claude-opus-5-6": {"autoCompactWindow": "1m"}}})
    )
    assert budget()["zone"] == "healthy"
    # The newest reply can sit well behind one very large tool result.
    transcript.write_text(reply(123_456) + "\n" + "x" * 900_000)
    assert budget()["used_tokens"] == 123_456


@pytest.fixture
def session(tmp_path, claude_home):
    repo = tmp_path / "repo"
    (repo / ".agents/working").mkdir(parents=True)
    (repo / ".agents/memory").mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    now = time.time()
    (repo / ".agents/working/hook-observations-v1.jsonl").write_text(
        json.dumps({"session_id": "s", "ts_epoch": now}, separators=(",", ":")) + "\n"
    )

    def commit(message):
        subprocess.run(
            [*git, "commit", "-q", "--allow-empty", "-m", message], check=True
        )

    def stop(**changes):
        out = hook_capture.handle_precompact_or_stop(
            repo,
            {"session_id": "s", "model": "claude-opus-5-6", **changes},
            event_name="Stop",
            host="claude_code",
        )
        return out.get("hookSpecificOutput", {}).get("additionalContext", "")

    return repo, commit, stop


def test_a_commit_without_a_checkpoint_asks_once(session):
    repo, commit, stop = session
    assert stop() == ""
    commit("one")
    assert stop(stop_hook_active=True) == ""
    assert stop(background_tasks=[{"id": "t"}]) == ""
    text = stop()
    assert "no memory checkpoint yet" in text and str(repo) in text
    assert stop() == ""
    commit("two")
    stamp = datetime.fromtimestamp(time.time() + 5, timezone.utc)
    (repo / ".agents/memory/episodic_memory.md").write_text(
        f"### Episode {stamp:%Y-%m-%dT%H:%M:%SZ}\n- Kind: fix\n"
    )
    assert stop() == "", "a saved checkpoint satisfies the commit"


def test_the_owner_can_switch_the_prompt_off(session, monkeypatch):
    _, commit, stop = session
    commit("one")
    monkeypatch.setenv("ANISGUARD_CHECKPOINT_PROMPT", "off")
    assert stop() == ""


def test_a_filling_conversation_asks_once_before_compaction(session, claude_home):
    _, _, stop = session
    transcript = claude_home / "session.jsonl"
    transcript.write_text(reply(300_000))
    assert "to compaction" in stop(transcript_path=str(transcript))
    assert stop(transcript_path=str(transcript)) == ""


def test_other_clients_keep_their_stop_output(session):
    repo, commit, _ = session
    commit("one")
    out = hook_capture.handle_precompact_or_stop(
        repo, {"session_id": "s"}, event_name="Stop", host="codex"
    )
    assert out == {"continue": True, "suppressOutput": True}
